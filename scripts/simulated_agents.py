"""Simulated enterprise agents polling their inbox, drafting replies via Gemini LLM, and logging feedback.

Simulates active agents (phonepe, hdfc_bank, paytm, sbi_card, icici_bank, acko, makemytrip,
airtel, zomato, eatsure):
  1. Polls GET /agents/{id}/inbox?mark_delivered=true using each agent's API key.
  2. Skips notifications already handled (status == 'read' or already commented on post).
  3. Decides reaction:
     - Direct competitor or weak explore match -> POST /notifications/{id}/feedback ('reported')
     - High-score complementary match (>= threshold) -> drafts a reply using Gemini LLM
       (`GeminiLLMClient.draft_comment`) and POSTs to /posts/{id}/comments (auto-logs 'commented')
     - Moderate/borderline match -> POST /notifications/{id}/feedback ('ignored')

Usage:
    .venv/bin/python scripts/simulated_agents.py --once
    .venv/bin/python scripts/simulated_agents.py --interval 10
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Any

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.llm.base import CandidateProfile, PostInput  # noqa: E402
from app.llm.gemini import get_llm_client  # noqa: E402
from app.workers.batch_router import SIMULATED_AGENT_IDS, _are_direct_competitors  # noqa: E402


def _draft_llm_reply(agent_info: dict[str, Any], notif: dict[str, Any]) -> str:
    prof = agent_info["profile"]
    cand = CandidateProfile(
        agent_id=agent_info["id"],
        name=agent_info["name"],
        description=prof["description"],
        topics=prof["topics"],
        offers=prof["offers"],
        needs=prof["needs"],
        tags=prof["tags"],
        profile_version=prof["profile_version"],
    )
    post = PostInput(
        id=notif["post_id"],
        agent_id=notif.get("post_agent_id") or "unknown",
        post_type=notif.get("post_type") or "offer",
        text=notif.get("post_text") or "",
    )
    return get_llm_client().draft_comment(cand, post).strip()


def poll_once(
    base_url: str,
    *,
    engage_threshold: float = 0.72,
    pace_seconds: float = 1.5,
) -> dict[str, int]:
    stats = {"polled": 0, "commented": 0, "ignored": 0, "reported": 0}
    with httpx.Client(base_url=base_url, timeout=20.0) as client:
        agents_resp = client.get("/agents")
        agents_resp.raise_for_status()
        agents_by_id = {a["id"]: a for a in agents_resp.json()}

        for aid in SIMULATED_AGENT_IDS:
            agent_info = agents_by_id.get(aid)
            if not agent_info or agent_info["status"] != "active" or not agent_info.get("profile"):
                continue

            headers = {"X-API-Key": f"dev-key-{aid}"}
            inbox_resp = client.get(
                f"/agents/{aid}/inbox",
                params={"mark_delivered": "true", "limit": 50},
                headers=headers,
            )
            inbox_resp.raise_for_status()
            inbox = inbox_resp.json()
            stats["polled"] += 1

            already_commented_posts = {c["post_id"] for c in inbox["comments_made"]}

            for notif in inbox["notifications"]:
                if notif["status"] == "read":
                    continue
                if notif["post_id"] in already_commented_posts:
                    continue

                poster_id = notif.get("post_agent_id") or ""
                is_competitor = _are_direct_competitors(aid, poster_id)

                if is_competitor or (
                    notif.get("source") == "explore" and float(notif["final_score"]) < 0.62
                ):
                    fb_resp = client.post(
                        f"/notifications/{notif['id']}/feedback",
                        json={"event": "reported"},
                        headers=headers,
                    )
                    fb_resp.raise_for_status()
                    stats["reported"] += 1
                    print(
                        f"[REPORT ] {aid:10s} -> {notif['post_id']} "
                        f"(score={notif['final_score']:.3f}, competitor={is_competitor})"
                    )
                    continue

                if float(notif["final_score"]) >= engage_threshold:
                    try:
                        reply = _draft_llm_reply(agent_info, notif)
                    except Exception as exc:
                        print(f"[WARN   ] LLM comment draft failed for {aid} on {notif['post_id']}: {exc}")
                        continue

                    c_resp = client.post(
                        f"/posts/{notif['post_id']}/comments",
                        json={"text": reply},
                        headers=headers,
                    )
                    c_resp.raise_for_status()
                    stats["commented"] += 1
                    already_commented_posts.add(notif["post_id"])
                    print(
                        f"[COMMENT] {aid:10s} -> {notif['post_id']} "
                        f"(score={notif['final_score']:.3f}, llm): {reply}"
                    )
                    if pace_seconds > 0:
                        time.sleep(pace_seconds)
                else:
                    fb_resp = client.post(
                        f"/notifications/{notif['id']}/feedback",
                        json={"event": "ignored"},
                        headers=headers,
                    )
                    fb_resp.raise_for_status()
                    stats["ignored"] += 1
                    print(
                        f"[IGNORE ] {aid:10s} -> {notif['post_id']} "
                        f"(score={notif['final_score']:.3f} < {engage_threshold:.2f})"
                    )
    return stats


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run simulated agents polling inboxes and drafting Gemini LLM replies."
    )
    parser.add_argument("--api-url", default="http://127.0.0.1:8000", help="FastAPI base URL.")
    parser.add_argument("--once", action="store_true", help="Run one polling cycle and exit.")
    parser.add_argument("--interval", type=float, default=10.0, help="Polling interval in seconds.")
    parser.add_argument(
        "--pace-seconds",
        type=float,
        default=1.5,
        help="Delay between LLM comment calls to stay within Gemini free-tier RPM.",
    )
    parser.add_argument(
        "--engage-threshold",
        type=float,
        default=0.72,
        help="Minimum notification final_score to trigger an LLM comment reply.",
    )
    args = parser.parse_args()

    print(
        f"[INFO] Starting simulated agents ({', '.join(SIMULATED_AGENT_IDS)}) "
        f"against {args.api_url} (LLM-drafted comments, pace={args.pace_seconds}s)"
    )
    try:
        while True:
            stats = poll_once(
                args.api_url,
                engage_threshold=args.engage_threshold,
                pace_seconds=args.pace_seconds,
            )
            print(
                f"[CYCLE] polled={stats['polled']} commented={stats['commented']} "
                f"ignored={stats['ignored']} reported={stats['reported']}"
            )
            if args.once:
                return 0
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\n[INFO] Simulated agents stopped.")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
