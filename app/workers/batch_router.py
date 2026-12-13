"""Background batch router for routing all pending posts sequentially with pacing + simulated agent reactions."""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select

from app.db import repo
from app.db.models import Agent, Comment, Notification, Post
from app.db.session import get_session_factory
from app.llm.base import CandidateProfile, PostInput
from app.llm.gemini import get_llm_client
from app.routing.pipeline import RoutingPipeline

logger = logging.getLogger(__name__)

# Active simulated agents spanning payments, banking, insurance, travel, telecom, food & retail
SIMULATED_AGENT_IDS = (
    "phonepe",
    "hdfc_bank",
    "paytm",
    "sbi_card",
    "icici_bank",
    "acko",
    "makemytrip",
    "airtel",
    "zomato",
    "eatsure",
)

# Direct competitor clusters (used by simulated agents to realistically report rival spam)
_COMPETITOR_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"swiggy", "zomato", "eatsure", "magicpin", "zepto"}),
    frozenset({"phonepe", "paytm", "cred", "bharatpe"}),
    frozenset({"flipkart", "myntra", "meesho"}),
    frozenset({"airtel", "jio", "vi_telecom", "bsnl"}),
    frozenset({"bajaj_auto", "ola_electric"}),
    frozenset({"maruti_suzuki", "tata_motors", "mahindra_auto"}),
    frozenset({"makemytrip", "cleartrip"}),
    frozenset({"acko", "hdfc_ergo", "digit_insurance", "policybazaar"}),
)


def _are_direct_competitors(a: str, b: str) -> bool:
    if a == b:
        return False
    return any(a in group and b in group for group in _COMPETITOR_GROUPS)


@dataclass
class BatchRouteProgress:
    running: bool = False
    phase: str = "idle"  # idle | routing | simulating | done | error
    total_pending: int = 0
    processed: int = 0
    routed: int = 0
    skipped: int = 0
    failed: int = 0
    current_post_id: str | None = None
    simulated_commented: int = 0
    simulated_ignored: int = 0
    simulated_reported: int = 0
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def run_simulated_agents_db(
    *,
    pace_seconds: float = 1.5,
    engage_threshold: float = 0.72,
    max_llm_comments: int = 40,
    on_event: Any = None,
) -> dict[str, int]:
    """Run simulated agents directly against Postgres using Gemini LLM-drafted comments.

    Produces a realistic mix of:
      - LLM-drafted comments + 'commented' feedback (high-scoring complementary partners)
      - 'ignored' feedback (borderline / lower-priority notifications)
      - 'reported' feedback (direct competitor offers or weak explore notifications)
    """
    session_factory = get_session_factory()
    llm = get_llm_client()
    stats = {"commented": 0, "ignored": 0, "reported": 0}

    with session_factory() as db:
        agents = {a.id: a for a in repo.list_agents(db)}

        for aid in SIMULATED_AGENT_IDS:
            agent = agents.get(aid)
            if agent is None or agent.status != "active" or agent.profile is None:
                continue

            notifs = repo.list_agent_inbox(db, aid, limit=100)
            if not notifs:
                continue

            existing_comment_posts = set(
                db.execute(select(Comment.post_id).where(Comment.agent_id == aid)).scalars().all()
            )
            post_ids = list({n.post_id for n in notifs})
            posts_map = {
                p.id: p
                for p in db.execute(select(Post).where(Post.id.in_(post_ids))).scalars().all()
            }

            cand_profile = CandidateProfile(
                agent_id=agent.id,
                name=agent.name,
                description=agent.profile.description,
                topics=list(agent.profile.topics),
                offers=list(agent.profile.offers),
                needs=list(agent.profile.needs),
                tags=list(agent.profile.tags),
                profile_version=agent.profile.profile_version,
            )

            for notif in notifs:
                if notif.status == "read" or notif.post_id in existing_comment_posts:
                    continue

                post = posts_map.get(notif.post_id)
                if post is None:
                    continue

                if notif.status == "pending":
                    notif.status = "delivered"
                    repo.record_feedback(db, notification_id=notif.id, event="delivered")

                # 1. Direct competitor or weak explore notification -> report as not relevant
                is_competitor = _are_direct_competitors(aid, post.agent_id)
                if is_competitor or (notif.source == "explore" and notif.final_score < 0.62):
                    notif.status = "read"
                    repo.record_feedback(db, notification_id=notif.id, event="reported")
                    stats["reported"] += 1
                    db.commit()
                    if on_event:
                        on_event("reported", aid, notif, None)
                    continue

                # 2. High-confidence complementary tie-in -> draft reply with Gemini LLM
                if notif.final_score >= engage_threshold and stats["commented"] < max_llm_comments:
                    try:
                        reply = llm.draft_comment(
                            cand_profile,
                            PostInput(
                                id=post.id,
                                agent_id=post.agent_id,
                                post_type=post.type,
                                text=post.text,
                            ),
                        )
                    except Exception as exc:
                        logger.warning("LLM draft_comment failed for %s on %s: %s", aid, post.id, exc)
                        continue

                    repo.create_comment(db, post_id=post.id, agent_id=aid, text=reply)
                    notif.status = "read"
                    repo.record_feedback(db, notification_id=notif.id, event="commented")
                    existing_comment_posts.add(post.id)
                    stats["commented"] += 1
                    db.commit()
                    if on_event:
                        on_event("commented", aid, notif, reply)
                    if pace_seconds > 0:
                        time.sleep(pace_seconds)
                else:
                    # 3. Moderate/lower-priority notification -> mark ignored
                    notif.status = "read"
                    repo.record_feedback(db, notification_id=notif.id, event="ignored")
                    stats["ignored"] += 1
                    db.commit()
                    if on_event:
                        on_event("ignored", aid, notif, None)

    return stats


class BatchRouteManager:
    """Thread-safe background runner for routing all pending posts + simulating agent reactions."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._progress = BatchRouteProgress()
        self._thread: threading.Thread | None = None

    def get_progress(self) -> dict[str, Any]:
        with self._lock:
            return self._progress.to_dict()

    def start(self, *, pace_seconds: float = 2.0, limit: int | None = None) -> dict[str, Any]:
        with self._lock:
            if self._progress.running:
                return self._progress.to_dict()
            self._progress = BatchRouteProgress(
                running=True,
                phase="routing",
                started_at=datetime.now(timezone.utc).isoformat(),
            )
            self._thread = threading.Thread(
                target=self._run_worker,
                kwargs={"pace_seconds": pace_seconds, "limit": limit},
                daemon=True,
                name="batch-route-all",
            )
            self._thread.start()
            return self._progress.to_dict()

    def _update(self, **kwargs: Any) -> None:
        with self._lock:
            for k, v in kwargs.items():
                setattr(self._progress, k, v)

    def _run_worker(self, *, pace_seconds: float, limit: int | None) -> None:
        try:
            session_factory = get_session_factory()
            pipeline = RoutingPipeline()

            with session_factory() as db:
                stmt = (
                    select(Post.id)
                    .where(Post.status == "pending")
                    .order_by(Post.created_at.asc(), Post.id.asc())
                )
                if limit is not None:
                    stmt = stmt.limit(limit)
                pending_ids = list(db.execute(stmt).scalars().all())

            self._update(total_pending=len(pending_ids))

            for idx, pid in enumerate(pending_ids):
                self._update(current_post_id=pid)
                used_llm = False
                try:
                    with session_factory() as db:
                        post = repo.get_post(db, pid)
                        if post is None or post.status != "pending":
                            continue
                        res = pipeline.route_post(db, post, enforce_rate_limit=False)
                        db.commit()
                        used_llm = res.prompt_tokens > 0
                        with self._lock:
                            self._progress.processed += 1
                            if res.status == "routed":
                                self._progress.routed += 1
                            else:
                                self._progress.skipped += 1
                except Exception as exc:
                    logger.exception("BatchRouteManager failed on post %s: %s", pid, exc)
                    with self._lock:
                        self._progress.processed += 1
                        self._progress.failed += 1

                if used_llm and idx + 1 < len(pending_ids) and pace_seconds > 0:
                    time.sleep(pace_seconds)

            self._update(phase="simulating", current_post_id=None)

            def _on_sim(kind: str, _aid: str, _notif: Notification, _reply: str | None) -> None:
                with self._lock:
                    if kind == "commented":
                        self._progress.simulated_commented += 1
                    elif kind == "ignored":
                        self._progress.simulated_ignored += 1
                    elif kind == "reported":
                        self._progress.simulated_reported += 1

            run_simulated_agents_db(pace_seconds=min(pace_seconds, 1.5), on_event=_on_sim)

            self._update(
                running=False,
                phase="done",
                current_post_id=None,
                finished_at=datetime.now(timezone.utc).isoformat(),
            )
        except Exception as exc:
            logger.exception("BatchRouteManager crashed: %s", exc)
            self._update(
                running=False,
                phase="error",
                error=str(exc),
                finished_at=datetime.now(timezone.utc).isoformat(),
            )


_manager = BatchRouteManager()


def get_batch_route_manager() -> BatchRouteManager:
    return _manager
