"""Deterministic StubEmbedder and StubLLM backed by recorded fixture snapshots.

Replays real L2-normalized 768-dim Gemini embeddings from tests/fixtures/embeddings.npz
and real judge verdicts for post_01 from tests/fixtures/post_01_judge.json without
making any network or Gemini API calls.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np

from app.core.vectors import hash_normalized_text, l2_normalize
from app.llm.base import CandidateProfile, JudgeItem, JudgeResponse, LLMClient, PostInput

FIXTURES_DIR = Path(__file__).resolve().parent
EMBEDDINGS_NPZ = FIXTURES_DIR / "embeddings.npz"
EMBEDDINGS_INDEX_JSON = FIXTURES_DIR / "embeddings_index.json"
POST_01_JUDGE_JSON = FIXTURES_DIR / "post_01_judge.json"


class StubEmbedder:
    """Returns recorded real embeddings for seeded profiles/posts without calling Gemini."""

    def __init__(
        self,
        *,
        npz_path: Path = EMBEDDINGS_NPZ,
        index_path: Path = EMBEDDINGS_INDEX_JSON,
    ) -> None:
        self._index: dict[str, Any] = json.loads(index_path.read_text(encoding="utf-8"))
        self.dim: int = int(self._index["embed_dim"])
        with np.load(npz_path) as data:
            prof_mat = np.asarray(data["profile_embeddings"], dtype=np.float32)
            post_mat = np.asarray(data["post_embeddings"], dtype=np.float32)

        self._profile_by_id: dict[str, list[float]] = {
            aid: prof_mat[i].tolist() for i, aid in enumerate(self._index["agent_ids"])
        }
        self._post_by_id: dict[str, list[float]] = {
            pid: post_mat[i].tolist() for i, pid in enumerate(self._index["post_ids"])
        }
        self._profile_hash_to_id: dict[str, str] = dict(self._index["profile_text_hashes"])
        self._post_hash_to_id: dict[str, str] = dict(self._index["post_text_hashes"])

    def profile_vector(self, agent_id: str) -> list[float]:
        return list(self._profile_by_id[agent_id])

    def post_vector(self, post_id: str) -> list[float]:
        return list(self._post_by_id[post_id])

    def _deterministic_fallback_vector(self, text: str) -> list[float]:
        digest = hashlib.sha256(text.encode("utf-8")).digest()
        seed = int.from_bytes(digest[:8], "big")
        rng = np.random.default_rng(seed)
        raw = rng.standard_normal(self.dim).astype(np.float32)
        return l2_normalize(raw, expected_dim=self.dim)

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            h = hash_normalized_text(text)
            if h in self._profile_hash_to_id:
                vectors.append(self.profile_vector(self._profile_hash_to_id[h]))
            elif h in self._post_hash_to_id:
                vectors.append(self.post_vector(self._post_hash_to_id[h]))
            else:
                vectors.append(self._deterministic_fallback_vector(text))
        return vectors


class StubLLM(LLMClient):
    """LLMClient backed by StubEmbedder and recorded post_01 judge verdicts."""

    def __init__(
        self,
        *,
        embedder: StubEmbedder | None = None,
        judge_fixture_path: Path = POST_01_JUDGE_JSON,
    ) -> None:
        self.embedder = embedder or StubEmbedder()
        payload = json.loads(judge_fixture_path.read_text(encoding="utf-8"))
        self._fixture_post_id: str = str(payload["post_id"])
        self._model_version: str = str(payload["model_version"])
        self._prompt_version: str = str(payload["prompt_version"])
        self._decisions_by_agent: dict[str, dict[str, Any]] = {
            item["agent_id"]: item for item in payload["decisions"]
        }

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self.embedder.embed(texts)

    def judge(
        self,
        post: PostInput,
        candidates: list[CandidateProfile],
        *,
        system_prompt: str,
        prompt_version: str,
    ) -> JudgeResponse:
        results: list[JudgeItem] = []
        for cand in candidates:
            recorded = (
                self._decisions_by_agent.get(cand.agent_id)
                if post.id == self._fixture_post_id
                else None
            )
            if recorded is not None:
                results.append(
                    JudgeItem(
                        agent_id=cand.agent_id,
                        relevant=bool(recorded["relevant"]),
                        score=float(recorded["score"]),
                        matched_interest=recorded.get("matched_interest"),
                        reason=str(recorded.get("reason", "")),
                    )
                )
            else:
                results.append(
                    JudgeItem(
                        agent_id=cand.agent_id,
                        relevant=False,
                        score=0.05,
                        matched_interest=None,
                        reason="No recorded relevance match in offline test fixture.",
                    )
                )

        return JudgeResponse(
            results=results,
            raw_text="{}",
            model_version=self._model_version,
            prompt_version=prompt_version or self._prompt_version,
            prompt_tokens=250 * max(1, len(candidates)),
            output_tokens=45 * max(1, len(candidates)),
            thoughts_tokens=0,
            estimated_cost_usd=0.00025,
            latency_ms=8.5,
            used_fallback_model=False,
        )
