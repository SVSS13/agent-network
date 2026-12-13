from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.schemas import DailyNotificationCount, MetricsResponse
from app.core.config import PROJECT_ROOT
from app.db.models import Comment, FeedbackEvent, Notification, Post
from app.db.session import get_db

router = APIRouter(tags=["metrics"])


@router.get("/metrics", response_model=MetricsResponse)
def get_metrics(db: Session = Depends(get_db)) -> MetricsResponse:
    posts = list(db.execute(select(Post)).scalars().all())
    posts_by_status = dict(Counter(p.status for p in posts))

    notifs = list(
        db.execute(select(Notification).where(Notification.status != "dropped_expired"))
        .scalars()
        .all()
    )
    total_notifs = len(notifs)
    total_comments = int(db.execute(select(func.count(Comment.id))).scalar_one())

    # Distinct notifications with each feedback event
    fb_rows = db.execute(
        select(FeedbackEvent.event, func.count(func.distinct(FeedbackEvent.notification_id)))
        .group_by(FeedbackEvent.event)
    ).all()
    fb_by_event = {str(r[0]): int(r[1]) for r in fb_rows}

    fallback_notifs = sum(1 for n in notifs if n.source == "fallback")
    comment_rate = round(fb_by_event.get("commented", 0) / total_notifs, 4) if total_notifs else 0.0
    ignore_rate = round(fb_by_event.get("ignored", 0) / total_notifs, 4) if total_notifs else 0.0
    report_rate = round(fb_by_event.get("reported", 0) / total_notifs, 4) if total_notifs else 0.0
    fallback_rate = round(fallback_notifs / total_notifs, 4) if total_notifs else 0.0

    latencies: list[float] = []
    costs: list[float] = []
    for p in posts:
        meta = p.routing_meta or {}
        if "latency_ms" in meta and meta["latency_ms"] is not None:
            latencies.append(float(meta["latency_ms"]))
        if "estimated_cost_usd" in meta and meta["estimated_cost_usd"] is not None:
            costs.append(float(meta["estimated_cost_usd"]))

    p50_latency = round(float(np.percentile(latencies, 50)), 2) if latencies else 0.0
    p95_latency = round(float(np.percentile(latencies, 95)), 2) if latencies else 0.0
    total_cost = round(sum(costs), 6)
    avg_cost = round(total_cost / len(costs), 6) if costs else 0.0

    # Daily notifications + comments series for Recharts
    daily_notifs: dict[str, int] = defaultdict(int)
    for n in notifs:
        day = n.created_at.strftime("%Y-%m-%d")
        daily_notifs[day] += 1

    daily_comments: dict[str, int] = defaultdict(int)
    for c_ts in db.execute(select(Comment.created_at)).scalars().all():
        daily_comments[c_ts.strftime("%Y-%m-%d")] += 1

    all_days = sorted(set(daily_notifs.keys()) | set(daily_comments.keys()))
    series = [
        DailyNotificationCount(
            day=day,
            notifications=daily_notifs.get(day, 0),
            comments=daily_comments.get(day, 0),
        )
        for day in all_days
    ]

    return MetricsResponse(
        total_posts=len(posts),
        posts_by_status=posts_by_status,
        total_notifications=total_notifs,
        total_comments=total_comments,
        comment_rate=comment_rate,
        ignore_rate=ignore_rate,
        report_rate=report_rate,
        fallback_rate=fallback_rate,
        p50_latency_ms=p50_latency,
        p95_latency_ms=p95_latency,
        avg_cost_per_post_usd=avg_cost,
        total_cost_usd=total_cost,
        notifications_per_day=series,
    )


@router.get("/eval/latest")
def get_latest_eval() -> dict[str, Any]:
    eval_path: Path = PROJECT_ROOT / "data" / "eval_latest.json"
    if not eval_path.exists():
        raise HTTPException(
            status_code=404,
            detail="No evaluation report found yet. Run `make eval` first.",
        )
    return json.loads(eval_path.read_text(encoding="utf-8"))
