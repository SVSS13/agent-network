from __future__ import annotations

import json
import logging
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.core.config import get_app_config
from app.core.vectors import hash_normalized_text
from app.llm.base import (
    CandidateProfile,
    JudgeItem,
    LLMClient,
    LLMError,
    LLMInvalidOutputError,
    PostInput,
)
from app.routing.validators import (
    ScoreOutOfRangeError,
    ValidatorEvent,
    validate_judge_items,
)

logger = logging.getLogger(__name__)

PROMPTS_DIR = Path(__file__).resolve().parents[1] / "llm" / "prompts"


class JudgeExecutionError(Exception):
    """Raised when the judge cannot produce a valid response after retries (triggers fallback)."""


@lru_cache(maxsize=8)
def load_judge_prompt(prompt_version: str) -> str:
    path = PROMPTS_DIR / f"{prompt_version}.md"
    if not path.exists():
        raise FileNotFoundError(f"Judge prompt file not found: {path}")
    return path.read_text(encoding="utf-8").strip()


class JudgeCache:
    """Judge verdict cache keyed on (post_hash, agent_id, profile_version, prompt_version).

    Uses Redis TTL when available and falls back transparently to a thread-safe in-process LRU.
    """

    def __init__(
        self,
        redis_client: Any | None = None,
        *,
        ttl_seconds: int = 86400,
        max_local_entries: int = 4096,
    ) -> None:
        self._redis = redis_client
        self._ttl = int(ttl_seconds)
        self._max_local = int(max_local_entries)
        self._local: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def make_key(
        post_hash: str, agent_id: str, profile_version: int, prompt_version: str
    ) -> str:
        return f"judge:{prompt_version}:{post_hash}:{agent_id}:v{profile_version}"

    def get(
        self, post_hash: str, agent_id: str, profile_version: int, prompt_version: str
    ) -> tuple[JudgeItem, str] | None:
        key = self.make_key(post_hash, agent_id, profile_version, prompt_version)
        if self._redis is not None:
            try:
                raw = self._redis.get(key)
                if raw:
                    data = json.loads(raw)
                    return JudgeItem.model_validate(data["item"]), str(data["model_version"])
            except Exception:
                pass

        now = time.monotonic()
        with self._lock:
            entry = self._local.get(key)
            if entry is None:
                return None
            expires_at, data = entry
            if expires_at < now:
                self._local.pop(key, None)
                return None
            self._local.move_to_end(key)
            return JudgeItem.model_validate(data["item"]), str(data["model_version"])

    def set(
        self,
        post_hash: str,
        agent_id: str,
        profile_version: int,
        prompt_version: str,
        *,
        item: JudgeItem,
        model_version: str,
    ) -> None:
        key = self.make_key(post_hash, agent_id, profile_version, prompt_version)
        payload = {"item": item.model_dump(), "model_version": model_version}
        if self._redis is not None:
            try:
                self._redis.setex(key, self._ttl, json.dumps(payload))
            except Exception:
                pass

        with self._lock:
            self._local[key] = (time.monotonic() + self._ttl, payload)
            self._local.move_to_end(key)
            while len(self._local) > self._max_local:
                self._local.popitem(last=False)


@dataclass
class JudgeBatchSummary:
    items: dict[str, JudgeItem]
    validator_events: list[ValidatorEvent] = field(default_factory=list)
    flag_post: bool = False
    model_version: str = ""
    prompt_version: str = ""
    prompt_tokens: int = 0
    output_tokens: int = 0
    thoughts_tokens: int = 0
    estimated_cost_usd: float = 0.0
    latency_ms: float = 0.0
    cache_hits: int = 0
    cache_misses: int = 0
    batches_called: int = 0


class JudgeRunner:
    """Runs batched, cached, validated LLM relevance judgments for one post."""

    def __init__(
        self,
        llm: LLMClient,
        *,
        cache: JudgeCache | None = None,
        prompt_version: str | None = None,
        batch_size: int | None = None,
        llm_relevant_threshold: float | None = None,
    ) -> None:
        cfg = get_app_config()
        llm_cfg = cfg["llm"]
        scoring_cfg = cfg["scoring"]

        self.llm = llm
        self.prompt_version = prompt_version or str(llm_cfg.get("prompt_version", "judge_v1"))
        self.batch_size = int(batch_size or llm_cfg.get("judge_batch_size", 10))
        self.llm_relevant_threshold = float(
            llm_relevant_threshold
            if llm_relevant_threshold is not None
            else scoring_cfg.get("threshold", 0.60)
        )
        self.cache = cache or JudgeCache(
            ttl_seconds=int(llm_cfg.get("judge_cache_ttl_seconds", 86400))
        )

    def evaluate(
        self,
        post: PostInput,
        candidates: list[CandidateProfile],
        *,
        post_hash: str | None = None,
        use_cache: bool = True,
    ) -> JudgeBatchSummary:
        summary = JudgeBatchSummary(items={}, prompt_version=self.prompt_version)
        if not candidates:
            return summary

        p_hash = post_hash or hash_normalized_text(post.text)
        uncached: list[CandidateProfile] = []

        # 1. Check judge cache per (post_hash, agent_id, profile_version, prompt_version)
        for cand in candidates:
            if use_cache:
                cached = self.cache.get(
                    p_hash, cand.agent_id, cand.profile_version, self.prompt_version
                )
                if cached is not None:
                    item, model_ver = cached
                    summary.items[cand.agent_id] = item
                    summary.cache_hits += 1
                    if not summary.model_version:
                        summary.model_version = model_ver
                    continue
            uncached.append(cand)
            summary.cache_misses += 1

        if not uncached:
            return summary

        system_prompt = load_judge_prompt(self.prompt_version)

        # 2. Evaluate uncached candidates in batches (default 10)
        for start in range(0, len(uncached), self.batch_size):
            batch = uncached[start : start + self.batch_size]
            batch_validated = None
            batch_response = None
            last_err: Exception | None = None

            # Retry ONCE on invalid JSON or out-of-range score (per validator table)
            for attempt in range(2):
                try:
                    batch_response = self.llm.judge(
                        post,
                        batch,
                        system_prompt=system_prompt,
                        prompt_version=self.prompt_version,
                    )
                    batch_validated = validate_judge_items(
                        batch_response.results,
                        batch,
                        llm_relevant_threshold=self.llm_relevant_threshold,
                    )
                    break
                except (LLMInvalidOutputError, ScoreOutOfRangeError) as exc:
                    last_err = exc
                    logger.warning(
                        "Judge batch attempt %d/2 failed validation/JSON (%s); %s",
                        attempt + 1,
                        exc,
                        "retrying once" if attempt == 0 else "aborting to fallback",
                    )
                except LLMError as exc:
                    raise JudgeExecutionError(f"LLM judge failed: {exc}") from exc

            if batch_validated is None or batch_response is None:
                raise JudgeExecutionError(
                    f"Judge output remained invalid after retry: {last_err}"
                )

            summary.batches_called += 1
            summary.model_version = batch_response.model_version
            summary.prompt_tokens += batch_response.prompt_tokens
            summary.output_tokens += batch_response.output_tokens
            summary.thoughts_tokens += batch_response.thoughts_tokens
            summary.estimated_cost_usd = round(
                summary.estimated_cost_usd + batch_response.estimated_cost_usd, 8
            )
            summary.latency_ms = round(summary.latency_ms + batch_response.latency_ms, 2)
            summary.validator_events.extend(batch_validated.events)
            if batch_validated.flag_post:
                summary.flag_post = True

            for cand in batch:
                item = batch_validated.items[cand.agent_id]
                summary.items[cand.agent_id] = item
                if use_cache:
                    self.cache.set(
                        p_hash,
                        cand.agent_id,
                        cand.profile_version,
                        self.prompt_version,
                        item=item,
                        model_version=batch_response.model_version,
                    )

        return summary
