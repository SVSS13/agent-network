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


class LoginRequest(BaseModel):
    admin_key: str = Field(..., min_length=1, max_length=256)


class AuthStatusResponse(BaseModel):
    authenticated: bool
    role: str | None = None
    storage: str = "httponly_aes256gcm_cookie"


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
        secure=settings.is_production,
        samesite="lax",
        path="/",
    )
    return AuthStatusResponse(authenticated=True, role="admin")


@router.post("/logout", response_model=AuthStatusResponse)
def admin_logout(response: Response) -> AuthStatusResponse:
    settings = get_settings()
    response.delete_cookie(
        key=SESSION_COOKIE_NAME,
        httponly=True,
        secure=settings.is_production,
        samesite="lax",
        path="/",
    )
    return AuthStatusResponse(authenticated=False, role=None)


@router.get("/me", response_model=AuthStatusResponse)
def admin_me(
    session_cookie: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> AuthStatusResponse:
    if not session_cookie:
        return AuthStatusResponse(authenticated=False, role=None)
    settings = get_settings()
    data = verify_session_cookie(
        session_cookie, master_secret=settings.encryption_master_secret
    )
    if data and data.get("role") == "admin":
        return AuthStatusResponse(authenticated=True, role="admin")
    return AuthStatusResponse(authenticated=False, role=None)
