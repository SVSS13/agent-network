from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import redis
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text
from starlette.middleware.base import BaseHTTPMiddleware

from app.api.agents import router as agents_router
from app.api.auth import router as auth_router
from app.api.feedback import router as feedback_router
from app.api.metrics import router as metrics_router
from app.api.posts import router as posts_router
from app.core.config import get_settings
from app.db.session import get_engine, wait_for_db
from app.workers.fanout import get_fanout_worker

settings = get_settings()


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach standard browser & API hardening headers on every response."""

    async def dispatch(self, request: Request, call_next: Any) -> Response:
        response: Response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        if request.url.path.startswith("/auth"):
            response.headers["Cache-Control"] = "no-store"
        if get_settings().is_production:
            response.headers["Strict-Transport-Security"] = (
                "max-age=63072000; includeSubDomains; preload"
            )
        return response


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    await asyncio.to_thread(wait_for_db)
    worker = get_fanout_worker()
    await worker.start()
    try:
        yield
    finally:
        await worker.stop()


app = FastAPI(title="Agent Network API", version="0.3.0", lifespan=lifespan)

app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=[
        "Content-Type",
        "Authorization",
        "X-API-Key",
        "X-Admin-Key",
        "Idempotency-Key",
        "X-Requested-With",
    ],
)

app.include_router(auth_router)
app.include_router(agents_router)
app.include_router(posts_router)
app.include_router(feedback_router)
app.include_router(metrics_router)


@app.get("/health")
def health() -> dict[str, Any]:
    cur_settings = get_settings()
    pg_ok = False
    redis_ok = False
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        pg_ok = True
    except Exception:
        pg_ok = False

    try:
        with redis.from_url(cur_settings.redis_url, socket_connect_timeout=3) as r:
            redis_ok = bool(r.ping())
    except Exception:
        redis_ok = False

    worker = get_fanout_worker()
    overall = "ok" if pg_ok else "degraded"
    return {
        "status": overall,
        "env": cur_settings.app_env,
        "postgres": "ok" if pg_ok else "down",
        "redis": "ok" if redis_ok else "fallback_in_process",
        "worker": "running" if worker.is_running else "stopped",
        "queue_size": worker.queue_size,
    }
