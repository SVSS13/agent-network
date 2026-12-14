from __future__ import annotations

import hmac
from dataclasses import dataclass

from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import SESSION_COOKIE_NAME, verify_session_cookie
from app.db import repo
from app.db.models import Agent
from app.db.session import get_db


@dataclass(frozen=True)
class AuthContext:
    is_admin: bool
    agent: Agent | None = None
    via_cookie: bool = False


def _is_valid_admin_key(raw_key: str | None) -> bool:
    if not raw_key:
        return False
    expected = get_settings().admin_api_key.get_secret_value()
    return hmac.compare_digest(raw_key.strip(), expected)


def _verify_cookie_admin(request: Request, cookie_val: str | None) -> bool:
    """Verify AES-256-GCM HttpOnly session cookie + CSRF guard on state-changing requests."""
    if not cookie_val:
        return False
    settings = get_settings()
    payload = verify_session_cookie(cookie_val, master_secret=settings.encryption_master_secret)
    if payload is None or payload.get("role") != "admin":
        return False

    # CSRF protection for cookie-authenticated mutations:
    # Browsers cannot send custom headers cross-origin without an explicit CORS preflight.
    if request.method.upper() not in ("GET", "HEAD", "OPTIONS"):
        if request.headers.get("x-requested-with") != "AgentNetwork":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Missing CSRF guard header (X-Requested-With: AgentNetwork)",
            )
    return True


def _extract_agent_key(x_api_key: str | None, authorization: str | None) -> str | None:
    if x_api_key and x_api_key.strip():
        return x_api_key.strip()
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
        if token:
            return token
    return None


def _is_demo_mode_request(request: Request) -> bool:
    """Allow CORS-protected dashboard writes ONLY when DEMO_MODE=true is explicitly enabled."""
    return bool(
        get_settings().demo_mode and request.headers.get("x-requested-with") == "AgentNetwork"
    )


def require_admin(
    request: Request,
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
    session_cookie: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
) -> AuthContext:
    if _verify_cookie_admin(request, session_cookie):
        return AuthContext(is_admin=True, agent=None, via_cookie=True)
    if _is_valid_admin_key(x_admin_key):
        return AuthContext(is_admin=True, agent=None, via_cookie=False)
    if _is_demo_mode_request(request):
        return AuthContext(is_admin=True, agent=None, via_cookie=False)
    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Admin session cookie or valid X-Admin-Key required",
    )


def require_agent_or_admin(
    request: Request,
    x_api_key: str | None = Header(default=None, alias="X-API-Key"),
    x_admin_key: str | None = Header(default=None, alias="X-Admin-Key"),
    authorization: str | None = Header(default=None, alias="Authorization"),
    session_cookie: str | None = Cookie(default=None, alias=SESSION_COOKIE_NAME),
    db: Session = Depends(get_db),
) -> AuthContext:
    if _verify_cookie_admin(request, session_cookie):
        return AuthContext(is_admin=True, agent=None, via_cookie=True)
    if _is_valid_admin_key(x_admin_key):
        return AuthContext(is_admin=True, agent=None, via_cookie=False)

    raw_agent_key = _extract_agent_key(x_api_key, authorization)
    if raw_agent_key:
        agent = repo.get_agent_by_api_key(db, raw_agent_key)
        if agent is not None:
            return AuthContext(is_admin=False, agent=agent, via_cookie=False)

    if _is_demo_mode_request(request):
        return AuthContext(is_admin=True, agent=None, via_cookie=False)

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Valid agent X-API-Key or authenticated admin HttpOnly session required",
    )


def ensure_agent_access(auth: AuthContext, target_agent_id: str) -> None:
    if auth.is_admin:
        return
    if auth.agent is None or auth.agent.id != target_agent_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"API key is not authorized to act as agent {target_agent_id!r}",
        )
