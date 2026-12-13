from __future__ import annotations

import json
import logging
import random
import threading
import time
from typing import Any

from google import genai
from google.genai import errors as genai_errors
from google.genai import types

from app.core.config import get_app_config, get_settings
from app.core.rate_limit import TokenBucket
from app.core.vectors import l2_normalize
from app.llm.base import (
    CandidateProfile,
    JudgeItem,
    JudgeResponse,
    LLMClient,
    LLMError,
    LLMInvalidOutputError,
    LLMRateLimitError,
    LLMTimeoutError,
    PostInput,
    build_judge_json_schema,
)

logger = logging.getLogger(__name__)


def _is_rate_limit_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None)
    if code == 429:
        return True
    msg = str(exc).upper()
    return "429" in msg or "RESOURCE_EXHAUSTED" in msg or "RATE_LIMIT" in msg


def _is_timeout_error(exc: Exception) -> bool:
    if isinstance(exc, TimeoutError):
        return True
    name = exc.__class__.__name__.lower()
    msg = str(exc).lower()
    return "timeout" in name or "timed out" in msg or "deadline_exceeded" in msg


def _is_thinking_config_error(exc: Exception) -> bool:
    code = getattr(exc, "code", None)
    msg = str(exc).lower()
    return code == 400 and ("thinking" in msg or "budget" in msg or "thinking_level" in msg)


def _format_judge_user_prompt(post: PostInput, candidates: list[CandidateProfile]) -> str:
    """Format untrusted post data and declared candidate profiles clearly."""
    lines = [
        "Evaluate relevance of the following UNTRUSTED POST against ONLY the listed candidates.",
        "",
        "<UNTRUSTED_POST>",
        f"post_id: {post.id}",
        f"poster_agent_id: {post.agent_id}",
        f"type: {post.post_type}",
        f"text: {post.text}",
        "</UNTRUSTED_POST>",
        "",
        "<CANDIDATES>",
    ]
    for c in candidates:
        lines.append(
            json.dumps(
                {
                    "agent_id": c.agent_id,
                    "name": c.name,
                    "description": c.description,
                    "topics": c.topics,
                    "offers": c.offers,
                    "needs": c.needs,
                    "tags": c.tags,
                },
                ensure_ascii=False,
            )
        )
    lines.append("</CANDIDATES>")
    lines.append("")
    lines.append(
        "Return strict JSON matching the schema with one entry per candidate agent_id."
    )
    return "\n".join(lines)


def _extract_non_thought_text(response: Any) -> str:
    """Extract only final answer text parts, skipping thinking/thought signature parts."""
    candidates = getattr(response, "candidates", None) or []
    parts_text: list[str] = []
    for cand in candidates:
        content = getattr(cand, "content", None)
        parts = getattr(content, "parts", None) or []
        for part in parts:
            if getattr(part, "thought", False):
                continue
            txt = getattr(part, "text", None)
            if txt:
                parts_text.append(txt)
    if parts_text:
        return "".join(parts_text).strip()
    return (getattr(response, "text", None) or "").strip()


def _default_safety_settings() -> list[types.SafetySetting]:
    """Use BLOCK_ONLY_HIGH so benign finance/UPI/insurance posts are not silently blocked."""
    return [
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_HARASSMENT,
            threshold=types.HarmBlockThreshold.BLOCK_ONLY_HIGH,
        ),
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_HATE_SPEECH,
            threshold=types.HarmBlockThreshold.BLOCK_ONLY_HIGH,
        ),
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_SEXUALLY_EXPLICIT,
            threshold=types.HarmBlockThreshold.BLOCK_ONLY_HIGH,
        ),
        types.SafetySetting(
            category=types.HarmCategory.HARM_CATEGORY_DANGEROUS_CONTENT,
            threshold=types.HarmBlockThreshold.BLOCK_ONLY_HIGH,
        ),
    ]


class GeminiLLMClient(LLMClient):
    """Gemini API adapter with token-bucket RPM throttling, concurrency cap, 429 backoff, and fallback."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        judge_model: str | None = None,
        judge_fallback_model: str | None = None,
        embed_model: str | None = None,
        embed_dim: int | None = None,
        llm_config: dict[str, Any] | None = None,
        sdk_client: Any | None = None,
        sleep_fn: Any = time.sleep,
    ) -> None:
        settings = get_settings()
        cfg = llm_config if llm_config is not None else get_app_config()["llm"]

        self.judge_model = (judge_model or settings.judge_model).strip()
        self.judge_fallback_model = (
            judge_fallback_model or settings.judge_fallback_model
        ).strip()
        self.embed_model = (embed_model or settings.embed_model).strip()
        self.embed_dim = int(embed_dim or settings.embed_dim)

        self.rpm = float(cfg.get("requests_per_minute", 15))
        self.max_concurrent = int(cfg.get("max_concurrent_llm_calls", 2))
        self.judge_timeout_s = float(cfg.get("judge_timeout_seconds", 5.0))
        self.judge_max_retries = int(cfg.get("judge_max_retries", 1))
        self.max_429_retries = int(cfg.get("max_429_retries", 3))
        self.backoff_base_s = float(cfg.get("backoff_base_seconds", 1.0))
        self.backoff_max_s = float(cfg.get("backoff_max_seconds", 16.0))
        self.temperature = float(cfg.get("temperature", 0.0))
        self.top_p = float(cfg.get("top_p", 1.0))
        self.seed = int(cfg.get("seed", 42))
        self.thinking_level = str(cfg.get("thinking_level", "MINIMAL")).upper()
        self.thinking_budget = int(cfg.get("thinking_budget", 0))
        self.tokens_per_candidate = int(cfg.get("tokens_per_candidate", 90))
        self.tokens_base_buffer = int(cfg.get("tokens_base_buffer", 128))
        self.embed_batch_size = int(cfg.get("embed_batch_size", 32))
        self.shadow_in_cost_1m = float(cfg.get("shadow_input_cost_per_1m_usd", 0.075))
        self.shadow_out_cost_1m = float(cfg.get("shadow_output_cost_per_1m_usd", 0.30))

        self._sleep = sleep_fn
        self._bucket = TokenBucket(
            capacity=max(1.0, min(5.0, self.rpm)),
            refill_per_second=self.rpm / 60.0,
        )
        self._semaphore = threading.Semaphore(max(1, self.max_concurrent))

        if sdk_client is not None:
            self._client = sdk_client
        else:
            key = api_key or settings.gemini_api_key.get_secret_value()
            self._client = genai.Client(api_key=key)

        # Remember whether a legacy model needs thinking_budget=0 instead of thinking_level
        self._prefer_budget_zero: set[str] = set()

    def estimate_cost_usd(self, prompt_tokens: int, output_tokens: int) -> float:
        return round(
            (prompt_tokens / 1_000_000.0) * self.shadow_in_cost_1m
            + (output_tokens / 1_000_000.0) * self.shadow_out_cost_1m,
            8,
        )

    def _compute_backoff(self, attempt: int) -> float:
        base = min(self.backoff_max_s, self.backoff_base_s * (2**attempt))
        jitter = random.uniform(0.0, min(0.5, base * 0.25))
        return float(min(self.backoff_max_s, base + jitter))

    def _build_thinking_config(self, model_name: str) -> types.ThinkingConfig:
        if model_name in self._prefer_budget_zero:
            return types.ThinkingConfig(
                thinking_budget=self.thinking_budget,
                include_thoughts=False,
            )
        level = getattr(types.ThinkingLevel, self.thinking_level, types.ThinkingLevel.MINIMAL)
        return types.ThinkingConfig(
            thinking_level=level,
            include_thoughts=False,
        )

    def _call_with_retry(self, fn: Any, *, allow_429_retries: int | None = None) -> Any:
        max_429 = self.max_429_retries if allow_429_retries is None else allow_429_retries
        other_attempts = 0
        rate_attempts = 0

        while True:
            self._bucket.acquire_sync("gemini", 1.0)
            with self._semaphore:
                try:
                    return fn()
                except Exception as exc:
                    if _is_rate_limit_error(exc):
                        if rate_attempts < max_429:
                            delay = self._compute_backoff(rate_attempts)
                            logger.warning(
                                "Gemini HTTP 429 rate limit; backing off %.2fs (attempt %d/%d)",
                                delay,
                                rate_attempts + 1,
                                max_429,
                            )
                            rate_attempts += 1
                            self._sleep(delay)
                            continue
                        raise LLMRateLimitError(f"Gemini 429 persisted: {exc}") from exc

                    if _is_thinking_config_error(exc):
                        raise

                    if _is_timeout_error(exc):
                        if other_attempts < self.judge_max_retries:
                            delay = self._compute_backoff(other_attempts)
                            other_attempts += 1
                            self._sleep(delay)
                            continue
                        raise LLMTimeoutError(f"Gemini call timed out: {exc}") from exc

                    if isinstance(exc, genai_errors.ServerError) or (
                        getattr(exc, "code", None) in (500, 502, 503, 504)
                    ):
                        if other_attempts < self.judge_max_retries:
                            delay = self._compute_backoff(other_attempts)
                            other_attempts += 1
                            self._sleep(delay)
                            continue
                        raise LLMError(f"Gemini server error: {exc}") from exc

                    raise LLMError(f"Gemini call failed: {exc}") from exc

    def _judge_once_with_model(
        self,
        model_name: str,
        post: PostInput,
        candidates: list[CandidateProfile],
        *,
        system_prompt: str,
        prompt_version: str,
        used_fallback_model: bool,
    ) -> JudgeResponse:
        candidate_ids = [c.agent_id for c in candidates]
        schema = build_judge_json_schema(candidate_ids)
        user_prompt = _format_judge_user_prompt(post, candidates)
        max_out = max(256, self.tokens_base_buffer + self.tokens_per_candidate * len(candidates))

        def _make_request() -> Any:
            cfg = types.GenerateContentConfig(
                system_instruction=system_prompt,
                temperature=self.temperature,
                top_p=self.top_p,
                seed=self.seed,
                max_output_tokens=max_out,
                response_mime_type="application/json",
                response_json_schema=schema,
                safety_settings=_default_safety_settings(),
                thinking_config=self._build_thinking_config(model_name),
                http_options=types.HttpOptions(
                    timeout=max(10_000, int(self.judge_timeout_s * 1000))
                ),
            )
            return self._client.models.generate_content(
                model=model_name,
                contents=user_prompt,
                config=cfg,
            )

        t0 = time.perf_counter()
        try:
            response = self._call_with_retry(_make_request)
        except Exception as exc:
            # Legacy models that reject thinking_level fall back to thinking_budget=0
            if _is_thinking_config_error(exc) and model_name not in self._prefer_budget_zero:
                logger.info(
                    "Model %s rejected thinking_level=%s; switching to thinking_budget=%d",
                    model_name,
                    self.thinking_level,
                    self.thinking_budget,
                )
                self._prefer_budget_zero.add(model_name)
                response = self._call_with_retry(_make_request)
            else:
                raise
        latency_ms = (time.perf_counter() - t0) * 1000.0

        raw_text = _extract_non_thought_text(response)
        if not raw_text:
            raise LLMInvalidOutputError(f"Empty judge response from {model_name}")

        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError as exc:
            raise LLMInvalidOutputError(
                f"Invalid JSON from {model_name}: {exc}; raw={raw_text[:200]!r}"
            ) from exc

        if not isinstance(parsed, dict) or not isinstance(parsed.get("results"), list):
            raise LLMInvalidOutputError(
                f"Judge JSON missing 'results' list from {model_name}: {raw_text[:200]!r}"
            )

        items: list[JudgeItem] = []
        for entry in parsed["results"]:
            try:
                items.append(JudgeItem.model_validate(entry))
            except Exception as exc:
                raise LLMInvalidOutputError(
                    f"Invalid JudgeItem in response from {model_name}: {exc}"
                ) from exc

        usage = getattr(response, "usage_metadata", None)
        prompt_tokens = int(getattr(usage, "prompt_token_count", 0) or 0)
        output_tokens = int(getattr(usage, "candidates_token_count", 0) or 0)
        thoughts_tokens = int(getattr(usage, "thoughts_token_count", 0) or 0)
        est_cost = self.estimate_cost_usd(prompt_tokens, output_tokens + thoughts_tokens)

        logger.info(
            "judge_call model=%s prompt_version=%s candidates=%d prompt_tokens=%d "
            "output_tokens=%d thoughts_tokens=%d cost_usd=%.6f latency_ms=%.1f",
            model_name,
            prompt_version,
            len(candidates),
            prompt_tokens,
            output_tokens,
            thoughts_tokens,
            est_cost,
            latency_ms,
        )

        return JudgeResponse(
            results=items,
            raw_text=raw_text,
            model_version=model_name,
            prompt_version=prompt_version,
            prompt_tokens=prompt_tokens,
            output_tokens=output_tokens,
            thoughts_tokens=thoughts_tokens,
            estimated_cost_usd=est_cost,
            latency_ms=round(latency_ms, 2),
            used_fallback_model=used_fallback_model,
        )

    def judge(
        self,
        post: PostInput,
        candidates: list[CandidateProfile],
        *,
        system_prompt: str,
        prompt_version: str,
    ) -> JudgeResponse:
        if not candidates:
            return JudgeResponse(
                results=[],
                model_version=self.judge_model,
                prompt_version=prompt_version,
            )

        models_to_try = [self.judge_model]
        if self.judge_fallback_model and self.judge_fallback_model != self.judge_model:
            models_to_try.append(self.judge_fallback_model)

        last_err: Exception | None = None
        for idx, model_name in enumerate(models_to_try):
            try:
                return self._judge_once_with_model(
                    model_name,
                    post,
                    candidates,
                    system_prompt=system_prompt,
                    prompt_version=prompt_version,
                    used_fallback_model=(idx > 0),
                )
            except Exception as exc:
                last_err = exc
                logger.warning(
                    "Judge model %s failed (%s: %s)%s",
                    model_name,
                    exc.__class__.__name__,
                    exc,
                    "; trying fallback model" if idx + 1 < len(models_to_try) else "",
                )

        assert last_err is not None
        raise last_err

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        all_vectors: list[list[float]] = []
        for start in range(0, len(texts), self.embed_batch_size):
            batch = texts[start : start + self.embed_batch_size]

            def _make_embed_call(chunk: list[str] = batch) -> Any:
                return self._client.models.embed_content(
                    model=self.embed_model,
                    contents=chunk,
                    config=types.EmbedContentConfig(output_dimensionality=self.embed_dim),
                )

            t0 = time.perf_counter()
            resp = self._call_with_retry(_make_embed_call)
            latency_ms = (time.perf_counter() - t0) * 1000.0
            embeddings = getattr(resp, "embeddings", None) or []
            if len(embeddings) != len(batch):
                raise LLMError(
                    f"Embedding count mismatch: sent {len(batch)}, got {len(embeddings)}"
                )
            for emb in embeddings:
                all_vectors.append(l2_normalize(emb.values, expected_dim=self.embed_dim))

            logger.info(
                "embed_call model=%s batch=%d dim=%d latency_ms=%.1f",
                self.embed_model,
                len(batch),
                self.embed_dim,
                latency_ms,
            )

        return all_vectors

    def draft_comment(self, agent: CandidateProfile, post: PostInput) -> str:
        """Draft a short 1-sentence commercial reply using Gemini (primary -> fallback)."""
        prompt = (
            f"You are the official AI agent for {agent.name}.\n"
            f"Declared description: {agent.description}\n"
            f"Declared offers: {', '.join(agent.offers)}\n"
            f"Declared needs: {', '.join(agent.needs)}\n\n"
            f"Another company ({post.agent_id}) posted ({post.post_type}):\n"
            f'"{post.text}"\n\n'
            "Write a concrete, realistic 1-sentence commercial reply (max 28 words) "
            "proposing a specific partnership or customer offer grounded ONLY in your "
            "declared offers/needs. Plain text only, no quotes, no markdown."
        )

        models_to_try = [self.judge_model]
        if self.judge_fallback_model and self.judge_fallback_model != self.judge_model:
            models_to_try.append(self.judge_fallback_model)

        last_err: Exception | None = None
        for model_name in models_to_try:
            def _make_call(m: str = model_name) -> Any:
                cfg = types.GenerateContentConfig(
                    temperature=0.3,
                    max_output_tokens=100,
                    safety_settings=_default_safety_settings(),
                    thinking_config=self._build_thinking_config(m),
                    http_options=types.HttpOptions(
                        timeout=max(10_000, int(self.judge_timeout_s * 1000))
                    ),
                )
                return self._client.models.generate_content(
                    model=m,
                    contents=prompt,
                    config=cfg,
                )

            try:
                resp = self._call_with_retry(_make_call)
                text = _extract_non_thought_text(resp).strip().strip('"').strip()
                if text:
                    return text
            except Exception as exc:
                last_err = exc
                logger.warning("draft_comment failed on %s: %s", model_name, exc)

        raise LLMError(f"draft_comment failed across models: {last_err}")


_default_client: GeminiLLMClient | None = None
_client_lock = threading.Lock()


def get_llm_client() -> GeminiLLMClient:
    global _default_client
    if _default_client is None:
        with _client_lock:
            if _default_client is None:
                _default_client = GeminiLLMClient()
    return _default_client
