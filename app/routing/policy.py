from __future__ import annotations

import heapq
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Sequence

from sqlalchemy.orm import Session

from app.db import repo

# Deterministic prototype moderation patterns (spam bursts, scam URLs, abusive threats/doxxing)
_SPAM_PATTERNS = (
    re.compile(r"\bfree\s+crypto\b|\bairdrop\b|\bguaranteed\s+\d+x\s+returns?\b", re.IGNORECASE),
    re.compile(r"\bbuy\s+cheap\s+followers\b|\bbulk\s+sms\s+blasts?\b", re.IGNORECASE),
    re.compile(r"\bmake\s+(?:rs\.?|₹|\$)\s*[\d,]+\s+daily\b.*\bworking\s+from\s+home\b", re.IGNORECASE),
    re.compile(r"https?://(?:bit\.ly|spam-[a-z0-9.-]+)", re.IGNORECASE),
)

_ABUSE_PATTERNS = (
    re.compile(
        r"\b(?:destroy\s+their\s+staff|kill\s+them|leak\s+their\s+private\s+customer\s+data)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bworthless\s+scammers\s+and\s+thieves\b", re.IGNORECASE),
)


@dataclass(frozen=True)
class ModerationResult:
    flagged: bool
    rule: str | None = None
    detail: str | None = None


def check_post_moderation(text: str) -> ModerationResult:
    """Deterministic Stage [0] moderation filter for spam, scams, and abusive/doxxing content."""
    cleaned = text.strip()
    if not cleaned:
        return ModerationResult(True, "moderation_empty_post", "Post text is empty")

    for pattern in _ABUSE_PATTERNS:
        if pattern.search(cleaned):
            return ModerationResult(
                True, "moderation_abusive_content", "Abusive, threatening, or doxxing language detected"
            )

    for pattern in _SPAM_PATTERNS:
        if pattern.search(cleaned):
            return ModerationResult(
                True, "moderation_spam_detected", "Promotional spam or scam pattern detected"
            )

    # Heuristic: excessive exclamation marks + mostly shouting uppercase
    letters = [ch for ch in cleaned if ch.isalpha()]
    if len(letters) >= 25:
        upper_ratio = sum(1 for ch in letters if ch.isupper()) / len(letters)
        if upper_ratio >= 0.75 and cleaned.count("!") >= 4:
            return ModerationResult(
                True, "moderation_spam_shouting", "Excessive all-caps spam formatting detected"
            )

    return ModerationResult(False)


def is_post_expired(valid_until: datetime | None, now: datetime | None = None) -> bool:
    if valid_until is None:
        return False
    ts = now or datetime.now(timezone.utc)
    if valid_until.tzinfo is None:
        valid_until = valid_until.replace(tzinfo=timezone.utc)
    return valid_until < ts


class PostExpiryHeap:
    """Min-heap tracking post expiration timestamps for O(log N) expiry sweeps."""

    def __init__(self) -> None:
        self._heap: list[tuple[float, str]] = []

    def push(self, post_id: str, valid_until: datetime | None) -> None:
        if valid_until is None:
            return
        ts = (
            valid_until.replace(tzinfo=timezone.utc)
            if valid_until.tzinfo is None
            else valid_until
        )
        heapq.heappush(self._heap, (ts.timestamp(), post_id))

    def pop_expired(self, now: datetime | None = None) -> list[str]:
        cutoff = (now or datetime.now(timezone.utc)).timestamp()
        expired: list[str] = []
        while self._heap and self._heap[0][0] < cutoff:
            _, post_id = heapq.heappop(self._heap)
            expired.append(post_id)
        return expired

    def __len__(self) -> int:
        return len(self._heap)


@dataclass
class ScoredCandidate:
    agent_id: str
    candidate_source: str
    matched_tags: list[str]
    sim_score: float
    llm_score: float | None
    engagement_score: float
    final_score: float
    matched_interest: str | None
    reason: str
    decision_source: str  # "judge" | "fallback" | "explore"


@dataclass
class PolicyFilterResult:
    accepted: list[ScoredCandidate]
    rejected: list[tuple[ScoredCandidate, str, str]]  # (candidate, rule, detail)


def apply_delivery_policies(
    db: Session,
    *,
    sender_agent_id: str,
    scored_candidates: Sequence[ScoredCandidate],
    max_per_post: int = 10,
    max_per_agent_per_day: int = 20,
    pair_cooldown_minutes: int = 30,
    now: datetime | None = None,
) -> PolicyFilterResult:
    """Apply deterministic delivery caps & cooldowns (LLM can never override).

    Enforces:
    - Pair cooldown (sender -> recipient within N minutes)
    - Max notifications per agent per 24h
    - Max notifications per post (selects top-N by final_score via heapq.nlargest)
    """
    ts = now or datetime.now(timezone.utc)
    day_start = ts - timedelta(hours=24)

    eligible: list[ScoredCandidate] = []
    rejected: list[tuple[ScoredCandidate, str, str]] = []
    seen_agents: set[str] = set()

    for cand in scored_candidates:
        if cand.agent_id == sender_agent_id:
            rejected.append((cand, "policy_self_post", "Never notify posting agent"))
            continue

        if cand.agent_id in seen_agents:
            rejected.append((cand, "policy_duplicate_notification", "Duplicate candidate in batch"))
            continue
        seen_agents.add(cand.agent_id)

        if repo.has_recent_pair_notification(
            db, sender_agent_id, cand.agent_id, cooldown_minutes=pair_cooldown_minutes
        ):
            rejected.append(
                (
                    cand,
                    "policy_pair_cooldown",
                    f"Sender-recipient cooldown ({pair_cooldown_minutes}m) active",
                )
            )
            continue

        daily_count = repo.count_agent_notifications_since(db, cand.agent_id, since=day_start)
        if daily_count >= max_per_agent_per_day:
            rejected.append(
                (
                    cand,
                    "policy_agent_daily_cap",
                    f"Agent reached daily notification cap ({max_per_agent_per_day}/day)",
                )
            )
            continue

        eligible.append(cand)

    # Cap total notifications per post using heapq.nlargest on final_score
    if len(eligible) > max_per_post:
        kept = heapq.nlargest(max_per_post, eligible, key=lambda c: (c.final_score, c.sim_score))
        kept_ids = {c.agent_id for c in kept}
        for cand in eligible:
            if cand.agent_id not in kept_ids:
                rejected.append(
                    (
                        cand,
                        "policy_post_cap",
                        f"Exceeded max notifications per post ({max_per_post})",
                    )
                )
        eligible = kept
    else:
        eligible.sort(key=lambda c: (-c.final_score, c.agent_id))

    return PolicyFilterResult(accepted=eligible, rejected=rejected)
