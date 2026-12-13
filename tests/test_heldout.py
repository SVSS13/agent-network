from __future__ import annotations

import csv
import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import get_app_config
from app.core.vectors import l2_normalize
from app.llm.base import CandidateProfile, JudgeItem, JudgeResponse, LLMClient, PostInput
from app.main import app
from scripts.create_heldout import run_heldout_creator
from scripts.eval_heldout import evaluate_heldout_records


class _StubHeldoutLLM(LLMClient):
    """Deterministic stub for offline held-out pipeline testing."""

    def __init__(self, dim: int = 16) -> None:
        self._dim = dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        out = []
        for _ in texts:
            vec = [0.0] * self._dim
            vec[0] = 1.0
            out.append(l2_normalize(vec))
        return out

    def judge(
        self,
        post: PostInput,
        candidates: list[CandidateProfile],
        *,
        system_prompt: str,
        prompt_version: str,
    ) -> JudgeResponse:
        items = []
        for c in candidates:
            if c.agent_id == "phonepe":
                items.append(
                    JudgeItem(
                        agent_id=c.agent_id,
                        relevant=True,
                        score=0.90,
                        matched_interest="UPI cashback",
                        reason="Direct UPI cashback fit for festive food orders.",
                    )
                )
            else:
                items.append(
                    JudgeItem(
                        agent_id=c.agent_id,
                        relevant=False,
                        score=0.10,
                        matched_interest=None,
                        reason="No commercial overlap.",
                    )
                )
        return JudgeResponse(
            results=items,
            raw_text="{}",
            model_version="stub-judge-v1",
            prompt_version=prompt_version,
            prompt_tokens=100,
            output_tokens=40,
            thoughts_tokens=0,
            latency_ms=12.0,
            estimated_cost_usd=0.0001,
        )


def test_create_heldout_blind_append_only(tmp_path: Path):
    agents_json = tmp_path / "agents.json"
    posts_json = tmp_path / "heldout_posts.json"
    eval_csv = tmp_path / "heldout_eval.csv"

    agents_json.write_text(
        json.dumps(
            [
                {"id": "swiggy", "name": "Swiggy", "description": "Food delivery", "offers": ["meals"], "needs": ["UPI"]},
                {"id": "phonepe", "name": "PhonePe", "description": "UPI payments", "offers": ["UPI cashback"], "needs": ["food"]},
                {"id": "bajaj", "name": "Bajaj", "description": "Motorcycles", "offers": ["bikes"], "needs": ["dealers"]},
            ]
        ),
        encoding="utf-8",
    )

    printed: list[str] = []
    # Post 1: swiggy, offer, text, phonepe=y, bajaj=n
    inputs_1 = iter(["swiggy", "offer", "10% off weekend brunch", "y", "n"])
    res1 = run_heldout_creator(
        agents_json=agents_json,
        posts_json=posts_json,
        eval_csv=eval_csv,
        input_fn=lambda _: next(inputs_1),
        print_fn=printed.append,
    )
    assert res1 is not None
    assert res1["post"]["id"] == "heldout_01"
    assert res1["positives"] == 1 and res1["negatives"] == 1
    # Blind check: no LLM/cosine score leaked into prompts
    joined_out = "\n".join(printed).lower()
    assert "llm_score" not in joined_out and "final_score" not in joined_out

    # Post 2 appends cleanly without overwriting post 1
    inputs_2 = iter(["bajaj", "announcement", "New EV showroom", "n", "n"])
    res2 = run_heldout_creator(
        agents_json=agents_json,
        posts_json=posts_json,
        eval_csv=eval_csv,
        input_fn=lambda _: next(inputs_2),
        print_fn=lambda _: None,
    )
    assert res2 is not None
    assert res2["post"]["id"] == "heldout_02"

    posts = json.loads(posts_json.read_text(encoding="utf-8"))
    assert [p["id"] for p in posts] == ["heldout_01", "heldout_02"]
    with eval_csv.open("r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert len(rows) == 4


def test_eval_heldout_frozen_pipeline_metrics():
    cfg = get_app_config()
    dim = 16
    unit = [0.0] * dim
    unit[0] = 1.0
    orth = [0.0] * dim
    orth[1] = 1.0

    agents_data = {
        "swiggy": {
            "name": "Swiggy",
            "status": "active",
            "description": "Food delivery",
            "topics": ["food"],
            "offers": ["delivery"],
            "needs": ["UPI cashback"],
            "tags": ["food"],
            "profile_version": 1,
            "embedding": unit,
            "subscriptions": ["food"],
        },
        "phonepe": {
            "name": "PhonePe",
            "status": "active",
            "description": "UPI payments",
            "topics": ["upi"],
            "offers": ["UPI cashback"],
            "needs": ["food delivery"],
            "tags": ["upi"],
            "profile_version": 1,
            "embedding": unit,
            "subscriptions": ["upi"],
        },
        "bajaj": {
            "name": "Bajaj",
            "status": "active",
            "description": "Motorcycles",
            "topics": ["auto"],
            "offers": ["bikes"],
            "needs": ["dealers"],
            "tags": ["auto"],
            "profile_version": 1,
            "embedding": orth,
            "subscriptions": ["auto"],
        },
    }

    report = evaluate_heldout_records(
        heldout_posts=[
            {"id": "heldout_01", "agent_id": "swiggy", "type": "offer", "text": "Festive food offer"}
        ],
        heldout_labels=[
            {"post_id": "heldout_01", "agent_id": "phonepe", "relevant": "true"},
            {"post_id": "heldout_01", "agent_id": "bajaj", "relevant": "false"},
        ],
        agents_data=agents_data,
        llm=_StubHeldoutLLM(),
        cfg=cfg,
        embed_model="stub-embed",
        embed_dim=dim,
        pace_seconds=0.0,
        use_cache=False,
    )

    assert report["frozen_pipeline"] is True
    assert report["used_for_tuning"] is False
    assert report["git_commit"] != ""
    assert report["config"]["threshold"] == float(cfg["scoring"]["threshold"])
    assert report["config"]["prompt_version"] == str(cfg["llm"]["prompt_version"])
    assert report["config"]["models_seen"] == ["stub-judge-v1"]
    m = report["metrics"]
    assert (m["tp"], m["fp"], m["tn"], m["fn"]) == (1, 0, 1, 0)
    assert m["f1"] == 1.0


def test_eval_heldout_endpoint_when_not_run_yet():
    client = TestClient(app)
    resp = client.get("/eval/heldout")
    assert resp.status_code == 200
    body = resp.json()
    assert "available" in body
