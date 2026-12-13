from __future__ import annotations

import socket
import time

import pytest
from sqlalchemy import create_engine

from app.db.session import wait_for_db


def _get_closed_local_port() -> int:
    """Bind an ephemeral localhost port and close it immediately so TCP connect fails fast."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def test_wait_for_db_closed_port_retries_and_times_out_without_leaking_url():
    closed_port = _get_closed_local_port()
    fake_secret = "never_leak_this_db_password_999"
    engine = create_engine(
        f"postgresql+psycopg://fakeuser:{fake_secret}@127.0.0.1:{closed_port}/fakedb",
        connect_args={"connect_timeout": 1},
        future=True,
    )

    messages: list[str] = []
    sleeps: list[float] = []

    def _record_sleep(sec: float) -> None:
        sleeps.append(sec)
        time.sleep(sec)

    try:
        with pytest.raises(TimeoutError) as exc_info:
            wait_for_db(
                engine,
                timeout_seconds=0.35,
                initial_backoff_seconds=0.05,
                max_backoff_seconds=0.15,
                sleep_fn=_record_sleep,
                print_fn=messages.append,
            )
    finally:
        engine.dispose()

    # Must retry multiple times with backoff before timing out
    assert len(sleeps) >= 2
    assert sleeps[1] >= sleeps[0]
    assert len(messages) == len(sleeps)
    assert all(m == "Waiting for Postgres..." for m in messages)

    # Neither printed output nor TimeoutError may leak connection URL or credentials
    combined = "\n".join(messages) + "\n" + str(exc_info.value)
    assert "Waiting for Postgres..." in combined
    assert "Timed out" in str(exc_info.value)
    assert fake_secret not in combined
    assert "postgresql" not in combined.lower()
    assert str(closed_port) not in combined


def test_wait_for_db_recovers_after_transient_failures():
    class _FakeConn:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, _stmt):
            return 1

    class _FlakyEngine:
        def __init__(self) -> None:
            self.calls = 0

        def connect(self):
            self.calls += 1
            if self.calls < 3:
                raise ConnectionRefusedError("server closed the connection unexpectedly")
            return _FakeConn()

    messages: list[str] = []
    sleeps: list[float] = []
    attempts = wait_for_db(
        _FlakyEngine(),  # type: ignore[arg-type]
        timeout_seconds=5.0,
        initial_backoff_seconds=0.1,
        max_backoff_seconds=1.0,
        sleep_fn=sleeps.append,
        print_fn=messages.append,
    )

    assert attempts == 3
    assert messages == ["Waiting for Postgres...", "Waiting for Postgres..."]
    assert sleeps == [0.1, 0.2]
