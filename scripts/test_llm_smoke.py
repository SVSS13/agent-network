"""Live Gemini smoke test: non-printing env check, 1 embed call, and 1 judge call."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.llm.base import CandidateProfile, PostInput  # noqa: E402
from app.llm.gemini import get_llm_client  # noqa: E402
from scripts.check_env import main as check_env_main  # noqa: E402

TINY_SYSTEM_PROMPT = (
    "You judge whether a post is relevant to each candidate AI agent based ONLY on the "
    "declared profile fields provided. Never invent interests. Copy matched_interest from "
    "the candidate's profile when relevant=true, else null. Keep reason under 20 words. JSON only."
)


def main() -> int:
    if check_env_main() != 0:
        return 1

    llm = get_llm_client()

    # 1. Test embed call (768-dim, L2-normalized)
    vecs = llm.embed(["Swiggy: 5% off all deliveries on Diwali."])
    vec = np.asarray(vecs[0], dtype=np.float32)
    norm = float(np.linalg.norm(vec))
    print(f"[OK]   Embed call ({llm.embed_model}): dim={len(vec)}, l2_norm={norm:.6f}")

    # 2. Test tiny judge call on Swiggy Diwali post vs [phonepe, hdfc_bank, bajaj_auto]
    agents_data = json.loads((PROJECT_ROOT / "data" / "agents.json").read_text(encoding="utf-8"))
    by_id = {a["id"]: a for a in agents_data}
    candidates = [
        CandidateProfile(
            agent_id=by_id[aid]["id"],
            name=by_id[aid]["name"],
            description=by_id[aid]["description"],
            topics=by_id[aid]["topics"],
            offers=by_id[aid]["offers"],
            needs=by_id[aid]["needs"],
            tags=by_id[aid]["tags"],
        )
        for aid in ("phonepe", "hdfc_bank", "bajaj_auto")
    ]
    post = PostInput(
        id="post_01",
        agent_id="swiggy",
        post_type="offer",
        text="5% off all deliveries on Diwali.",
    )

    resp = llm.judge(
        post,
        candidates,
        system_prompt=TINY_SYSTEM_PROMPT,
        prompt_version="smoke_v0",
    )
    print(
        f"[OK]   Judge call: model={resp.model_version} "
        f"(fallback_model={resp.used_fallback_model}), "
        f"prompt_tokens={resp.prompt_tokens}, output_tokens={resp.output_tokens}, "
        f"thoughts_tokens={resp.thoughts_tokens}, cost_usd=${resp.estimated_cost_usd:.6f}, "
        f"latency_ms={resp.latency_ms:.1f}"
    )
    for item in resp.results:
        print(
            f"       - {item.agent_id}: relevant={item.relevant} score={item.score:.2f} "
            f"matched={item.matched_interest!r} reason={item.reason!r}"
        )

    verdicts = {r.agent_id: r.relevant for r in resp.results}
    assert verdicts.get("phonepe") is True, f"Expected phonepe relevant, got {verdicts}"
    assert verdicts.get("hdfc_bank") is True, f"Expected hdfc_bank relevant, got {verdicts}"
    assert verdicts.get("bajaj_auto") is False, f"Expected bajaj_auto NOT relevant, got {verdicts}"
    print("[OK]   Canonical Swiggy Diwali check passed (PhonePe & HDFC relevant, Bajaj Auto rejected)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
