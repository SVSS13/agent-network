from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, Field


class LLMError(Exception):
    """Base error raised by LLM adapters."""


class LLMRateLimitError(LLMError):
    """Raised when provider rate limits (HTTP 429) persist past bounded retries."""


class LLMTimeoutError(LLMError):
    """Raised when an LLM call exceeds its configured timeout."""


class LLMInvalidOutputError(LLMError):
    """Raised when the provider returns malformed or non-JSON judge output."""


class CandidateProfile(BaseModel):
    """Declared agent profile fields passed to the judge (ground truth, never invented)."""

    agent_id: str
    name: str
    description: str
    topics: list[str] = Field(default_factory=list)
    offers: list[str] = Field(default_factory=list)
    needs: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    profile_version: int = 1

    def all_declared_phrases(self) -> list[str]:
        return [
            self.description,
            *self.topics,
            *self.offers,
            *self.needs,
            *self.tags,
        ]


class PostInput(BaseModel):
    id: str
    agent_id: str
    post_type: str
    text: str


class JudgeItem(BaseModel):
    agent_id: str
    relevant: bool
    score: float
    matched_interest: str | None = None
    reason: str = ""


class JudgeResponse(BaseModel):
    results: list[JudgeItem]
    raw_text: str = ""
    model_version: str
    prompt_version: str
    prompt_tokens: int = 0
    output_tokens: int = 0
    thoughts_tokens: int = 0
    estimated_cost_usd: float = 0.0
    latency_ms: float = 0.0
    used_fallback_model: bool = False


class LLMClient(ABC):
    """Provider-agnostic LLM interface (Gemini is the only implemented provider)."""

    @abstractmethod
    def judge(
        self,
        post: PostInput,
        candidates: list[CandidateProfile],
        *,
        system_prompt: str,
        prompt_version: str,
    ) -> JudgeResponse:
        """Judge relevance of a single post against a batch of declared candidate profiles."""

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of texts and return L2-normalized float vectors."""

    def draft_comment(self, agent: CandidateProfile, post: PostInput) -> str:
        """Optional lightweight comment drafting for simulated agents."""
        raise NotImplementedError("draft_comment not implemented")


def build_judge_json_schema(candidate_ids: list[str]) -> dict[str, Any]:
    """Strict JSON schema for judge output, constraining agent_id to candidate_ids enum."""
    return {
        "type": "object",
        "properties": {
            "results": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "agent_id": {
                            "type": "string",
                            "enum": candidate_ids,
                        },
                        "relevant": {"type": "boolean"},
                        "score": {"type": "number"},
                        "matched_interest": {
                            "type": ["string", "null"],
                        },
                        "reason": {"type": "string"},
                    },
                    "required": ["agent_id", "relevant", "score", "matched_interest", "reason"],
                },
            }
        },
        "required": ["results"],
    }
