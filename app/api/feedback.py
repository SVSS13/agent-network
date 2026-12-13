from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.schemas import FeedbackOut, FeedbackRequest
from app.core.auth import AuthContext, ensure_agent_access, require_agent_or_admin
from app.db import repo
from app.db.models import Notification
from app.db.session import get_db

router = APIRouter(prefix="/notifications", tags=["feedback"])


@router.post("/{notification_id}/feedback", response_model=FeedbackOut, status_code=status.HTTP_201_CREATED)
def submit_notification_feedback(
    notification_id: int,
    payload: FeedbackRequest,
    auth: AuthContext = Depends(require_agent_or_admin),
    db: Session = Depends(get_db),
) -> FeedbackOut:
    notif = db.get(Notification, notification_id)
    if notif is None:
        raise HTTPException(status_code=404, detail=f"Notification {notification_id} not found")

    ensure_agent_access(auth, notif.agent_id)

    fb = repo.record_feedback(db, notification_id=notification_id, event=payload.event)
    if payload.event == "delivered" and notif.status == "pending":
        notif.status = "delivered"
    elif payload.event in ("opened", "commented", "ignored", "reported"):
        notif.status = "read"

    db.commit()
    return FeedbackOut(
        id=fb.id,
        notification_id=fb.notification_id,
        event=fb.event,
        created_at=fb.created_at,
    )
