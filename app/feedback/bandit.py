from __future__ import annotations

import random


def should_explore_borderline(
    final_score: float,
    *,
    threshold: float,
    explore_min_score: float = 0.45,
    epsilon: float = 0.05,
    rng: random.Random | None = None,
) -> bool:
    """Epsilon-greedy exploration for borderline below-threshold candidates.

    Only considers candidates in [explore_min_score, threshold) so clearly irrelevant
    agents are never spammed.
    """
    if epsilon <= 0.0:
        return False
    if not (explore_min_score <= final_score < threshold):
        return False
    r = rng.random() if rng is not None else random.random()
    return r < epsilon
