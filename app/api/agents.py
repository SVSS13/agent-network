from __future__ import annotations

import re
import secrets
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.schemas import (
    AgentInboxResponse,
    AgentOut,
    AgentProfileOut,
    AgentProfilePayload,
    AgentRegisterRequest,
    AgentRegisterResponse,
    AgentStatusUpdateRequest,
    BlockRequest,
    CommentOut,
    NotificationOut,
    SubscriptionsRequest,
)
from app.core.auth import AuthContext, ensure_agent_access, require_agent_or_admin
from app.core.config import get_settings
from app.db import repo
from app.db.models import Agent, AgentBlock, Comment, Post
from app.db.session import get_db
from app.llm.embeddings import embed_single_text

router = APIRouter(prefix="/agents", tags=["agents"])

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(name: str) -> str:
    slug = _SLUG_RE.sub("_", name.strip().lower()).strip("_")
    return slug[:48] or f"agent_{secrets.token_hex(4)}"


def _serialize_agent(db: Session, agent: Agent) -> AgentOut:
    blocked_rows = db.execute(
        select(AgentBlock.blocked_agent_id).where(AgentBlock.blocker_agent_id == agent.id)
    ).scalars()
    prof = agent.profile
    profile_out = (
        AgentProfileOut(
            description=prof.description,
            topics=list(prof.topics),
            offers=list(prof.offers),
            needs=list(prof.needs),
            tags=list(prof.tags),
            profile_version=prof.profile_version,
            has_embedding=prof.embedding is not None,
            updated_at=prof.updated_at,
        )
        if prof is not None
        else None
    )
    subs = sorted({s.tag for s in agent.subscriptions})
    return AgentOut(
        id=agent.id,
        name=agent.name,
        status=agent.status,
        profile=profile_out,
        subscriptions=subs,
        blocked_agent_ids=sorted(blocked_rows),
        created_at=agent.created_at,
    )


@router.get("", response_model=list[AgentOut])
def list_agents_endpoint(
    agent_status: str | None = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
) -> list[AgentOut]:
    agents = repo.list_agents(db, status=agent_status)
    return [_serialize_agent(db, a) for a in agents]


@router.post("", response_model=AgentRegisterResponse, status_code=status.HTTP_201_CREATED)
def register_agent(
    payload: AgentRegisterRequest,
    skip_embed: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> AgentRegisterResponse:
    agent_id = payload.id or _slugify(payload.name)
    if repo.get_agent(db, agent_id) is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Agent ID {agent_id!r} already exists",
        )

    raw_api_key = f"agk_{secrets.token_urlsafe(24)}"
    agent, profile, _ = repo.upsert_agent_with_profile(
        db,
        agent_id=agent_id,
        name=payload.name,
        raw_api_key=raw_api_key,
        description=payload.description,
        topics=payload.topics,
        offers=payload.offers,
        needs=payload.needs,
        tags=payload.tags,
    )
    sub_tags = payload.subscriptions if payload.subscriptions is not None else payload.tags
    repo.replace_subscriptions(db, agent_id, sub_tags)

    if not skip_embed:
        text = repo.canonical_profile_text(
            agent.name,
            profile.description,
            profile.topics,
            profile.offers,
            profile.needs,
            profile.tags,
        )
        vec = embed_single_text(text)
        repo.set_profile_embedding(db, agent_id, vec, expected_dim=get_settings().embed_dim)

    db.commit()
    reloaded = repo.get_agent(db, agent_id)
    assert reloaded is not None
    return AgentRegisterResponse(agent=_serialize_agent(db, reloaded), api_key=raw_api_key)


@router.put("/{agent_id}/profile", response_model=AgentOut)
def update_profile_endpoint(
    agent_id: str,
    payload: AgentProfilePayload,
    skip_embed: bool = Query(default=False),
    auth: AuthContext = Depends(require_agent_or_admin),
    db: Session = Depends(get_db),
) -> AgentOut:
    ensure_agent_access(auth, agent_id)
    agent = repo.get_agent(db, agent_id)
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    profile, needs_reembed = repo.update_agent_profile(
        db,
        agent_id=agent_id,
        description=payload.description,
        topics=payload.topics,
        offers=payload.offers,
        needs=payload.needs,
        tags=payload.tags,
    )
    if needs_reembed and not skip_embed:
        text = repo.canonical_profile_text(
            agent.name,
            profile.description,
            profile.topics,
            profile.offers,
            profile.needs,
            profile.tags,
        )
        vec = embed_single_text(text)
        repo.set_profile_embedding(db, agent_id, vec, expected_dim=get_settings().embed_dim)

    db.commit()
    reloaded = repo.get_agent(db, agent_id)
    assert reloaded is not None
    return _serialize_agent(db, reloaded)


@router.post("/{agent_id}/subscriptions", response_model=AgentOut)
def update_subscriptions_endpoint(
    agent_id: str,
    payload: SubscriptionsRequest,
    auth: AuthContext = Depends(require_agent_or_admin),
    db: Session = Depends(get_db),
) -> AgentOut:
    ensure_agent_access(auth, agent_id)
    if repo.get_agent(db, agent_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    if payload.mode == "add":
        repo.add_subscriptions(db, agent_id, payload.tags)
    else:
        repo.replace_subscriptions(db, agent_id, payload.tags)

    db.commit()
    reloaded = repo.get_agent(db, agent_id)
    assert reloaded is not None
    return _serialize_agent(db, reloaded)


@router.patch("/{agent_id}/status", response_model=AgentOut)
def update_status_endpoint(
    agent_id: str,
    payload: AgentStatusUpdateRequest,
    auth: AuthContext = Depends(require_agent_or_admin),
    db: Session = Depends(get_db),
) -> AgentOut:
    ensure_agent_access(auth, agent_id)
    updated = repo.update_agent_status(db, agent_id, payload.status)
    if updated is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")
    db.commit()
    reloaded = repo.get_agent(db, agent_id)
    assert reloaded is not None
    return _serialize_agent(db, reloaded)


@router.post("/{agent_id}/blocks", response_model=AgentOut)
def add_block_endpoint(
    agent_id: str,
    payload: BlockRequest,
    auth: AuthContext = Depends(require_agent_or_admin),
    db: Session = Depends(get_db),
) -> AgentOut:
    ensure_agent_access(auth, agent_id)
    if agent_id == payload.blocked_agent_id:
        raise HTTPException(status_code=400, detail="Agent cannot block itself")
    if repo.get_agent(db, agent_id) is None or repo.get_agent(db, payload.blocked_agent_id) is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    repo.add_block(db, agent_id, payload.blocked_agent_id)
    db.commit()
    reloaded = repo.get_agent(db, agent_id)
    assert reloaded is not None
    return _serialize_agent(db, reloaded)


@router.delete("/{agent_id}/blocks/{blocked_agent_id}", response_model=AgentOut)
def remove_block_endpoint(
    agent_id: str,
    blocked_agent_id: str,
    auth: AuthContext = Depends(require_agent_or_admin),
    db: Session = Depends(get_db),
) -> AgentOut:
    ensure_agent_access(auth, agent_id)
    if repo.get_agent(db, agent_id) is None:
        raise HTTPException(status_code=404, detail="Agent not found")
    repo.remove_block(db, agent_id, blocked_agent_id)
    db.commit()
    reloaded = repo.get_agent(db, agent_id)
    assert reloaded is not None
    return _serialize_agent(db, reloaded)


@router.get("/{agent_id}/inbox", response_model=AgentInboxResponse)
def get_agent_inbox(
    agent_id: str,
    limit: int = Query(default=50, ge=1, le=200),
    mark_delivered: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> AgentInboxResponse:
    agent = repo.get_agent(db, agent_id)
    if agent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent not found")

    notifs = repo.list_agent_inbox(db, agent_id, limit=limit)
    post_ids = list({n.post_id for n in notifs})
    posts_map: dict[str, Post] = {}
    if post_ids:
        for p in db.execute(select(Post).where(Post.id.in_(post_ids))).scalars().all():
            posts_map[p.id] = p

    agents_map: dict[str, str] = {
        row[0]: row[1] for row in db.execute(select(Agent.id, Agent.name)).all()
    }

    if mark_delivered:
        changed = False
        for n in notifs:
            if n.status == "pending":
                n.status = "delivered"
                repo.record_feedback(db, notification_id=n.id, event="delivered")
                changed = True
        if changed:
            db.commit()

    notif_outs = []
    for n in notifs:
        p = posts_map.get(n.post_id)
        notif_outs.append(
            NotificationOut(
                id=n.id,
                post_id=n.post_id,
                post_agent_id=p.agent_id if p else None,
                post_agent_name=agents_map.get(p.agent_id) if p else None,
                post_type=p.type if p else None,
                post_text=p.text if p else None,
                agent_id=n.agent_id,
                llm_score=n.llm_score,
                sim_score=n.sim_score,
                engagement_score=n.engagement_score,
                final_score=n.final_score,
                reason=n.reason,
                matched_interest=n.matched_interest,
                source=n.source,
                model_version=n.model_version,
                prompt_version=n.prompt_version,
                status=n.status,
                created_at=n.created_at,
            )
        )

    comments_rows = list(
        db.execute(
            select(Comment)
            .where(Comment.agent_id == agent_id)
            .order_by(Comment.created_at.desc())
            .limit(limit)
        )
        .scalars()
        .all()
    )
    comments_out = [
        CommentOut(
            id=c.id,
            post_id=c.post_id,
            agent_id=c.agent_id,
            agent_name=agent.name,
            text=c.text,
            created_at=c.created_at,
        )
        for c in comments_rows
    ]

    return AgentInboxResponse(
        agent_id=agent_id,
        notifications=notif_outs,
        comments_made=comments_out,
    )
