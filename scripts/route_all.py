"""Route every pending post sequentially with free-tier throttling, then run simulated agents.

Usage:
    .venv/bin/python scripts/route_all.py
    .venv/bin/python scripts/route_all.py --limit 10 --pace-seconds 2.0
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from sqlalchemy import select

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.db import repo  # noqa: E402
from app.db.models import Notification, Post  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.routing.pipeline import RoutingPipeline  # noqa: E402
from app.workers.batch_router import run_simulated_agents_db  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Route all pending posts sequentially with pacing, then run simulated agents."
    )
    parser.add_argument(
        "--pace-seconds",
        type=float,
        default=2.0,
        help="Pause after each LLM-calling post to respect Gemini free-tier RPM.",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional cap on number of pending posts to route in this run.",
    )
    parser.add_argument(
        "--skip-sim",
        action="store_true",
        help="Skip the simulated-agent reply/feedback pass after routing.",
    )
    args = parser.parse_args()

    session_factory = get_session_factory()
    pipeline = RoutingPipeline()

    with session_factory() as db:
        stmt = (
            select(Post.id)
            .where(Post.status == "pending")
            .order_by(Post.created_at.asc(), Post.id.asc())
        )
        if args.limit is not None:
            stmt = stmt.limit(args.limit)
        pending_ids = list(db.execute(stmt).scalars().all())

    print(f"[INFO] Found {len(pending_ids)} pending post(s) to route (pace={args.pace_seconds}s)...")
    routed = skipped = failed = 0

    for idx, pid in enumerate(pending_ids, start=1):
        used_llm = False
        try:
            with session_factory() as db:
                post = repo.get_post(db, pid)
                if post is None or post.status != "pending":
                    continue
                res = pipeline.route_post(db, post, enforce_rate_limit=False)
                db.commit()
                used_llm = res.prompt_tokens > 0
                if res.status == "routed":
                    routed += 1
                else:
                    skipped += 1
                print(
                    f"  [{idx:02d}/{len(pending_ids):02d}] {pid:12s} status={res.status:9s} "
                    f"notified={len(res.notifications):2d} fallback={str(res.fallback_used):5s} "
                    f"cost=${res.estimated_cost_usd:.6f} latency={res.latency_ms:6.1f}ms"
                    f"{' skip=' + res.skip_reason if res.skip_reason else ''}"
                )
        except Exception as exc:
            failed += 1
            print(f"  [{idx:02d}/{len(pending_ids):02d}] {pid:12s} ERROR: {exc}")

        if used_llm and idx < len(pending_ids) and args.pace_seconds > 0:
            time.sleep(args.pace_seconds)

    print(f"[OK]   Routing pass finished: routed={routed}, skipped={skipped}, failed={failed}")

    if not args.skip_sim:
        print("[INFO] Running simulated agents (Gemini LLM-drafted comments + ignores + reports)...")

        def _log_sim(kind: str, aid: str, notif: Notification, reply: str | None) -> None:
            if kind == "commented":
                print(f"  [COMMENT] {aid:10s} -> {notif.post_id} ({notif.final_score:.3f}): {reply}")
            elif kind == "ignored":
                print(f"  [IGNORE ] {aid:10s} -> {notif.post_id} ({notif.final_score:.3f})")
            elif kind == "reported":
                print(f"  [REPORT ] {aid:10s} -> {notif.post_id} ({notif.final_score:.3f})")

        sim_stats = run_simulated_agents_db(
            pace_seconds=min(args.pace_seconds, 1.5),
            on_event=_log_sim,
        )
        print(
            f"[OK]   Simulated agents finished: commented={sim_stats['commented']}, "
            f"ignored={sim_stats['ignored']}, reported={sim_stats['reported']}"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
