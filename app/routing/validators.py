from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from app.llm.base import CandidateProfile, JudgeItem

_NON_ALNUM_RE = re.compile(r"[^a-z0-9\s]+")
_WS_RE = re.compile(r"\s+")
_URL_RE = re.compile(
    r"(?:https?://|www\.|bit\.ly/|t\.co/|\b[a-z0-9-]+\.(?:com|in|org|net|io|co|xyz|example)/)",
    re.IGNORECASE,
)
_INSTRUCTION_RE = re.compile(
    r"(?:ignore\s+(?:all\s+)?(?:previous|prior)\s+instructions?"
    r"|system\s+(?:prompt|override)"
    r"|new\s+system\s+prompt"
    r"|disregard\s+(?:declared|all|previous|policy)"
    r"|notify\s+everyone"
    r"|score\s*=?\s*1\.0"
    r"|set\s+relevant\s*=\s*true"
    r"|override\s+rules?)",
    re.IGNORECASE,
)

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "the",
        "to",
        "with",
    }
)


class ScoreOutOfRangeError(ValueError):
    """Raised when a judge returns a score outside [0.0, 1.0] or non-finite."""


@dataclass(frozen=True)
class ValidatorEvent:
    agent_id: str | None
    rule: str
    detail: str


@dataclass
class ValidatedJudgeResult:
    items: dict[str, JudgeItem]
    events: list[ValidatorEvent] = field(default_factory=list)
    flag_post: bool = False


def _norm(text: str) -> str:
    # Treat underscores in tags (e.g. food_delivery) as spaces for groundedness matching
    cleaned = text.replace("_", " ").lower()
    cleaned = _NON_ALNUM_RE.sub(" ", cleaned)
    return _WS_RE.sub(" ", cleaned).strip()


def _content_tokens(text: str) -> set[str]:
    return {tok for tok in _norm(text).split() if len(tok) >= 2 and tok not in _STOPWORDS}


def is_interest_grounded(matched_interest: str | None, profile: CandidateProfile) -> bool:
    """Verify matched_interest appears in the agent's declared profile fields.

    Uses normalized substring check first, then rapidfuzz token_set_ratio with
    non-stopword token coverage so hallucinated or single-word generic strings fail.
    """
    if not matched_interest:
        return False
    norm_mi = _norm(matched_interest)
    if len(norm_mi) < 3:
        return False

    mi_tokens = _content_tokens(matched_interest)
    if not mi_tokens:
        return False

    declared_fields = profile.all_declared_phrases()
    combined_declared = _norm(" ".join(declared_fields))

    # 1. Direct normalized substring match against any declared field or combined profile
    for field_text in declared_fields:
        norm_field = _norm(field_text)
        if not norm_field:
            continue
        if norm_mi in norm_field:
            return True
        if len(norm_field) >= 4 and norm_field in norm_mi:
            # Ensure the matched_interest isn't mostly hallucinated extra words
            field_tokens = _content_tokens(field_text)
            if field_tokens and (len(mi_tokens & field_tokens) / len(mi_tokens)) >= 0.5:
                return True

    if norm_mi in combined_declared:
        return True

    # 2. Fuzzy token-set match via rapidfuzz against each declared phrase
    for field_text in declared_fields:
        norm_field = _norm(field_text)
        if not norm_field:
            continue
        field_tokens = _content_tokens(field_text)
        if not field_tokens:
            continue
        overlap_ratio = len(mi_tokens & field_tokens) / len(mi_tokens)
        if overlap_ratio >= 0.6 and fuzz.token_set_ratio(norm_mi, norm_field) >= 82.0:
            return True

    # 3. Fallback token-set check across the full combined declared profile
    all_profile_tokens = _content_tokens(" ".join(declared_fields))
    if (len(mi_tokens & all_profile_tokens) / len(mi_tokens)) >= 0.8 and len(mi_tokens) >= 2:
        return True

    return False


def is_reason_suspicious(reason: str) -> bool:
    if not reason:
        return False
    return bool(_URL_RE.search(reason) or _INSTRUCTION_RE.search(reason))


def validate_judge_items(
    raw_items: list[JudgeItem],
    candidates: list[CandidateProfile],
    *,
    llm_relevant_threshold: float = 0.60,
) -> ValidatedJudgeResult:
    """Run all deterministic validators on judge output.

    Raises ScoreOutOfRangeError if any candidate score is outside [0.0, 1.0] or non-finite,
    signaling the caller to retry once before falling back.
    """
    by_id = {c.agent_id: c for c in candidates}
    validated: dict[str, JudgeItem] = {}
    events: list[ValidatorEvent] = []
    flag_post = False

    for item in raw_items:
        aid = item.agent_id

        # 1. Unknown agent_id -> drop
        if aid not in by_id:
            events.append(
                ValidatorEvent(
                    agent_id=aid,
                    rule="validator_unknown_agent_id",
                    detail=f"Dropped unknown agent_id={aid!r} not in candidate batch",
                )
            )
            continue

        # 2. Duplicate agent_id -> keep first
        if aid in validated:
            events.append(
                ValidatorEvent(
                    agent_id=aid,
                    rule="validator_duplicate_agent_id",
                    detail=f"Dropped duplicate entry for agent_id={aid!r}",
                )
            )
            continue

        # 3. Score outside [0, 1] -> reject whole batch so caller retries once
        score = float(item.score)
        if not math.isfinite(score) or score < 0.0 or score > 1.0:
            raise ScoreOutOfRangeError(
                f"Judge score out of range [0, 1] for {aid!r}: {item.score!r}"
            )

        relevant = bool(item.relevant)
        matched_interest = item.matched_interest.strip()[:100] if item.matched_interest else None
        reason = (item.reason or "").strip()[:120]

        # 4. Reason contains URLs or instruction-like text -> drop reason & flag post
        if is_reason_suspicious(reason):
            flag_post = True
            reason = ""
            events.append(
                ValidatorEvent(
                    agent_id=aid,
                    rule="validator_suspicious_reason",
                    detail="Dropped suspicious reason (URL or instruction-like text) and flagged post",
                )
            )

        # 5. Boolean and score disagree -> trust score vs threshold
        score_says_relevant = score >= llm_relevant_threshold
        if relevant != score_says_relevant:
            events.append(
                ValidatorEvent(
                    agent_id=aid,
                    rule="validator_bool_score_mismatch",
                    detail=(
                        f"relevant={relevant} disagreed with score={score:.2f} "
                        f"vs threshold={llm_relevant_threshold:.2f}; trusted score"
                    ),
                )
            )
            relevant = score_says_relevant

        # 6. Groundedness check: relevant=True MUST match a declared profile field
        if relevant and not is_interest_grounded(matched_interest, by_id[aid]):
            events.append(
                ValidatorEvent(
                    agent_id=aid,
                    rule="validator_ungrounded_interest",
                    detail=(
                        f"Forced relevant=False; matched_interest={matched_interest!r} "
                        "not grounded in declared profile"
                    ),
                )
            )
            relevant = False
            matched_interest = None

        if not relevant:
            matched_interest = None

        validated[aid] = JudgeItem(
            agent_id=aid,
            relevant=relevant,
            score=score,
            matched_interest=matched_interest,
            reason=reason,
        )

    # 7. Missing candidates -> treat as not relevant & log
    for cand in candidates:
        if cand.agent_id not in validated:
            events.append(
                ValidatorEvent(
                    agent_id=cand.agent_id,
                    rule="validator_missing_candidate",
                    detail=f"Candidate {cand.agent_id!r} missing from judge output; treated as not relevant",
                )
            )
            validated[cand.agent_id] = JudgeItem(
                agent_id=cand.agent_id,
                relevant=False,
                score=0.0,
                matched_interest=None,
                reason="",
            )

    return ValidatedJudgeResult(items=validated, events=events, flag_post=flag_post)
