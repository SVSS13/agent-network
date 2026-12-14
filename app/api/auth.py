"""HttpOnly AES-256-GCM encrypted admin session endpoints (never exposes keys to browser JS)."""

from __future__ import annotations

import hmac

from fastapi import APIRouter, Cookie, HTTPException, Request, Response, status
from pydantic import BaseModel, Field

from app.core.config import get_settings
from app.core.rate_limit import TokenBucket
from app.core.security import (
    SESSION_COOKIE_NAME,
    mint_session_cookie,
    verify_session_cookie,
)

router = APIRouter(prefix="/auth", tags=["auth"])

# Brute-force protection on login (10 attempts burst, 5/min refill per client IP)
_login_limiter = TokenBucket(capacity=10, refill_per_second=5.0 / 60.0)
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "testclient"})


class LoginRequest(BaseModel):
    admin_key: str = Field(..., min_length=1, max_length=256)


class AuthStatusResponse(BaseModel):
    authenticated: bool
    role: str | None = None
    storage: str = "httponly_aes256gcm_cookie"
    dev_quick_login: bool = False


def _is_local_dev_request(request: Request) -> bool:
    """Allow zero-friction session minting in direct localhost dev mode OR explicit DEMO_MODE=true."""
    settings = get_settings()
    if settings.demo_mode:
        return True
    if settings.is_production or settings.app_env.strip().lower() != "dev":
        return False
    if request.headers.get("x-forwarded-for"):
        return False
    client_host = request.client.host if request.client else ""
    return client_host in _LOOPBACK_HOSTS


def _set_admin_session_cookie(response: Response) -> None:
    settings = get_settings()
    samesite = settings.effective_cookie_samesite
    token = mint_session_cookie(
        subject="dashboard_admin",
        role="admin",
        master_secret=settings.encryption_master_secret,
        ttl_seconds=settings.session_ttl_seconds,
    )
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=settings.session_ttl_seconds,
        httponly=True,
        secure=settings.is_production or samesite == "none",
        samesite=samesite,
        path="/",
    )


@router.post("/login", response_model=AuthStatusResponse)
def admin_login(
    payload: LoginRequest,
    request: Request,
    response: Response,
) -> AuthStatusResponse:
    client_ip = request.client.host if request.client else "unknown"
    if not _login_limiter.allow(client_ip, 1.0):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts; please wait before retrying.",
        )

    settings = get_settings()
    expected = settings.admin_api_key.get_secret_value()
    if not hmac.compare_digest(payload.admin_key.strip(), expected):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid admin key",
        )

    _set_admin_session_cookie(response)
    return AuthStatusResponse(
        authenticated=True,
        role="admin",
        dev_quick_login=_is_local_dev_request(request),
    )


@router.post("/dev-login", response_model=AuthStatusResponse)
def admin_dev_login(
    request: Request,
    response: Response,
) -> AuthStatusResponse:
    """Mint an HttpOnly AES-256-GCM admin cookie for direct localhost dev sessions only."""
    if not _is_local_dev_request(request):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Local dev quick login is disabled outside direct localhost dev mode.",
        )
    if request.headers.get("x-requested-with") != "AgentNetwork":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Missing CSRF protection header (X-Requested-With: AgentNetwork).",
        )
    _set_admin_session_cookie(response)
    return AuthStatusResponse(authenticated=True, role="admin", dev_quick_login=True)


@router.post("/logout", response_model=AuthStatusResponse)
def admin_logout(request: Request, response: Response) -> AuthStatusResponse:
    settings = get_settings()
    samesite = settings.effective_cookie_samesite
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        secure=settings.is_production or samesite == "none",
        samesite=samesite,
        path="/",
    )
    return AuthStatusResponse(
        authenticated=False,
        role=None,
        dev_quick_login=_is_local_dev_request(request),
    )


@router.get("/me", response_model=AuthStatusResponse)
def admin_me(
    request: Request,
    session_cookie: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> AuthStatusResponse:
    settings = get_settings()
    dev_quick = _is_local_dev_request(request)
    if session_cookie:
        data = verify_session_cookie(
            session_cookie, master_secret=settings.encryption_master_secret
        )
        if data and data.get("role") == "admin":
            return AuthStatusResponse(authenticated=True, role="admin", dev_quick_login=dev_quick)
    if settings.demo_mode and request.headers.get("x-requested-with") == "AgentNetwork":
        return AuthStatusResponse(authenticated=True, role="admin", dev_quick_login=True)
    return AuthStatusResponse(authenticated=False, role=None, dev_quick_login=dev_quick)
