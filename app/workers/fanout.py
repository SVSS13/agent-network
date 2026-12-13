"""In-process asyncio.Queue fan-out worker + expiry sweeper.

Embedded in FastAPI lifespan for single-process prototype operation, and also runnable
standalone via `python -m app.workers.fanout` (`make worker`).
At production scale, this queue is replaced by Kafka / Amazon SQS with partitioned consumers.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy import select

from app.core.config import get_app_config
from app.db import repo
from app.db.models import Post
from app.db.session import get_session_factory, wait_for_db
from app.routing.pipeline import RoutingPipeline, RoutingResult

logger = logging.getLogger(__name__)


class FanoutWorker:
    """Asyncio.Queue-backed post routing worker with periodic expiry sweeps."""

    def __init__(self, pipeline: RoutingPipeline | None = None) -> None:
        cfg = get_app_config().get("worker", {})
        self.poll_interval_s = float(cfg.get("poll_interval_seconds", 1.0))
        self.expiry_sweep_s = float(cfg.get("expiry_sweep_interval_seconds", 30.0))
        self._pipeline = pipeline
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._tasks: list[asyncio.Task[Any]] = []
        self._running = False

    def _get_pipeline(self) -> RoutingPipeline:
        if self._pipeline is None:
            self._pipeline = RoutingPipeline()
        return self._pipeline

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def queue_size(self) -> int:
        return self._queue.qsize()

    async def enqueue(self, post_id: str) -> None:
        await self._queue.put(post_id)

    def route_post_sync(self, post_id: str) -> RoutingResult | None:
        session_factory = get_session_factory()
        pipeline = self._get_pipeline()
        with session_factory() as db:
            post = repo.get_post(db, post_id)
            if post is None:
                logger.warning("FanoutWorker: post %s not found", post_id)
                return None
            if post.status != "pending":
                logger.info("FanoutWorker: post %s already in status=%s, skipping", post_id, post.status)
                return None
            res = pipeline.route_post(db, post)
            db.commit()
            logger.info(
                "FanoutWorker routed post=%s status=%s notifications=%d fallback=%s latency_ms=%.1f",
                post_id,
                res.status,
                len(res.notifications),
                res.fallback_used,
                res.latency_ms,
            )
            return res

    def sweep_expired_sync(self) -> int:
        session_factory = get_session_factory()
        with session_factory() as db:
            dropped = repo.drop_expired_pending_notifications(db)
            if dropped:
                db.commit()
                logger.info("FanoutWorker dropped %d expired pending notifications", dropped)
            return dropped

    async def _consumer_loop(self) -> None:
        while self._running:
            try:
                post_id = await asyncio.wait_for(self._queue.get(), timeout=self.poll_interval_s)
            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                break
            try:
                await asyncio.to_thread(self.route_post_sync, post_id)
            except Exception:
                logger.exception("FanoutWorker failed routing post=%s", post_id)
            finally:
                self._queue.task_done()

    async def _expiry_loop(self) -> None:
        while self._running:
            try:
                await asyncio.sleep(self.expiry_sweep_s)
                await asyncio.to_thread(self.sweep_expired_sync)
            except asyncio.CancelledError:
                break
            except Exception:
                logger.exception("FanoutWorker expiry sweep failed")

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._tasks = [
            asyncio.create_task(self._consumer_loop(), name="fanout-consumer"),
            asyncio.create_task(self._expiry_loop(), name="expiry-sweeper"),
        ]
        logger.info("FanoutWorker started")

    async def stop(self) -> None:
        self._running = False
        for task in self._tasks:
            task.cancel()
        if self._tasks:
            await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
        logger.info("FanoutWorker stopped")


_worker: FanoutWorker | None = None


def get_fanout_worker() -> FanoutWorker:
    global _worker
    if _worker is None:
        _worker = FanoutWorker()
    return _worker


async def run_standalone() -> None:
    """Standalone DB-polling worker loop for `make worker`."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    await asyncio.to_thread(wait_for_db)
    worker = FanoutWorker()
    await worker.start()
    session_factory = get_session_factory()
    logger.info("Standalone fan-out worker polling Postgres for pending posts...")
    try:
        while True:
            def _fetch_pending() -> list[str]:
                with session_factory() as db:
                    rows = db.execute(
                        select(Post.id)
                        .where(Post.status == "pending")
                        .order_by(Post.created_at.asc())
                        .limit(10)
                    ).scalars()
                    return list(rows)

            pending_ids = await asyncio.to_thread(_fetch_pending)
            for pid in pending_ids:
                await worker.enqueue(pid)
            await asyncio.sleep(worker.poll_interval_s)
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    finally:
        await worker.stop()


if __name__ == "__main__":
    asyncio.run(run_standalone())
