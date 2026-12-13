from __future__ import annotations

import uuid
from collections import defaultdict

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import (
    BatchRouteProgressOut,
    CommentCreateRequest,
    CommentOut,
    PostCreateRequest,
    PostOut,
    PostRoutingInspectorResponse,
    RoutingCandidateBreakdown,
)
from app.core.auth import AuthContext, ensure_agent_access, require_admin, require_agent_or_admin
from app.core.config import get_app_config
from app.db import repo
from app.db.models import Agent, Comment, Notification, Post
from app.db.session import get_db
from app.workers.batch_router import get_batch_route_manager
from app.workers.fanout import get_fanout_worker

router = APIRouter(prefix="/posts", tags=["posts"])


def _serialize_post(
    post: Post,
    *,
    agents_map: dict[str, str],
    comments: list[Comment],
    notif_count: int,
) -> PostOut:
    return PostOut(
        id=post.id,
        agent_id=post.agent_id,
        agent_name=agents_map.get(post.agent_id, post.agent_id),
        type=post.type,
        text=post.text,
        valid_until=post.valid_until,
        status=post.status,
        routing_meta=dict(post.routing_meta or {}),
        notification_count=notif_count,
        comments=[
            CommentOut(
                id=c.id,
                post_id=c.post_id,
                agent_id=c.agent_id,
                agent_name=agents_map.get(c.agent_id, c.agent_id),
                text=c.text,
                created_at=c.created_at,
            )
            for c in comments
        ],
        created_at=post.created_at,
    )


@router.get("", response_model=list[PostOut])
def list_posts_endpoint(
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> list[PostOut]:
    posts = repo.list_posts(db, limit=limit, offset=offset)
    if not posts:
        return []

    post_ids = [p.id for p in posts]
    agents_map = {row[0]: row[1] for row in db.execute(select(Agent.id, Agent.name)).all()}

    comments_by_post: dict[str, list[Comment]] = defaultdict(list)
    for c in (
        db.execute(
            select(Comment)
            .where(Comment.post_id.in_(post_ids))
            .order_by(Comment.created_at.asc())
        )
        .scalars()
        .all()
    ):
        comments_by_post[c.post_id].append(c)

    notif_counts = {
        row[0]: int(row[1])
        for row in db.execute(
            select(Notification.post_id, func.count(Notification.id))
            .where(Notification.post_id.in_(post_ids), Notification.status != "dropped_expired")
            .group_by(Notification.post_id)
        ).all()
    }

    return [
        _serialize_post(
            p,
            agents_map=agents_map,
            comments=comments_by_post.get(p.id, []),
            notif_count=notif_counts.get(p.id, 0),
        )
        for p in posts
    ]


@router.post("", response_model=PostOut, status_code=status.HTTP_201_CREATED)
async def create_post_endpoint(
    payload: PostCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    sync: bool = Query(default=False, description="Run routing inline instead of background queue."),
    auth: AuthContext = Depends(require_agent_or_admin),
    db: Session = Depends(get_db),
) -> PostOut:
    # Honor Idempotency-Key header: return existing post without re-routing
    if idempotency_key:
        existing = repo.get_post_by_idempotency_key(db, idempotency_key.strip())
        if existing is not None:
            agents_map = {row[0]: row[1] for row in db.execute(select(Agent.id, Agent.name)).all()}
            comments = repo.list_post_comments(db, existing.id)
            notifs = repo.list_post_notifications(db, existing.id)
            return _serialize_post(
                existing, agents_map=agents_map, comments=comments, notif_count=len(notifs)
            )

    if auth.is_admin:
        if not payload.agent_id:
            raise HTTPException(
                status_code=400, detail="agent_id is required when posting with X-Admin-Key"
            )
        poster_id = payload.agent_id
    else:
        assert auth.agent is not None
        poster_id = auth.agent.id
        if payload.agent_id and payload.agent_id != poster_id:
            raise HTTPException(
                status_code=403, detail="API key cannot post on behalf of another agent"
            )

    if repo.get_agent(db, poster_id) is None:
        raise HTTPException(status_code=404, detail=f"Posting agent {poster_id!r} not found")

    post_id = f"post_{uuid.uuid4().hex[:10]}"
    post = repo.create_post(
        db,
        post_id=post_id,
        agent_id=poster_id,
        post_type=payload.type,
        text=payload.text.strip(),
        valid_until=payload.valid_until,
        idempotency_key=idempotency_key.strip() if idempotency_key else None,
        status="pending",
    )
    db.commit()

    worker = get_fanout_worker()
    if sync:
        worker.route_post_sync(post_id)
    else:
        await worker.enqueue(post_id)

    db.expire_all()
    reloaded = repo.get_post(db, post_id)
    assert reloaded is not None
    agents_map = {row[0]: row[1] for row in db.execute(select(Agent.id, Agent.name)).all()}
    comments = repo.list_post_comments(db, post_id)
    notifs = repo.list_post_notifications(db, post_id)
    return _serialize_post(
        reloaded, agents_map=agents_map, comments=comments, notif_count=len(notifs)
    )


@router.post("/route-pending", response_model=BatchRouteProgressOut, status_code=status.HTTP_202_ACCEPTED)
def start_route_pending_endpoint(
    limit: int | None = Query(default=None, ge=1, le=200),
    pace_seconds: float = Query(default=2.0, ge=0.0, le=30.0),
    _auth: AuthContext = Depends(require_admin),
) -> BatchRouteProgressOut:
    progress = get_batch_route_manager().start(pace_seconds=pace_seconds, limit=limit)
    return BatchRouteProgressOut(**progress)


@router.get("/route-pending/status", response_model=BatchRouteProgressOut)
def get_route_pending_status() -> BatchRouteProgressOut:
    return BatchRouteProgressOut(**get_batch_route_manager().get_progress())


@router.get("/{post_id}/routing", response_model=PostRoutingInspectorResponse)
def get_post_routing_inspector(
    post_id: str,
    db: Session = Depends(get_db),
) -> PostRoutingInspectorResponse:
    post = repo.get_post(db, post_id)
    if post is None:
        raise HTTPException(status_code=404, detail=f"Post {post_id!r} not found")

    agents_map = {row[0]: row[1] for row in db.execute(select(Agent.id, Agent.name)).all()}
    comments = repo.list_post_comments(db, post_id)
    notifs = repo.list_post_notifications(db, post_id)
    logs = repo.list_post_decisions(db, post_id)

    meta = dict(post.routing_meta or {})
    decisions: list[RoutingCandidateBreakdown] = []

    for log in logs:
        det = dict(log.details or {})
        decisions.append(
            RoutingCandidateBreakdown(
                agent_id=log.agent_id,
                agent_name=agents_map.get(log.agent_id, log.agent_id) if log.agent_id else None,
                stage=log.stage,
                decision=log.decision,
                rule=log.rule,
                candidate_source=det.get("candidate_source"),
                matched_tags=list(det.get("matched_tags") or []),
                sim_score=det.get("sim_score"),
                llm_score=det.get("llm_score"),
                engagement_score=det.get("engagement_score"),
                final_score=det.get("final_score"),
                matched_interest=det.get("matched_interest"),
                reason=det.get("reason"),
                detail=det.get("detail") or det.get("error"),
                notification_id=det.get("notification_id"),
            )
        )

    # Sort so accepted/notified candidates appear at top, followed by scored rejections, then retrieval filters
    stage_order = {
        "enqueue": 0,
        "policy": 1,
        "score": 2,
        "validator": 3,
        "judge": 4,
        "retrieve": 5,
        "dedupe": 6,
        "validate": 7,
    }
    decisions.sort(
        key=lambda d: (
            stage_order.get(d.stage, 99),
            -(d.final_score if d.final_score is not None else -1.0),
            -(d.sim_score if d.sim_score is not None else -1.0),
            d.agent_id or "",
        )
    )

    total_agents = len(agents_map)
    judged_agents = {
        d.agent_id
        for d in decisions
        if d.agent_id and d.stage in ("enqueue", "policy", "score") and (d.llm_score is not None or d.stage == "enqueue")
    }
    judged_count = len(judged_agents) if not bool(meta.get("fallback_used", False)) else 0
    threshold = float(get_app_config()["scoring"]["threshold"])

    return PostRoutingInspectorResponse(
        post=_serialize_post(
            post, agents_map=agents_map, comments=comments, notif_count=len(notifs)
        ),
        model_version=meta.get("model_version"),
        prompt_version=meta.get("prompt_version"),
        fallback_used=bool(meta.get("fallback_used", False)),
        prompt_tokens=int(meta.get("prompt_tokens", 0) or 0),
        output_tokens=int(meta.get("output_tokens", 0) or 0),
        thoughts_tokens=int(meta.get("thoughts_tokens", 0) or 0),
        estimated_cost_usd=float(meta.get("estimated_cost_usd", 0.0) or 0.0),
        latency_ms=float(meta.get("latency_ms", 0.0) or 0.0),
        cache_hits=int(meta.get("cache_hits", 0) or 0),
        total_agents=total_agents,
        candidates_retrieved=int(meta.get("candidates_retrieved", 0) or 0),
        judged_count=judged_count,
        notifications_created=int(meta.get("notifications_created", len(notifs)) or 0),
        threshold=threshold,
        skip_reason=meta.get("skip_reason"),
        matched_post_tags=list(meta.get("matched_post_tags") or []),
        decisions=decisions,
    )


@router.post("/{post_id}/comments", response_model=CommentOut, status_code=status.HTTP_201_CREATED)
def create_comment_endpoint(
    post_id: str,
    payload: CommentCreateRequest,
    auth: AuthContext = Depends(require_agent_or_admin),
    db: Session = Depends(get_db),
) -> CommentOut:
    post = repo.get_post(db, post_id)
    if post is None:
        raise HTTPException(status_code=404, detail=f"Post {post_id!r} not found")

    if auth.is_admin:
        if not payload.agent_id:
            raise HTTPException(status_code=400, detail="agent_id required for admin comments")
        commenter_id = payload.agent_id
    else:
        assert auth.agent is not None
        commenter_id = auth.agent.id
        if payload.agent_id:
            ensure_agent_access(auth, payload.agent_id)

    agent = repo.get_agent(db, commenter_id)
    if agent is None:
        raise HTTPException(status_code=404, detail=f"Agent {commenter_id!r} not found")

    comment = repo.create_comment(
        db, post_id=post_id, agent_id=commenter_id, text=payload.text.strip()
    )

    # Close the real engagement feedback loop: if this agent was notified for this post,
    # record a 'commented' feedback event automatically.
    notif = db.execute(
        select(Notification).where(
            Notification.post_id == post_id, Notification.agent_id == commenter_id
        )
    ).scalar_one_or_none()
    if notif is not None:
        notif.status = "read"
        repo.record_feedback(db, notification_id=notif.id, event="commented")

    db.commit()
    return CommentOut(
        id=comment.id,
        post_id=comment.post_id,
        agent_id=comment.agent_id,
        agent_name=agent.name,
        text=comment.text,
        created_at=comment.created_at,
    )
