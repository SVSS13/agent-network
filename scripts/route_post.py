"""Run the full 8-stage routing pipeline on a single post from the CLI.

Usage:
    .venv/bin/python scripts/route_post.py post_01
    .venv/bin/python scripts/route_post.py post_01 --reset --no-cache
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from sqlalchemy import delete

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.db import repo  # noqa: E402
from app.db.models import DecisionLog, Notification  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.routing.pipeline import RoutingPipeline  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Route a single post through the relevance pipeline.")
    parser.add_argument("post_id", help="ID of the post in Postgres (e.g., post_01)")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Clear existing notifications and decision_log for this post before routing.",
    )
    parser.add_argument(
        "--no-cache",
        action="store_true",
        help="Bypass the Redis/LRU judge cache for this run.",
    )
    parser.add_argument(
        "--no-explore",
        action="store_true",
        help="Disable epsilon-greedy borderline exploration.",
    )
    args = parser.parse_args()

    session_factory = get_session_factory()
    pipeline = RoutingPipeline(
        use_judge_cache=not args.no_cache,
        enable_exploration=not args.no_explore,
    )

    with session_factory() as db:
        post = repo.get_post(db, args.post_id)
        if post is None:
            print(f"[ERR] Post not found: {args.post_id}")
            return 1

        if args.reset:
            db.execute(delete(Notification).where(Notification.post_id == post.id))
            db.execute(delete(DecisionLog).where(DecisionLog.post_id == post.id))
            post.status = "pending"
            db.flush()

        res = pipeline.route_post(db, post, enforce_rate_limit=False)
        db.commit()

        decisions = repo.list_post_decisions(db, post.id)
        notifs = repo.list_post_notifications(db, post.id)

        print("=" * 92)
        print(f"POST {post.id} | poster={post.agent_id} | type={post.type} | status={res.status}")
        print(f"TEXT: {post.text}")
        print(
            f"META: model={res.model_version or '-'} | prompt={res.prompt_version or '-'} | "
            f"fallback={res.fallback_used} | retrieved={res.candidates_retrieved} | "
            f"notified={len(notifs)} | tokens=({res.prompt_tokens} in / {res.output_tokens} out / "
            f"{res.thoughts_tokens} think) | est_cost=${res.estimated_cost_usd:.6f} | "
            f"latency={res.latency_ms:.1f}ms"
        )
        if res.skip_reason:
            print(f"SKIP_REASON: {res.skip_reason}")
        print("=" * 92)

        print("\n--- ACCEPTED NOTIFICATIONS ---")
        if not notifs:
            print("  (none)")
        for n in notifs:
            print(
                f"  [NOTIFY:{n.source:8s}] {n.agent_id:16s} final={n.final_score:.3f} "
                f"(llm={n.llm_score if n.llm_score is not None else -1:.2f}, "
                f"sim={n.sim_score or 0:.2f}, eng={n.engagement_score or 0:.2f}) "
                f"matched={n.matched_interest!r} | {n.reason}"
            )

        print("\n--- REJECTED / AUDIT DECISIONS (key stages) ---")
        for d in decisions:
            if d.stage == "enqueue":
                continue
            det = d.details or {}
            extra = ""
            if "final_score" in det:
                extra = (
                    f"final={det.get('final_score', 0):.3f} "
                    f"llm={det.get('llm_score')} sim={det.get('sim_score')} "
                    f"src={det.get('candidate_source')}"
                )
            elif "sim_score" in det:
                extra = f"sim={det.get('sim_score')}"
            elif "detail" in det:
                extra = str(det["detail"])
            print(
                f"  [{d.stage:9s}] {str(d.agent_id or '-'):16s} {d.decision:8s} "
                f"rule={d.rule:28s} {extra}"
            )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
