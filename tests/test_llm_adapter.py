from __future__ import annotations

import json
from types import SimpleNamespace

import numpy as np
import pytest

from app.core.rate_limit import TokenBucket
from app.llm.base import (
    CandidateProfile,
    LLMRateLimitError,
    PostInput,
    build_judge_json_schema,
)
from app.llm.gemini import GeminiLLMClient, _extract_non_thought_text


class _FakeRateLimitErr(Exception):
    code = 429


class _FakeThinkingBudgetErr(Exception):
    code = 400


class _FakeModels:
    def __init__(self, generate_fn=None, embed_fn=None):
        self._generate_fn = generate_fn
        self._embed_fn = embed_fn

    def generate_content(self, **kwargs):
        return self._generate_fn(**kwargs)

    def embed_content(self, **kwargs):
        return self._embed_fn(**kwargs)


def _sample_post() -> PostInput:
    return PostInput(
        id="post_01",
        agent_id="swiggy",
        post_type="offer",
        text="5% off all deliveries on Diwali.",
    )


def _sample_candidates() -> list[CandidateProfile]:
    return [
        CandidateProfile(
            agent_id="phonepe",
            name="PhonePe",
            description="UPI payments app",
            offers=["UPI cashback on food delivery"],
            needs=["food delivery festive offers"],
            tags=["payments", "upi"],
        ),
        CandidateProfile(
            agent_id="bajaj_auto",
            name="Bajaj Auto",
            description="Two-wheeler manufacturer",
            offers=["Chetak EV scooter"],
            needs=["two-wheeler auto loans"],
            tags=["auto", "two_wheelers"],
        ),
    ]


def test_token_bucket_rate_limits():
    bucket = TokenBucket(capacity=2, refill_per_second=0.1)
    assert bucket.allow("k") is True
    assert bucket.allow("k") is True
    assert bucket.allow("k") is False


def test_build_judge_json_schema_constrains_enum():
    schema = build_judge_json_schema(["phonepe", "bajaj_auto"])
    item_props = schema["properties"]["results"]["items"]["properties"]
    assert item_props["agent_id"]["enum"] == ["phonepe", "bajaj_auto"]
    assert "matched_interest" in item_props


def test_extract_non_thought_text_skips_thought_parts():
    resp = SimpleNamespace(
        candidates=[
            SimpleNamespace(
                content=SimpleNamespace(
                    parts=[
                        SimpleNamespace(thought=True, text="internal chain of thought"),
                        SimpleNamespace(thought=False, text='{"results": []}'),
                    ]
                )
            )
        ]
    )
    assert _extract_non_thought_text(resp) == '{"results": []}'


def test_gemini_client_429_backoff_and_success():
    calls = {"n": 0}
    sleeps: list[float] = []

    def gen(**kwargs):
        calls["n"] += 1
        if calls["n"] < 3:
            raise _FakeRateLimitErr("429 RESOURCE_EXHAUSTED")
        payload = {
            "results": [
                {
                    "agent_id": "phonepe",
                    "relevant": True,
                    "score": 0.92,
                    "matched_interest": "UPI cashback on food delivery",
                    "reason": "Direct Diwali food delivery UPI tie-in.",
                },
                {
                    "agent_id": "bajaj_auto",
                    "relevant": False,
                    "score": 0.05,
                    "matched_interest": None,
                    "reason": "Two-wheeler profile has no link to food delivery.",
                },
            ]
        }
        return SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    content=SimpleNamespace(
                        parts=[SimpleNamespace(thought=False, text=json.dumps(payload))]
                    )
                )
            ],
            usage_metadata=SimpleNamespace(
                prompt_token_count=300, candidates_token_count=70, thoughts_token_count=0
            ),
        )

    client = GeminiLLMClient(
        api_key="fake",
        judge_model="gemini-3.5-flash-lite",
        judge_fallback_model="gemini-3.1-flash-lite",
        embed_model="gemini-embedding-001",
        embed_dim=768,
        llm_config={"requests_per_minute": 600, "backoff_base_seconds": 0.5, "max_429_retries": 3},
        sdk_client=SimpleNamespace(models=_FakeModels(generate_fn=gen)),
        sleep_fn=sleeps.append,
    )
    res = client.judge(
        _sample_post(),
        _sample_candidates(),
        system_prompt="Judge strictly.",
        prompt_version="judge_v1",
    )
    assert calls["n"] == 3
    assert len(sleeps) == 2
    assert sleeps[1] >= sleeps[0]
    assert res.model_version == "gemini-3.5-flash-lite"
    assert res.used_fallback_model is False
    assert res.prompt_tokens == 300
    assert res.estimated_cost_usd > 0
    assert len(res.results) == 2


def test_gemini_client_falls_back_to_secondary_judge_model():
    seen_models: list[str] = []

    def gen(**kwargs):
        seen_models.append(kwargs["model"])
        if kwargs["model"] == "gemini-3.5-flash-lite":
            raise _FakeRateLimitErr("429 RESOURCE_EXHAUSTED")
        return SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    content=SimpleNamespace(
                        parts=[
                            SimpleNamespace(
                                thought=False,
                                text='{"results":[{"agent_id":"phonepe","relevant":true,"score":0.9,"matched_interest":"UPI cashback on food delivery","reason":"Direct tie-in."}]}',
                            )
                        ]
                    )
                )
            ],
            usage_metadata=SimpleNamespace(
                prompt_token_count=200, candidates_token_count=40, thoughts_token_count=0
            ),
        )

    client = GeminiLLMClient(
        api_key="fake",
        judge_model="gemini-3.5-flash-lite",
        judge_fallback_model="gemini-3.1-flash-lite",
        embed_model="gemini-embedding-001",
        embed_dim=768,
        llm_config={"requests_per_minute": 600, "max_429_retries": 0},
        sdk_client=SimpleNamespace(models=_FakeModels(generate_fn=gen)),
        sleep_fn=lambda _: None,
    )
    res = client.judge(
        _sample_post(),
        _sample_candidates()[:1],
        system_prompt="Judge strictly.",
        prompt_version="judge_v1",
    )
    assert seen_models == ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]
    assert res.model_version == "gemini-3.1-flash-lite"
    assert res.used_fallback_model is True


def test_gemini_client_uses_minimal_thinking_level_by_default_and_falls_back_to_budget():
    seen_configs = []

    def gen(**kwargs):
        tc = kwargs["config"].thinking_config
        seen_configs.append((tc.thinking_budget, tc.thinking_level))
        if tc.thinking_level is not None:
            raise _FakeThinkingBudgetErr("thinking_level is not supported; use thinking_budget")
        return SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    content=SimpleNamespace(
                        parts=[
                            SimpleNamespace(
                                thought=False,
                                text='{"results":[{"agent_id":"phonepe","relevant":true,"score":0.9,"matched_interest":"UPI cashback","reason":"Match."}]}',
                            )
                        ]
                    )
                )
            ],
            usage_metadata=SimpleNamespace(
                prompt_token_count=100, candidates_token_count=30, thoughts_token_count=0
            ),
        )

    client = GeminiLLMClient(
        api_key="fake",
        judge_model="gemini-3.5-flash-lite",
        judge_fallback_model="gemini-3.1-flash-lite",
        embed_model="gemini-embedding-001",
        embed_dim=768,
        llm_config={"requests_per_minute": 600},
        sdk_client=SimpleNamespace(models=_FakeModels(generate_fn=gen)),
        sleep_fn=lambda _: None,
    )
    res = client.judge(
        _sample_post(),
        _sample_candidates()[:1],
        system_prompt="Judge strictly.",
        prompt_version="judge_v1",
    )
    assert res.results[0].agent_id == "phonepe"
    assert str(seen_configs[0][1]).endswith("MINIMAL")
    assert seen_configs[1][0] == 0


def test_gemini_embed_batches_and_l2_normalizes():
    batch_sizes: list[int] = []

    def emb(**kwargs):
        batch = kwargs["contents"]
        batch_sizes.append(len(batch))
        return SimpleNamespace(
            embeddings=[SimpleNamespace(values=[3.0, 4.0] + [0.0] * 766) for _ in batch]
        )

    client = GeminiLLMClient(
        api_key="fake",
        judge_model="gemini-3.5-flash-lite",
        judge_fallback_model="gemini-3.1-flash-lite",
        embed_model="gemini-embedding-001",
        embed_dim=768,
        llm_config={"requests_per_minute": 600, "embed_batch_size": 2},
        sdk_client=SimpleNamespace(models=_FakeModels(embed_fn=emb)),
        sleep_fn=lambda _: None,
    )
    vecs = client.embed(["a", "b", "c"])
    assert batch_sizes == [2, 1]
    assert len(vecs) == 3
    for v in vecs:
        assert len(v) == 768
        assert pytest.approx(float(np.linalg.norm(v)), abs=1e-5) == 1.0


def test_gemini_raises_rate_limit_when_exhausted():
    def gen(**kwargs):
        raise _FakeRateLimitErr("429 RESOURCE_EXHAUSTED")

    client = GeminiLLMClient(
        api_key="fake",
        judge_model="gemini-3.5-flash-lite",
        judge_fallback_model="gemini-3.5-flash-lite",
        embed_model="gemini-embedding-001",
        embed_dim=768,
        llm_config={"requests_per_minute": 600, "max_429_retries": 1},
        sdk_client=SimpleNamespace(models=_FakeModels(generate_fn=gen)),
        sleep_fn=lambda _: None,
    )
    with pytest.raises(LLMRateLimitError):
        client.judge(
            _sample_post(),
            _sample_candidates()[:1],
            system_prompt="Judge strictly.",
            prompt_version="judge_v1",
        )


@pytest.mark.live
def test_live_gemini_embed_and_judge_smoke():
    """Live Gemini API smoke test (skipped by default; run via `make test-live`)."""
    from app.llm.gemini import get_llm_client
    from app.routing.judge import load_judge_prompt

    client = get_llm_client()
    vecs = client.embed(["5% off all deliveries on Diwali."])
    assert len(vecs) == 1
    assert len(vecs[0]) == 768
    assert pytest.approx(float(np.linalg.norm(vecs[0])), abs=1e-4) == 1.0

    res = client.judge(
        _sample_post(),
        _sample_candidates(),
        system_prompt=load_judge_prompt("judge_v1"),
        prompt_version="judge_v1",
    )
    assert res.thoughts_tokens == 0
    by_id = {item.agent_id: item for item in res.results}
    assert by_id["phonepe"].relevant is True
    assert by_id["bajaj_auto"].relevant is False
