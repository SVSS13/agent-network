"""Hermetic pytest configuration: isolated <POSTGRES_DB>_test DB and Redis DB /1.

Never connects tests to the dev database or flushes Redis DB /0.
Clears Pydantic Settings and SQLAlchemy engine caches before test collection
so dev credentials/URLs cannot leak into any test module.
"""

from __future__ import annotations

import os
import re
from urllib.parse import urlparse, urlunparse

import psycopg
import pytest
import redis
from psycopg import sql as pg_sql
from sqlalchemy import text

from app.core.config import Settings, get_settings
from app.db.session import apply_migrations, get_engine, reset_db_caches, wait_for_db

_SAFE_DB_NAME_RE = re.compile(r"^[A-Za-z0-9_]+$")

ALL_TABLES = (
    "decision_log",
    "feedback_events",
    "comments",
    "notifications",
    "agent_blocks",
    "subscriptions",
    "posts",
    "agent_profiles",
    "agents",
)


def _derive_test_db_url(raw_url: str, fallback_db: str) -> tuple[str, str, str]:
    """Return (test_sqlalchemy_url, maintenance_psycopg_dsn, test_db_name)."""
    parsed = urlparse(raw_url)
    base_db = (parsed.path or "").lstrip("/") or fallback_db
    test_db = base_db if base_db.endswith("_test") else f"{base_db}_test"
    if not _SAFE_DB_NAME_RE.match(test_db):
        raise ValueError(f"Unsafe test database identifier: {test_db!r}")

    test_url = urlunparse(parsed._replace(path=f"/{test_db}"))
    maint_url = urlunparse(parsed._replace(path="/postgres"))
    maint_dsn = maint_url.replace("postgresql+psycopg://", "postgresql://", 1)
    return test_url, maint_dsn, test_db


def _derive_test_redis_url(raw_redis_url: str, db_index: int = 1) -> str:
    parsed = urlparse(raw_redis_url)
    return urlunparse(parsed._replace(path=f"/{db_index}"))


def _configure_test_environment() -> tuple[str, str, str]:
    """Rewrite DATABASE_URL, POSTGRES_DB, and REDIS_URL to isolated test targets."""
    base_settings = Settings()
    raw_db_url = base_settings.database_url.get_secret_value()
    test_db_url, maint_dsn, test_db_name = _derive_test_db_url(
        raw_db_url, base_settings.postgres_db
    )
    test_redis_url = _derive_test_redis_url(base_settings.redis_url, db_index=1)

    os.environ["DATABASE_URL"] = test_db_url
    os.environ["POSTGRES_DB"] = test_db_name
    os.environ["REDIS_URL"] = test_redis_url

    get_settings.cache_clear()
    reset_db_caches()
    return test_db_url, maint_dsn, test_db_name


_TEST_DB_URL, _MAINT_DSN, _TEST_DB_NAME = _configure_test_environment()


def _ensure_test_database_exists() -> None:
    """Create <POSTGRES_DB>_test and pgvector extension idempotently without touching dev DB."""
    with psycopg.connect(_MAINT_DSN, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1 FROM pg_database WHERE datname = %s", (_TEST_DB_NAME,))
            if cur.fetchone() is None:
                cur.execute(
                    pg_sql.SQL("CREATE DATABASE {}").format(pg_sql.Identifier(_TEST_DB_NAME))
                )

    test_dsn = _TEST_DB_URL.replace("postgresql+psycopg://", "postgresql://", 1)
    with psycopg.connect(test_dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector")


def _truncate_test_tables() -> None:
    eng = get_engine()
    with eng.begin() as conn:
        conn.execute(text(f"TRUNCATE TABLE {', '.join(ALL_TABLES)} RESTART IDENTITY CASCADE"))


def _flush_test_redis() -> None:
    try:
        with redis.from_url(get_settings().redis_url, socket_connect_timeout=1) as r:
            r.flushdb()
    except Exception:
        # Tests that do not require Redis (e.g., pure unit tests) still work when Redis is unreachable
        pass


def _bootstrap_test_db_if_reachable() -> bool:
    """Bootstrap <POSTGRES_DB>_test once per pytest session when Postgres is reachable."""
    try:
        _ensure_test_database_exists()
        wait_for_db(get_engine(), timeout_seconds=10.0)
        apply_migrations(get_engine())
        _truncate_test_tables()
        _flush_test_redis()
        return True
    except Exception:
        return False


@pytest.fixture(scope="session", autouse=True)
def _isolated_test_environment():
    """Guarantee every test session runs against clean <POSTGRES_DB>_test and Redis /1."""
    # Re-verify cached settings point strictly to the test DB and Redis /1
    cur = get_settings()
    assert cur.postgres_db == _TEST_DB_NAME
    assert cur.database_url.get_secret_value().endswith(f"/{_TEST_DB_NAME}")
    assert cur.redis_url.endswith("/1")

    _bootstrap_test_db_if_reachable()
    yield
    reset_db_caches()
