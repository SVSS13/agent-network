from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Sequence

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, joinedload

from app.core.vectors import hash_api_key, hash_normalized_text, l2_normalize
from app.db.models import (
    Agent,
    AgentBlock,
    AgentProfile,
    Comment,
    DecisionLog,
    FeedbackEvent,
    Notification,
    Post,
    Subscription,
)


def canonical_profile_text(
    name: str,
    description: str,
    topics: Sequence[str],
    offers: Sequence[str],
    needs: Sequence[str],
    tags: Sequence[str],
) -> str:
    """Deterministic profile text representation used for embedding and change detection."""
    parts = [
        f"Agent: {name.strip()}",
        f"Description: {description.strip()}",
        f"Topics: {', '.join(t.strip() for t in topics if t.strip())}",
        f"Offers: {', '.join(o.strip() for o in offers if o.strip())}",
        f"Needs: {', '.join(n.strip() for n in needs if n.strip())}",
        f"Tags: {', '.join(g.strip().lower() for g in tags if g.strip())}",
    ]
    return "\n".join(parts)


def _clean_tags(tags: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in tags:
        tag = raw.strip().lower()
        if tag and tag not in seen:
            seen.add(tag)
            cleaned.append(tag)
    return cleaned


def upsert_agent_with_profile(
    db: Session,
    *,
    agent_id: str,
    name: str,
    raw_api_key: str,
    description: str,
    topics: Sequence[str],
    offers: Sequence[str],
    needs: Sequence[str],
    tags: Sequence[str],
    status: str = "active",
) -> tuple[Agent, AgentProfile, bool]:
    """Create or update an agent and its declared profile.

    Returns (agent, profile, needs_reembed).
    Bumps profile_version and clears embedding ONLY when declared profile text changes.
    """
    now = datetime.now(timezone.utc)
    cleaned_tags = _clean_tags(tags)
    profile_text = canonical_profile_text(name, description, topics, offers, needs, cleaned_tags)
    profile_hash = hash_normalized_text(profile_text)

    agent = db.get(Agent, agent_id)
    if agent is None:
        agent = Agent(
            id=agent_id,
            name=name.strip(),
            api_key_hash=hash_api_key(raw_api_key),
            status=status,
            created_at=now,
            updated_at=now,
        )
        db.add(agent)
        db.flush()
    else:
        agent.name = name.strip()
        agent.status = status
        agent.updated_at = now

    profile = db.get(AgentProfile, agent_id)
    needs_reembed = False
    if profile is None:
        profile = AgentProfile(
            agent_id=agent_id,
            description=description.strip(),
            topics=[t.strip() for t in topics if t.strip()],
            offers=[o.strip() for o in offers if o.strip()],
            needs=[n.strip() for n in needs if n.strip()],
            tags=cleaned_tags,
            profile_text_hash=profile_hash,
            embedding=None,
            profile_version=1,
            updated_at=now,
        )
        db.add(profile)
        needs_reembed = True
    else:
        changed = profile.profile_text_hash != profile_hash
        profile.description = description.strip()
        profile.topics = [t.strip() for t in topics if t.strip()]
        profile.offers = [o.strip() for o in offers if o.strip()]
        profile.needs = [n.strip() for n in needs if n.strip()]
        profile.tags = cleaned_tags
        if changed:
            profile.profile_text_hash = profile_hash
            profile.profile_version += 1
            profile.embedding = None
            profile.updated_at = now
            needs_reembed = True
        elif profile.embedding is None:
            needs_reembed = True

    db.flush()
    return agent, profile, needs_reembed


def update_agent_profile(
    db: Session,
    *,
    agent_id: str,
    description: str,
    topics: Sequence[str],
    offers: Sequence[str],
    needs: Sequence[str],
    tags: Sequence[str],
) -> tuple[AgentProfile, bool]:
    """Update an existing agent's declared profile, bumping profile_version if changed."""
    agent = db.get(Agent, agent_id)
    if agent is None:
        raise ValueError(f"Agent not found: {agent_id}")
    _, profile, needs_reembed = upsert_agent_with_profile(
        db,
        agent_id=agent_id,
        name=agent.name,
        raw_api_key="unused-on-update",
        description=description,
        topics=topics,
        offers=offers,
        needs=needs,
        tags=tags,
        status=agent.status,
    )
    return profile, needs_reembed


def set_profile_embedding(
    db: Session, agent_id: str, embedding: Sequence[float], expected_dim: int = 768
) -> None:
    """L2-normalize and store a profile embedding."""
    normed = l2_normalize(embedding, expected_dim=expected_dim)
    db.execute(
        update(AgentProfile)
        .where(AgentProfile.agent_id == agent_id)
        .values(embedding=normed, updated_at=datetime.now(timezone.utc))
    )


def get_agent_by_api_key(db: Session, raw_api_key: str) -> Agent | None:
    stmt = (
        select(Agent)
        .options(joinedload(Agent.profile), joinedload(Agent.subscriptions))
        .where(Agent.api_key_hash == hash_api_key(raw_api_key))
    )
    return db.execute(stmt).unique().scalar_one_or_none()


def get_agent(db: Session, agent_id: str) -> Agent | None:
    stmt = (
        select(Agent)
        .options(joinedload(Agent.profile), joinedload(Agent.subscriptions))
        .where(Agent.id == agent_id)
    )
    return db.execute(stmt).unique().scalar_one_or_none()


def list_agents(db: Session, status: str | None = None) -> list[Agent]:
    stmt = select(Agent).options(joinedload(Agent.profile), joinedload(Agent.subscriptions))
    if status:
        stmt = stmt.where(Agent.status == status)
    stmt = stmt.order_by(Agent.id.asc())
    return list(db.execute(stmt).unique().scalars().all())


def update_agent_status(db: Session, agent_id: str, status: str) -> Agent | None:
    agent = db.get(Agent, agent_id)
    if agent is None:
        return None
    agent.status = status
    agent.updated_at = datetime.now(timezone.utc)
    db.flush()
    return agent


def replace_subscriptions(db: Session, agent_id: str, tags: Sequence[str]) -> list[str]:
    cleaned = _clean_tags(tags)
    db.execute(delete(Subscription).where(Subscription.agent_id == agent_id))
    for tag in cleaned:
        db.add(Subscription(agent_id=agent_id, tag=tag))
    db.flush()
    return cleaned


def add_subscriptions(db: Session, agent_id: str, tags: Sequence[str]) -> list[str]:
    cleaned = _clean_tags(tags)
    if cleaned:
        stmt = pg_insert(Subscription).values(
            [{"agent_id": agent_id, "tag": tag} for tag in cleaned]
        )
        db.execute(stmt.on_conflict_do_nothing(index_elements=["agent_id", "tag"]))
    rows = db.execute(
        select(Subscription.tag).where(Subscription.agent_id == agent_id).order_by(Subscription.tag)
    ).scalars()
    return list(rows)


def get_all_subscriptions(db: Session) -> list[tuple[str, str]]:
    """Return (agent_id, tag) pairs for building the inverted index."""
    rows = db.execute(select(Subscription.agent_id, Subscription.tag)).all()
    return [(r[0], r[1]) for r in rows]


def add_block(db: Session, blocker_agent_id: str, blocked_agent_id: str) -> None:
    stmt = (
        pg_insert(AgentBlock)
        .values(blocker_agent_id=blocker_agent_id, blocked_agent_id=blocked_agent_id)
        .on_conflict_do_nothing(index_elements=["blocker_agent_id", "blocked_agent_id"])
    )
    db.execute(stmt)


def remove_block(db: Session, blocker_agent_id: str, blocked_agent_id: str) -> None:
    db.execute(
        delete(AgentBlock).where(
            and_(
                AgentBlock.blocker_agent_id == blocker_agent_id,
                AgentBlock.blocked_agent_id == blocked_agent_id,
            )
        )
    )


def get_blocked_agent_ids_for_sender(db: Session, sender_agent_id: str) -> set[str]:
    """Agents that blocked sender OR were blocked by sender."""
    rows = db.execute(
        select(AgentBlock.blocker_agent_id, AgentBlock.blocked_agent_id).where(
            or_(
                AgentBlock.blocker_agent_id == sender_agent_id,
                AgentBlock.blocked_agent_id == sender_agent_id,
            )
        )
    ).all()
    blocked: set[str] = set()
    for blocker, target in rows:
        blocked.add(target if blocker == sender_agent_id else blocker)
    return blocked


def create_post(
    db: Session,
    *,
    post_id: str,
    agent_id: str,
    post_type: str,
    text: str,
    valid_until: datetime | None = None,
    idempotency_key: str | None = None,
    status: str = "pending",
) -> Post:
    """Insert an immutable post row with normalized text_hash."""
    post = Post(
        id=post_id,
        agent_id=agent_id,
        type=post_type,
        text=text,
        valid_until=valid_until,
        text_hash=hash_normalized_text(text),
        idempotency_key=idempotency_key,
        status=status,
        routing_meta={},
    )
    db.add(post)
    db.flush()
    return post


def get_post(db: Session, post_id: str) -> Post | None:
    return db.get(Post, post_id)


def get_post_by_idempotency_key(db: Session, idempotency_key: str) -> Post | None:
    return db.execute(
        select(Post).where(Post.idempotency_key == idempotency_key)
    ).scalar_one_or_none()


def list_posts(db: Session, limit: int = 100, offset: int = 0) -> list[Post]:
    stmt = select(Post).order_by(Post.created_at.desc()).limit(limit).offset(offset)
    return list(db.execute(stmt).scalars().all())


def update_post_embedding_and_status(
    db: Session,
    post_id: str,
    *,
    status: str | None = None,
    embedding: Sequence[float] | None = None,
    routing_meta: dict[str, Any] | None = None,
    expected_dim: int = 768,
) -> None:
    values: dict[str, Any] = {}
    if status is not None:
        values["status"] = status
    if embedding is not None:
        values["embedding"] = l2_normalize(embedding, expected_dim=expected_dim)
    if routing_meta is not None:
        values["routing_meta"] = routing_meta
    if values:
        db.execute(update(Post).where(Post.id == post_id).values(**values))


def find_exact_duplicate_post(
    db: Session, text_hash: str, *, exclude_post_id: str | None = None
) -> Post | None:
    """Find an earlier already-routed post with the same normalized text_hash."""
    stmt = select(Post).where(Post.text_hash == text_hash, Post.status == "routed")
    if exclude_post_id:
        stmt = stmt.where(Post.id != exclude_post_id)
    stmt = stmt.order_by(Post.created_at.asc(), Post.id.asc()).limit(1)
    return db.execute(stmt).scalar_one_or_none()


def find_near_duplicate_posts(
    db: Session,
    embedding: Sequence[float],
    *,
    min_similarity: float,
    exclude_post_id: str | None = None,
    limit: int = 5,
    expected_dim: int = 768,
) -> list[tuple[Post, float]]:
    """Return prior posts whose cosine similarity >= min_similarity."""
    normed = l2_normalize(embedding, expected_dim=expected_dim)
    dist_expr = Post.embedding.cosine_distance(normed)
    sim_expr = (1.0 - dist_expr).label("similarity")
    stmt = select(Post, sim_expr).where(Post.embedding.is_not(None))
    if exclude_post_id:
        stmt = stmt.where(Post.id != exclude_post_id)
    stmt = stmt.where((1.0 - dist_expr) >= min_similarity).order_by(dist_expr.asc()).limit(limit)
    rows = db.execute(stmt).all()
    return [(row[0], float(row[1])) for row in rows]


def find_top_k_profile_matches(
    db: Session,
    post_embedding: Sequence[float],
    *,
    top_k: int = 20,
    min_similarity: float = 0.0,
    exclude_agent_ids: set[str] | None = None,
    expected_dim: int = 768,
) -> list[tuple[str, float]]:
    """ANN top-K cosine similarity search over active agent profiles via HNSW."""
    normed = l2_normalize(post_embedding, expected_dim=expected_dim)
    dist_expr = AgentProfile.embedding.cosine_distance(normed)
    sim_expr = (1.0 - dist_expr).label("similarity")
    stmt = (
        select(AgentProfile.agent_id, sim_expr)
        .join(Agent, Agent.id == AgentProfile.agent_id)
        .where(Agent.status == "active", AgentProfile.embedding.is_not(None))
    )
    if exclude_agent_ids:
        stmt = stmt.where(AgentProfile.agent_id.not_in(exclude_agent_ids))
    if min_similarity > 0.0:
        stmt = stmt.where((1.0 - dist_expr) >= min_similarity)
    stmt = stmt.order_by(dist_expr.asc()).limit(top_k)
    rows = db.execute(stmt).all()
    return [(str(row[0]), float(row[1])) for row in rows]


def create_notification(
    db: Session,
    *,
    post_id: str,
    agent_id: str,
    llm_score: float | None,
    sim_score: float | None,
    engagement_score: float | None,
    final_score: float,
    reason: str | None,
    matched_interest: str | None,
    source: str,
    model_version: str,
    prompt_version: str,
    status: str = "pending",
) -> Notification:
    notif = Notification(
        post_id=post_id,
        agent_id=agent_id,
        llm_score=llm_score,
        sim_score=sim_score,
        engagement_score=engagement_score,
        final_score=final_score,
        reason=reason,
        matched_interest=matched_interest,
        source=source,
        model_version=model_version,
        prompt_version=prompt_version,
        status=status,
    )
    db.add(notif)
    db.flush()
    return notif


def list_agent_inbox(db: Session, agent_id: str, limit: int = 50) -> list[Notification]:
    stmt = (
        select(Notification)
        .where(Notification.agent_id == agent_id, Notification.status != "dropped_expired")
        .order_by(Notification.created_at.desc())
        .limit(limit)
    )
    return list(db.execute(stmt).scalars().all())


def list_post_notifications(db: Session, post_id: str) -> list[Notification]:
    stmt = (
        select(Notification)
        .where(Notification.post_id == post_id)
        .order_by(Notification.final_score.desc())
    )
    return list(db.execute(stmt).scalars().all())


def count_agent_notifications_since(db: Session, agent_id: str, since: datetime) -> int:
    stmt = select(func.count(Notification.id)).where(
        Notification.agent_id == agent_id,
        Notification.created_at >= since,
        Notification.status != "dropped_expired",
    )
    return int(db.execute(stmt).scalar_one())


def has_recent_pair_notification(
    db: Session, sender_agent_id: str, recipient_agent_id: str, cooldown_minutes: int
) -> bool:
    if cooldown_minutes <= 0:
        return False
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=cooldown_minutes)
    stmt = (
        select(Notification.id)
        .join(Post, Post.id == Notification.post_id)
        .where(
            Post.agent_id == sender_agent_id,
            Notification.agent_id == recipient_agent_id,
            Notification.created_at >= cutoff,
            Notification.status != "dropped_expired",
        )
        .limit(1)
    )
    return db.execute(stmt).scalar_one_or_none() is not None


def get_notified_agents_for_posts(db: Session, post_ids: Sequence[str]) -> set[str]:
    if not post_ids:
        return set()
    rows = db.execute(
        select(Notification.agent_id).where(Notification.post_id.in_(post_ids))
    ).scalars()
    return set(rows)


def drop_expired_pending_notifications(db: Session, now: datetime | None = None) -> int:
    """Drop pending notifications whose post has expired (policy rule)."""
    ts = now or datetime.now(timezone.utc)
    expired_post_ids = select(Post.id).where(Post.valid_until.is_not(None), Post.valid_until < ts)
    result = db.execute(
        update(Notification)
        .where(Notification.status == "pending", Notification.post_id.in_(expired_post_ids))
        .values(status="dropped_expired")
    )
    return int(result.rowcount or 0)


def create_comment(db: Session, *, post_id: str, agent_id: str, text: str) -> Comment:
    comment = Comment(post_id=post_id, agent_id=agent_id, text=text)
    db.add(comment)
    db.flush()
    return comment


def list_post_comments(db: Session, post_id: str) -> list[Comment]:
    stmt = select(Comment).where(Comment.post_id == post_id).order_by(Comment.created_at.asc())
    return list(db.execute(stmt).scalars().all())


def record_feedback(db: Session, *, notification_id: int, event: str) -> FeedbackEvent:
    fb = FeedbackEvent(notification_id=notification_id, event=event)
    db.add(fb)
    db.flush()
    return fb


def log_decision(
    db: Session,
    *,
    post_id: str,
    agent_id: str | None,
    stage: str,
    decision: str,
    rule: str,
    details: dict[str, Any] | None = None,
) -> DecisionLog:
    entry = DecisionLog(
        post_id=post_id,
        agent_id=agent_id,
        stage=stage,
        decision=decision,
        rule=rule,
        details=details or {},
    )
    db.add(entry)
    db.flush()
    return entry


def list_post_decisions(db: Session, post_id: str) -> list[DecisionLog]:
    stmt = (
        select(DecisionLog)
        .where(DecisionLog.post_id == post_id)
        .order_by(DecisionLog.created_at.asc(), DecisionLog.id.asc())
    )
    return list(db.execute(stmt).scalars().all())


def get_pair_engagement_history(
    db: Session, sender_agent_id: str, recipient_agent_id: str
) -> list[tuple[datetime, bool]]:
    """Return chronological (created_at, was_commented) tuples for Wilson + EMA engagement."""
    commented_subq = (
        select(FeedbackEvent.notification_id)
        .where(FeedbackEvent.event == "commented")
        .distinct()
        .subquery()
    )
    stmt = (
        select(Notification.created_at, commented_subq.c.notification_id.is_not(None))
        .join(Post, Post.id == Notification.post_id)
        .outerjoin(commented_subq, commented_subq.c.notification_id == Notification.id)
        .where(
            Post.agent_id == sender_agent_id,
            Notification.agent_id == recipient_agent_id,
            Notification.status != "dropped_expired",
        )
        .order_by(Notification.created_at.asc())
    )
    return [(row[0], bool(row[1])) for row in db.execute(stmt).all()]
