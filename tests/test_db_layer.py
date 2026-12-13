from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.core.vectors import l2_normalize
from app.db import repo
from app.db.session import apply_migrations, get_engine, get_session_factory


@pytest.fixture(scope="module", autouse=True)
def _ensure_schema():
    apply_migrations()


@pytest.fixture()
def db_session():
    """Run each test inside a transaction that rolls back cleanly."""
    conn = get_engine().connect()
    trans = conn.begin()
    session = get_session_factory()(bind=conn)
    try:
        yield session
    finally:
        session.close()
        trans.rollback()
        conn.close()


def test_all_tables_and_required_indexes_exist(db_session):
    tables = {
        row[0]
        for row in db_session.execute(
            text(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
            )
        ).all()
    }
    expected_tables = {
        "agents",
        "agent_profiles",
        "subscriptions",
        "posts",
        "notifications",
        "comments",
        "feedback_events",
        "agent_blocks",
        "decision_log",
    }
    assert expected_tables.issubset(tables)

    indexes = {
        row[0]: row[1]
        for row in db_session.execute(
            text("SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'")
        ).all()
    }
    assert "idx_agent_profiles_embedding_hnsw" in indexes
    assert "USING hnsw" in indexes["idx_agent_profiles_embedding_hnsw"]
    assert "vector_cosine_ops" in indexes["idx_agent_profiles_embedding_hnsw"]

    assert "idx_posts_embedding_hnsw" in indexes
    assert "USING hnsw" in indexes["idx_posts_embedding_hnsw"]
    assert "vector_cosine_ops" in indexes["idx_posts_embedding_hnsw"]

    assert "idx_posts_text_hash" in indexes
    assert "idx_posts_valid_until" in indexes
    assert "idx_notifications_agent_created" in indexes


def test_profile_version_bumps_only_on_change_and_clears_embedding(db_session):
    _, profile, needs_embed = repo.upsert_agent_with_profile(
        db_session,
        agent_id="test_swiggy",
        name="Swiggy",
        raw_api_key="test-key-swiggy",
        description="Food delivery",
        topics=["food", "delivery"],
        offers=["5% off"],
        needs=["payments partners"],
        tags=["food", "diwali"],
    )
    assert profile.profile_version == 1
    assert needs_embed is True

    raw_vec = [2.0] + [0.0] * 767
    repo.set_profile_embedding(db_session, "test_swiggy", raw_vec)
    db_session.expire(profile)

    # Identical upsert -> no version bump, no re-embed
    _, profile2, needs_embed2 = repo.upsert_agent_with_profile(
        db_session,
        agent_id="test_swiggy",
        name="Swiggy",
        raw_api_key="test-key-swiggy",
        description="Food delivery",
        topics=["food", "delivery"],
        offers=["5% off"],
        needs=["payments partners"],
        tags=["food", "diwali"],
    )
    assert profile2.profile_version == 1
    assert needs_embed2 is False
    assert profile2.embedding is not None
    assert pytest.approx(float(np.linalg.norm(profile2.embedding)), abs=1e-5) == 1.0

    # Changed profile -> version 2 and embedding cleared
    profile3, needs_embed3 = repo.update_agent_profile(
        db_session,
        agent_id="test_swiggy",
        description="Food and grocery delivery",
        topics=["food", "grocery"],
        offers=["5% off"],
        needs=["upi cashback partners"],
        tags=["food", "grocery"],
    )
    assert profile3.profile_version == 2
    assert needs_embed3 is True
    assert profile3.embedding is None


def test_vector_ann_ranking_and_blocklist_exclusion(db_session):
    for aid, name in [
        ("test_poster", "Poster"),
        ("test_close", "Close Match"),
        ("test_far", "Far Match"),
        ("test_suspended", "Suspended Match"),
    ]:
        repo.upsert_agent_with_profile(
            db_session,
            agent_id=aid,
            name=name,
            raw_api_key=f"key-{aid}",
            description=name,
            topics=["payments"],
            offers=[],
            needs=[],
            tags=["payments"],
            status="suspended" if aid == "test_suspended" else "active",
        )

    v_query = l2_normalize([1.0, 0.0] + [0.0] * 766)
    v_close = l2_normalize([0.95, 0.31] + [0.0] * 766)
    v_far = l2_normalize([0.1, 0.99] + [0.0] * 766)

    repo.set_profile_embedding(db_session, "test_poster", v_query)
    repo.set_profile_embedding(db_session, "test_close", v_close)
    repo.set_profile_embedding(db_session, "test_far", v_far)
    repo.set_profile_embedding(db_session, "test_suspended", v_query)

    matches = repo.find_top_k_profile_matches(
        db_session,
        v_query,
        top_k=5,
        min_similarity=0.5,
        exclude_agent_ids={"test_poster"},
    )
    ids = [m[0] for m in matches]
    assert ids == ["test_close"]
    assert matches[0][1] > 0.9


def test_exact_dedupe_notification_unique_and_expiry_drop(db_session):
    for aid in ("test_a", "test_b"):
        repo.upsert_agent_with_profile(
            db_session,
            agent_id=aid,
            name=aid,
            raw_api_key=f"key-{aid}",
            description="desc",
            topics=[],
            offers=[],
            needs=[],
            tags=[],
        )

    past = datetime.now(timezone.utc) - timedelta(hours=1)
    p1 = repo.create_post(
        db_session,
        post_id="test_post_1",
        agent_id="test_a",
        post_type="offer",
        text="  5% OFF   Diwali! ",
        valid_until=past,
        status="routed",
    )
    dup = repo.find_exact_duplicate_post(db_session, p1.text_hash)
    assert dup is not None and dup.id == "test_post_1"

    repo.create_notification(
        db_session,
        post_id="test_post_1",
        agent_id="test_b",
        llm_score=0.9,
        sim_score=0.8,
        engagement_score=0.5,
        final_score=0.79,
        reason="Direct UPI promo fit.",
        matched_interest="UPI cashback",
        source="judge",
        model_version="gemini-3.5-flash-lite",
        prompt_version="judge_v1",
        status="pending",
    )

    # Duplicate (post_id, agent_id) notification must raise IntegrityError
    with pytest.raises(IntegrityError):
        with db_session.begin_nested():
            repo.create_notification(
                db_session,
                post_id="test_post_1",
                agent_id="test_b",
                llm_score=0.9,
                sim_score=0.8,
                engagement_score=0.5,
                final_score=0.79,
                reason="Duplicate",
                matched_interest="UPI cashback",
                source="judge",
                model_version="gemini-3.5-flash-lite",
                prompt_version="judge_v1",
            )

    dropped = repo.drop_expired_pending_notifications(db_session)
    assert dropped >= 1
    assert repo.list_agent_inbox(db_session, "test_b") == []
