from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ScoringWeights:
    llm: float = 0.5
    similarity: float = 0.3
    engagement: float = 0.2


def compute_final_score(
    *,
    llm_score: float | None,
    sim_score: float,
    engagement_rate: float,
    weights: ScoringWeights | None = None,
) -> float:
    """Compute blended relevance score in [0, 1].

    Normal mode: w1*llm_score + w2*sim_score + w3*engagement_rate.
    Fallback mode (llm_score is None): re-normalized blend of sim_score and engagement_rate.
    """
    w = weights or ScoringWeights()
    sim = max(0.0, min(1.0, float(sim_score)))
    eng = max(0.0, min(1.0, float(engagement_rate)))

    if llm_score is None:
        denom = w.similarity + w.engagement
        if denom <= 0:
            return round(sim, 4)
        score = (w.similarity / denom) * sim + (w.engagement / denom) * eng
        return round(max(0.0, min(1.0, score)), 4)

    llm = max(0.0, min(1.0, float(llm_score)))
    score = w.llm * llm + w.similarity * sim + w.engagement * eng
    return round(max(0.0, min(1.0, score)), 4)
