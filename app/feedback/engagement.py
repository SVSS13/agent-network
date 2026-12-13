from __future__ import annotations

import math
from typing import Sequence


def wilson_lower_bound(successes: int, total: int, z: float = 1.96) -> float:
    """Wilson score interval lower bound for binary engagement rate (comments / notifications)."""
    if total <= 0:
        return 0.0
    p = max(0.0, min(1.0, successes / total))
    z2 = z * z
    denom = 1.0 + z2 / total
    center = p + z2 / (2.0 * total)
    margin = z * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total)
    return max(0.0, min(1.0, (center - margin) / denom))


def ema_engagement(outcomes: Sequence[bool], *, alpha: float = 0.3, prior: float = 0.5) -> float:
    """Exponential moving average over chronological engagement outcomes (True=commented)."""
    if not outcomes:
        return prior
    ema = prior
    for engaged in outcomes:
        obs = 1.0 if engaged else 0.0
        ema = alpha * obs + (1.0 - alpha) * ema
    return max(0.0, min(1.0, ema))


def compute_pair_engagement_rate(
    chronological_outcomes: Sequence[bool],
    *,
    neutral_prior: float = 0.5,
    ema_alpha: float = 0.3,
    wilson_z: float = 1.96,
) -> float:
    """Blend Wilson lower bound (confidence-adjusted rate) with EMA (recency).

    With no history, returns neutral_prior so cold-start pairs are neither penalized nor boosted.
    """
    n = len(chronological_outcomes)
    if n == 0:
        return float(neutral_prior)

    successes = sum(1 for x in chronological_outcomes if x)
    wilson = wilson_lower_bound(successes, n, z=wilson_z)
    ema = ema_engagement(chronological_outcomes, alpha=ema_alpha, prior=neutral_prior)
    # Weight Wilson higher as sample size grows; keep EMA responsive to recent engagement shifts
    confidence_weight = min(0.7, n / (n + 5.0))
    blended = confidence_weight * wilson + (1.0 - confidence_weight) * ema
    return round(max(0.0, min(1.0, blended)), 4)
