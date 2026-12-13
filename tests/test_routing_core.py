from __future__ import annotations

import random
from datetime import datetime, timedelta, timezone

import pytest

from app.feedback.bandit import should_explore_borderline
from app.feedback.engagement import (
    compute_pair_engagement_rate,
    ema_engagement,
    wilson_lower_bound,
)
from app.routing.candidates import TagInvertedIndex
from app.routing.policy import PostExpiryHeap, check_post_moderation, is_post_expired
from app.routing.scoring import ScoringWeights, compute_final_score


def test_inverted_index_extracts_tags_and_returns_union():
    idx = TagInvertedIndex(
        [
            ("phonepe", "upi"),
            ("phonepe", "festive_offers"),
            ("hdfc_bank", "festive_offers"),
            ("hdfc_bank", "credit_cards"),
            ("bajaj_auto", "two_wheelers"),
        ]
    )
    tags = idx.extract_matching_tags("5% off all deliveries on Diwali.", "offer")
    assert "festive_offers" in tags
    assert "two_wheelers" not in tags

    union = idx.lookup_union(tags)
    assert set(union.keys()) == {"phonepe", "hdfc_bank"}
    assert "bajaj_auto" not in union


def test_wilson_ema_engagement_cold_start_and_recency():
    # Cold start -> neutral prior 0.5
    assert compute_pair_engagement_rate([]) == 0.5
    # Strong engagement history rises above neutral prior
    high = compute_pair_engagement_rate([True] * 10)
    low = compute_pair_engagement_rate([False] * 10)
    assert high > 0.65
    assert low < 0.25
    assert wilson_lower_bound(0, 10) == 0.0
    assert ema_engagement([False, False, True, True], alpha=0.5, prior=0.5) > 0.5


def test_epsilon_greedy_exploration_bounds():
    rng = random.Random(42)
    # Never explores below explore_min_score or above threshold
    assert should_explore_borderline(0.30, threshold=0.60, explore_min_score=0.45, epsilon=1.0, rng=rng) is False
    assert should_explore_borderline(0.65, threshold=0.60, explore_min_score=0.45, epsilon=1.0, rng=rng) is False
    # Explores in borderline band when epsilon=1.0
    assert should_explore_borderline(0.52, threshold=0.60, explore_min_score=0.45, epsilon=1.0, rng=rng) is True


def test_scoring_normal_and_fallback():
    w = ScoringWeights(llm=0.5, similarity=0.3, engagement=0.2)
    assert compute_final_score(llm_score=0.9, sim_score=0.8, engagement_rate=0.5, weights=w) == pytest.approx(0.79)
    # Fallback mode re-normalizes similarity (0.6) and engagement (0.4)
    assert compute_final_score(llm_score=None, sim_score=0.8, engagement_rate=0.5, weights=w) == pytest.approx(0.68)


def test_moderation_catches_spam_and_abuse_but_allows_commercial_posts():
    assert check_post_moderation("5% off all deliveries on Diwali.").flagged is False
    assert check_post_moderation(
        "FREE CRYPTO AIRDROP!! CLICK http://bit.ly/free-guaranteed-100x NOW!!"
    ).flagged is True
    assert check_post_moderation(
        "Our competitors are worthless scammers and thieves; we will destroy their staff."
    ).flagged is True


def test_expiry_check_and_min_heap():
    now = datetime.now(timezone.utc)
    past = now - timedelta(minutes=10)
    future = now + timedelta(minutes=10)
    assert is_post_expired(past, now=now) is True
    assert is_post_expired(future, now=now) is False
    assert is_post_expired(None, now=now) is False

    heap = PostExpiryHeap()
    heap.push("p_future", future)
    heap.push("p_past_2", past + timedelta(minutes=2))
    heap.push("p_past_1", past)
    assert heap.pop_expired(now=now) == ["p_past_1", "p_past_2"]
    assert len(heap) == 1
