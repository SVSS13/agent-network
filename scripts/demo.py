"""One-command interview demo: inspects Swiggy Diwali routing, replies, and eval gains.

Usage:
    .venv/bin/python scripts/demo.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.db import repo  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.routing.pipeline import RoutingPipeline  # noqa: E402


def main() -> int:
    session_factory = get_session_factory()
    with session_factory() as db:
        post = repo.get_post(db, "post_01")
        if post is None:
            print("[ERR] Database not seeded. Run `make seed` first.")
            return 1

        if post.status == "pending":
            print("[INFO] Routing post_01 (Swiggy Diwali)...")
            RoutingPipeline(enable_exploration=False).route_post(
                db, post, enforce_rate_limit=False
            )
            db.commit()
            post = repo.get_post(db, "post_01")
            assert post is not None

        notifs = repo.list_post_notifications(db, post.id)
        decisions = repo.list_post_decisions(db, post.id)
        comments = repo.list_post_comments(db, post.id)
        bajaj = next((d for d in decisions if d.agent_id == "bajaj_auto"), None)

    print("=" * 84)
    print("AGENT NETWORK DEMO — CANONICAL SWIGGY DIWALI FLOW (post_01)")
    print("=" * 84)
    print(f"Post:   [{post.agent_id} / {post.type}] {post.text}")
    meta = post.routing_meta or {}
    print(
        f"Model:  {meta.get('model_version')} | Prompt: {meta.get('prompt_version')} | "
        f"Fallback: {meta.get('fallback_used')} | Cost: ${meta.get('estimated_cost_usd', 0):.6f}"
    )

    print("\nNotified Agents:")
    for n in notifs:
        print(
            f"  - {n.agent_id:12s} final={n.final_score:.3f} (llm={n.llm_score:.2f}, sim={n.sim_score:.2f}) "
            f"matched={n.matched_interest!r}"
        )

    if bajaj:
        print(
            f"\nBajaj Auto Decision: {bajaj.decision.upper()} at stage={bajaj.stage} "
            f"(rule={bajaj.rule}, sim={(bajaj.details or {}).get('sim_score')})"
        )

    print("\nComments on post_01:")
    if not comments:
        print("  (none yet — run `make api` and `make agents` to generate live replies)")
    for c in comments:
        print(f"  - @{c.agent_id}: {c.text}")

    eval_path = PROJECT_ROOT / "data" / "eval_latest.json"
    if eval_path.exists():
        ev = json.loads(eval_path.read_text(encoding="utf-8"))
        eb = ev["comparison"]["embeddings_only_best"]
        jb = ev["comparison"]["embeddings_plus_judge_best"]
        ds = ev.get("dataset", {})
        total_pairs = ds.get("pairs", 0)
        reviewed = ds.get("human_reviewed", 0)
        label_kind = "hand-labeled" if ds.get("all_reviewed") else "draft labels"
        print(
            f"\nLatest Eval Comparison ({total_pairs} pairs, {reviewed} of {total_pairs} "
            f"human-reviewed — {label_kind}):"
        )
        print(
            f"  Embeddings-Only    (t={eb['threshold']:.2f}): "
            f"P={eb['precision']:.3f}  R={eb['recall']:.3f}  F1={eb['f1']:.3f}"
        )
        print(
            f"  Embeddings + Judge (t={jb['threshold']:.2f}): "
            f"P={jb['precision']:.3f}  R={jb['recall']:.3f}  F1={jb['f1']:.3f} "
            f"(+{(jb['f1'] - eb['f1']):.3f} F1)"
        )
        print(
            f"  Cost/post: ${ev['operational']['avg_cost_per_post_usd']:.6f} | "
            f"p95 latency: {ev['operational']['p95_latency_ms']:.1f}ms | "
            f"Injection FPs: {ev['operational']['injection_false_positives']}"
        )

    print("\nDashboard: run `make api` + `make web` and open http://localhost:5173/inspector")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
