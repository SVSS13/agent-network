from __future__ import annotations

import time
from collections.abc import Callable, Generator
from functools import lru_cache
from pathlib import Path

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    settings = get_settings()
    return create_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        future=True,
    )


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), autoflush=False, autocommit=False, future=True)


def reset_db_caches() -> None:
    """Dispose cached SQLAlchemy engine and clear session/engine caches."""
    if get_engine.cache_info().currsize:
        try:
            get_engine().dispose()
        except Exception:
            pass
    get_session_factory.cache_clear()
    get_engine.cache_clear()


def wait_for_db(
    engine: Engine | None = None,
    *,
    timeout_seconds: float = 60.0,
    initial_backoff_seconds: float = 0.5,
    max_backoff_seconds: float = 4.0,
    sleep_fn: Callable[[float], None] = time.sleep,
    print_fn: Callable[[str], None] = print,
) -> int:
    """Wait until Postgres accepts connections and executes SELECT 1.

    Uses exponential backoff up to timeout_seconds and prints
    'Waiting for Postgres...' without ever logging connection URLs or secrets.
    """
    eng = engine or get_engine()
    deadline = time.monotonic() + max(0.0, float(timeout_seconds))
    delay = max(0.05, float(initial_backoff_seconds))
    attempts = 0

    while True:
        attempts += 1
        try:
            with eng.connect() as conn:
                conn.execute(text("SELECT 1"))
            return attempts
        except Exception:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(
                    f"Timed out after {timeout_seconds:.1f}s waiting for Postgres "
                    f"(attempts={attempts})."
                ) from None
            print_fn("Waiting for Postgres...")
            sleep_for = min(delay, remaining)
            if sleep_for > 0:
                sleep_fn(sleep_for)
            delay = min(max_backoff_seconds, delay * 2.0)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a transactional DB session."""
    db = get_session_factory()()
    try:
        yield db
    finally:
        db.close()


def apply_migrations(engine: Engine | None = None) -> list[str]:
    """Apply all SQL files in app/db/migrations in sorted order (idempotent)."""
    eng = engine or get_engine()
    wait_for_db(eng)
    applied: list[str] = []
    sql_files = sorted(MIGRATIONS_DIR.glob("*.sql"))
    raw_conn = eng.raw_connection()
    try:
        with raw_conn.cursor() as cur:
            for sql_file in sql_files:
                cur.execute(sql_file.read_text(encoding="utf-8"))
                applied.append(sql_file.name)
        raw_conn.commit()
    except Exception:
        raw_conn.rollback()
        raise
    finally:
        raw_conn.close()
    return applied
