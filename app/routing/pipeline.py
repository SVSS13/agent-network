from __future__ import annotations

import logging
import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_app_config, get_settings
from app.core.rate_limit import RedisTokenBucket, TokenBucket
from app.db import repo
from app.db.models import Notification, Post
from app.feedback.bandit import should_explore_borderline
from app.feedback.engagement import compute_pair_engagement_rate
from app.llm.base import LLMClient, PostInput
from app.llm.embeddings import embed_single_text
from app.llm.gemini import get_llm_client
from app.routing.candidates import retrieve_candidates
from app.routing.judge import JudgeCache, JudgeExecutionError, JudgeRunner
from app.routing.policy import (
    ScoredCandidate,
    apply_delivery_policies,
    check_post_moderation,
    is_post_expired,
)
from app.routing.scoring import ScoringWeights, compute_final_score

logger = logging.getLogger(__name__)


@dataclass
class RoutingResult:
    post_id: str
    status: str
    notifications: list[Notification] = field(default_factory=list)
    fallback_used: bool = False
    model_version: str = ""
    prompt_version: str = ""
    candidates_retrieved: int = 0
    prompt_tokens: int = 0
    output_tokens: int = 0
    thoughts_tokens: int = 0
    estimated_cost_usd: float = 0.0
    latency_ms: float = 0.0
    skip_reason: str | None = None


def _get_redis_client() -> Any | None:
    try:
        import redis

        client = redis.from_url(get_settings().redis_url, socket_connect_timeout=1)
        client.ping()
        return client
    except Exception:
        return None


class RoutingPipeline:
    """Executes the full 8-stage routing funnel (Stages [0]..[7]) for a single post."""

    def __init__(
        self,
        *,
        llm: LLMClient | None = None,
        redis_client: Any | None = None,
        use_redis: bool = True,
        config: dict[str, Any] | None = None,
        rng: random.Random | None = None,
        enable_exploration: bool = True,
        use_judge_cache: bool = True,
    ) -> None:
        self.cfg = config if config is not None else get_app_config()
        self.llm = llm or get_llm_client()
        if redis_client is not None:
            self.redis = redis_client
        elif use_redis:
            self.redis = _get_redis_client()
        else:
            self.redis = None
        self.rng = rng
        self.enable_exploration = enable_exploration
        self.use_judge_cache = use_judge_cache

        llm_cfg = self.cfg["llm"]
        ret_cfg = self.cfg["retrieval"]
        sc_cfg = self.cfg["scoring"]
        pol_cfg = self.cfg["policy"]

        self.ann_top_k = int(ret_cfg["ann_top_k"])
        self.min_similarity_floor = float(ret_cfg["min_similarity_floor"])
        self.near_dup_threshold = float(ret_cfg["near_duplicate_threshold"])
        self.fallback_sim_cutoff = float(ret_cfg["fallback_similarity_cutoff"])

        w_cfg = sc_cfg["weights"]
        self.weights = ScoringWeights(
            llm=float(w_cfg["llm"]),
            similarity=float(w_cfg["similarity"]),
            engagement=float(w_cfg["engagement"]),
        )
        self.threshold = float(sc_cfg["threshold"])
        self.neutral_prior = float(sc_cfg["neutral_engagement_prior"])
        self.ema_alpha = float(sc_cfg["ema_alpha"])
        self.wilson_z = float(sc_cfg["wilson_z"])
        self.epsilon_explore = float(sc_cfg["epsilon_explore"])
        self.explore_min_score = float(sc_cfg["explore_min_score"])

        self.max_per_post = int(pol_cfg["max_notifications_per_post"])
        self.max_per_agent_per_day = int(pol_cfg["max_notifications_per_agent_per_day"])
        self.pair_cooldown_minutes = int(pol_cfg["pair_cooldown_minutes"])

        self.post_rate_limiter = (
            RedisTokenBucket(
                self.redis,
                capacity=float(pol_cfg["post_rate_limit_capacity"]),
                refill_per_second=float(pol_cfg["post_rate_limit_refill_per_minute"]) / 60.0,
                prefix="rl:post:",
            )
            if self.redis is not None
            else TokenBucket(
                capacity=float(pol_cfg["post_rate_limit_capacity"]),
                refill_per_second=float(pol_cfg["post_rate_limit_refill_per_minute"]) / 60.0,
            )
        )

        self.judge_cache = JudgeCache(
            redis_client=self.redis,
            ttl_seconds=int(llm_cfg["judge_cache_ttl_seconds"]),
        )
        self.judge_runner = JudgeRunner(
            self.llm,
            cache=self.judge_cache,
            prompt_version=str(llm_cfg["prompt_version"]),
            batch_size=int(llm_cfg["judge_batch_size"]),
            llm_relevant_threshold=self.threshold,
        )

    def route_post(
        self,
        db: Session,
        post: Post,
        *,
        enforce_rate_limit: bool = True,
        now: datetime | None = None,
    ) -> RoutingResult:
        t0 = time.perf_counter()
        ts = now or datetime.now(timezone.utc)
        embed_dim = get_settings().embed_dim

        # --- Stage [0]: Validate + Expiry + Rate Limit + Moderation ---
        if is_post_expired(post.valid_until, now=ts):
            repo.log_decision(
                db,
                post_id=post.id,
                agent_id=None,
                stage="validate",
                decision="rejected",
                rule="post_expired",
                details={"valid_until": post.valid_until.isoformat() if post.valid_until else None},
            )
            elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
            repo.update_post_embedding_and_status(
                db,
                post.id,
                status="expired",
                routing_meta={"skip_reason": "post_expired", "latency_ms": elapsed},
            )
            db.flush()
            return RoutingResult(
                post_id=post.id, status="expired", latency_ms=elapsed, skip_reason="post_expired"
            )

        if enforce_rate_limit and not self.post_rate_limiter.allow(post.agent_id, 1.0):
            repo.log_decision(
                db,
                post_id=post.id,
                agent_id=post.agent_id,
                stage="validate",
                decision="rejected",
                rule="rate_limit_exceeded",
                details={"agent_id": post.agent_id},
            )
            elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
            repo.update_post_embedding_and_status(
                db,
                post.id,
                status="failed",
                routing_meta={"skip_reason": "rate_limit_exceeded", "latency_ms": elapsed},
            )
            db.flush()
            return RoutingResult(
                post_id=post.id,
                status="failed",
                latency_ms=elapsed,
                skip_reason="rate_limit_exceeded",
            )

        mod = check_post_moderation(post.text)
        if mod.flagged:
            repo.log_decision(
                db,
                post_id=post.id,
                agent_id=None,
                stage="validate",
                decision="rejected",
                rule=mod.rule or "moderation_flagged",
                details={"detail": mod.detail},
            )
            elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
            repo.update_post_embedding_and_status(
                db,
                post.id,
                status="flagged",
                routing_meta={"skip_reason": mod.rule, "latency_ms": elapsed},
            )
            db.flush()
            return RoutingResult(
                post_id=post.id,
                status="flagged",
                latency_ms=elapsed,
                skip_reason=mod.rule,
            )

        # --- Stage [1]: Exact-Duplicate Check (normalized text_hash against already-routed posts) ---
        exact_dup = repo.find_exact_duplicate_post(db, post.text_hash, exclude_post_id=post.id)
        if exact_dup is not None:
            repo.log_decision(
                db,
                post_id=post.id,
                agent_id=None,
                stage="dedupe",
                decision="rejected",
                rule="exact_duplicate",
                details={"duplicate_of": exact_dup.id, "text_hash": post.text_hash},
            )
            elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
            repo.update_post_embedding_and_status(
                db,
                post.id,
                status="duplicate",
                routing_meta={
                    "skip_reason": "exact_duplicate",
                    "duplicate_of": exact_dup.id,
                    "latency_ms": elapsed,
                },
            )
            db.flush()
            return RoutingResult(
                post_id=post.id,
                status="duplicate",
                latency_ms=elapsed,
                skip_reason="exact_duplicate",
            )

        # --- Stage [2]: Embed Post (once, L2-normalized 768-dim) + Near-Duplicate Check ---
        if post.embedding is None:
            post_vec = embed_single_text(post.text, llm=self.llm)
            repo.update_post_embedding_and_status(
                db, post.id, embedding=post_vec, expected_dim=embed_dim
            )
            db.flush()
        else:
            post_vec = list(post.embedding)

        near_dups = repo.find_near_duplicate_posts(
            db,
            post_vec,
            min_similarity=self.near_dup_threshold,
            exclude_post_id=post.id,
            expected_dim=embed_dim,
        )
        near_dup_ids = [p.id for p, _ in near_dups]
        already_notified = repo.get_notified_agents_for_posts(db, [post.id, *near_dup_ids])
        if near_dups:
            repo.log_decision(
                db,
                post_id=post.id,
                agent_id=None,
                stage="dedupe",
                decision="skipped",
                rule="near_duplicate_detected",
                details={
                    "near_duplicates": [
                        {"post_id": p.id, "similarity": round(sim, 4)} for p, sim in near_dups
                    ],
                    "excluded_already_notified": sorted(already_notified),
                },
            )

        # --- Stage [3]: Candidate Retrieval (Tag Subscriptions UNION ANN top-K) ---
        retrieval = retrieve_candidates(
            db,
            poster_agent_id=post.agent_id,
            post_text=post.text,
            post_type=post.type,
            post_embedding=post_vec,
            ann_top_k=self.ann_top_k,
            min_similarity_floor=self.min_similarity_floor,
            already_notified_ids=already_notified,
        )

        for excl_agent, rule, detail in retrieval.excluded:
            repo.log_decision(
                db,
                post_id=post.id,
                agent_id=excl_agent,
                stage="retrieve",
                decision="rejected",
                rule=rule,
                details={"detail": detail},
            )

        for low_agent, sim in retrieval.low_similarity_rejected:
            rule = (
                "below_similarity_floor"
                if sim < self.min_similarity_floor
                else "outside_ann_top_k"
            )
            repo.log_decision(
                db,
                post_id=post.id,
                agent_id=low_agent,
                stage="retrieve",
                decision="rejected",
                rule=rule,
                details={
                    "candidate_source": "none",
                    "sim_score": sim,
                    "min_similarity_floor": self.min_similarity_floor,
                },
            )

        if not retrieval.candidates:
            repo.log_decision(
                db,
                post_id=post.id,
                agent_id=None,
                stage="retrieve",
                decision="skipped",
                rule="empty_candidates",
                details={"matched_tags": retrieval.matched_post_tags},
            )
            elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
            repo.update_post_embedding_and_status(
                db,
                post.id,
                status="routed",
                routing_meta={
                    "skip_reason": "empty_candidates",
                    "candidates_retrieved": 0,
                    "notifications_created": 0,
                    "fallback_used": False,
                    "latency_ms": elapsed,
                },
            )
            db.flush()
            return RoutingResult(
                post_id=post.id,
                status="routed",
                candidates_retrieved=0,
                latency_ms=elapsed,
                skip_reason="empty_candidates",
            )

        # --- Stages [4] & [5]: LLM Judge + Validators (Fail-Closed Fallback on Error) ---
        post_input = PostInput(
            id=post.id,
            agent_id=post.agent_id,
            post_type=post.type,
            text=post.text,
        )
        profiles = [c.profile for c in retrieval.candidates]
        cand_by_id = {c.profile.agent_id: c for c in retrieval.candidates}

        fallback_used = False
        judge_summary = None
        ungrounded_agents: set[str] = set()

        try:
            judge_summary = self.judge_runner.evaluate(
                post_input,
                profiles,
                post_hash=post.text_hash,
                use_cache=self.use_judge_cache,
            )
            for ev in judge_summary.validator_events:
                if ev.rule == "validator_ungrounded_interest" and ev.agent_id:
                    ungrounded_agents.add(ev.agent_id)
                repo.log_decision(
                    db,
                    post_id=post.id,
                    agent_id=ev.agent_id if ev.agent_id in cand_by_id else None,
                    stage="validator",
                    decision="rejected",
                    rule=ev.rule,
                    details={"detail": ev.detail},
                )

            if judge_summary.flag_post:
                repo.log_decision(
                    db,
                    post_id=post.id,
                    agent_id=None,
                    stage="validator",
                    decision="rejected",
                    rule="validator_post_flagged",
                    details={"detail": "Suspicious reason detected; post flagged and routing halted"},
                )
                elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
                repo.update_post_embedding_and_status(
                    db,
                    post.id,
                    status="flagged",
                    routing_meta={
                        "model_version": judge_summary.model_version,
                        "prompt_version": judge_summary.prompt_version,
                        "fallback_used": False,
                        "prompt_tokens": judge_summary.prompt_tokens,
                        "output_tokens": judge_summary.output_tokens,
                        "thoughts_tokens": judge_summary.thoughts_tokens,
                        "estimated_cost_usd": judge_summary.estimated_cost_usd,
                        "candidates_retrieved": len(retrieval.candidates),
                        "notifications_created": 0,
                        "latency_ms": elapsed,
                        "skip_reason": "validator_post_flagged",
                    },
                )
                db.flush()
                return RoutingResult(
                    post_id=post.id,
                    status="flagged",
                    model_version=judge_summary.model_version,
                    prompt_version=judge_summary.prompt_version,
                    candidates_retrieved=len(retrieval.candidates),
                    prompt_tokens=judge_summary.prompt_tokens,
                    output_tokens=judge_summary.output_tokens,
                    thoughts_tokens=judge_summary.thoughts_tokens,
                    estimated_cost_usd=judge_summary.estimated_cost_usd,
                    latency_ms=elapsed,
                    skip_reason="validator_post_flagged",
                )
        except JudgeExecutionError as exc:
            fallback_used = True
            logger.warning("Judge failed for post %s (%s); activating fail-closed fallback", post.id, exc)
            repo.log_decision(
                db,
                post_id=post.id,
                agent_id=None,
                stage="judge",
                decision="fallback",
                rule="judge_failed_fallback",
                details={"error": str(exc)},
            )

        # --- Stage [6]: Scoring, Thresholding & Optional Borderline Exploration ---
        passing_candidates: list[ScoredCandidate] = []
        model_version = (
            "fallback_embeddings_tags"
            if fallback_used or judge_summary is None
            else judge_summary.model_version
        )
        prompt_version = (
            "fallback"
            if fallback_used or judge_summary is None
            else judge_summary.prompt_version
        )

        for cand in retrieval.candidates:
            aid = cand.profile.agent_id
            history = repo.get_pair_engagement_history(db, post.agent_id, aid)
            outcomes = [commented for _, commented in history]
            eng_rate = compute_pair_engagement_rate(
                outcomes,
                neutral_prior=self.neutral_prior,
                ema_alpha=self.ema_alpha,
                wilson_z=self.wilson_z,
            )

            if fallback_used or judge_summary is None:
                # Fail-closed fallback: require high embedding similarity (or tag + high similarity)
                final_score = compute_final_score(
                    llm_score=None,
                    sim_score=cand.sim_score,
                    engagement_rate=eng_rate,
                    weights=self.weights,
                )
                tag_high_cutoff = self.fallback_sim_cutoff * 0.85
                qualifies = (cand.sim_score >= self.fallback_sim_cutoff) or (
                    bool(cand.matched_tags) and cand.sim_score >= tag_high_cutoff
                )
                details = {
                    "candidate_source": cand.source,
                    "matched_tags": cand.matched_tags,
                    "sim_score": cand.sim_score,
                    "llm_score": None,
                    "engagement_score": eng_rate,
                    "final_score": final_score,
                    "matched_interest": (
                        f"tag:{cand.matched_tags[0]}" if cand.matched_tags else "high_embedding_similarity"
                    ),
                    "reason": "Fallback match via high embedding similarity / tag subscription.",
                }
                if qualifies:
                    passing_candidates.append(
                        ScoredCandidate(
                            agent_id=aid,
                            candidate_source=cand.source,
                            matched_tags=cand.matched_tags,
                            sim_score=cand.sim_score,
                            llm_score=None,
                            engagement_score=eng_rate,
                            final_score=final_score,
                            matched_interest=details["matched_interest"],
                            reason=details["reason"],
                            decision_source="fallback",
                        )
                    )
                else:
                    repo.log_decision(
                        db,
                        post_id=post.id,
                        agent_id=aid,
                        stage="score",
                        decision="rejected",
                        rule="fallback_below_cutoff",
                        details=details,
                    )
                continue

            # Normal judge path
            j_item = judge_summary.items[aid]
            final_score = compute_final_score(
                llm_score=j_item.score,
                sim_score=cand.sim_score,
                engagement_rate=eng_rate,
                weights=self.weights,
            )
            details = {
                "candidate_source": cand.source,
                "matched_tags": cand.matched_tags,
                "sim_score": cand.sim_score,
                "llm_score": j_item.score,
                "engagement_score": eng_rate,
                "final_score": final_score,
                "matched_interest": j_item.matched_interest,
                "reason": j_item.reason,
            }

            if aid in ungrounded_agents:
                repo.log_decision(
                    db,
                    post_id=post.id,
                    agent_id=aid,
                    stage="score",
                    decision="rejected",
                    rule="validator_ungrounded_interest",
                    details=details,
                )
            elif not j_item.relevant:
                repo.log_decision(
                    db,
                    post_id=post.id,
                    agent_id=aid,
                    stage="score",
                    decision="rejected",
                    rule="judge_not_relevant",
                    details=details,
                )
            elif final_score >= self.threshold:
                passing_candidates.append(
                    ScoredCandidate(
                        agent_id=aid,
                        candidate_source=cand.source,
                        matched_tags=cand.matched_tags,
                        sim_score=cand.sim_score,
                        llm_score=j_item.score,
                        engagement_score=eng_rate,
                        final_score=final_score,
                        matched_interest=j_item.matched_interest,
                        reason=j_item.reason,
                        decision_source="judge",
                    )
                )
            elif self.enable_exploration and should_explore_borderline(
                final_score,
                threshold=self.threshold,
                explore_min_score=self.explore_min_score,
                epsilon=self.epsilon_explore,
                rng=self.rng,
            ):
                passing_candidates.append(
                    ScoredCandidate(
                        agent_id=aid,
                        candidate_source=cand.source,
                        matched_tags=cand.matched_tags,
                        sim_score=cand.sim_score,
                        llm_score=j_item.score,
                        engagement_score=eng_rate,
                        final_score=final_score,
                        matched_interest=j_item.matched_interest,
                        reason=j_item.reason,
                        decision_source="explore",
                    )
                )
            else:
                repo.log_decision(
                    db,
                    post_id=post.id,
                    agent_id=aid,
                    stage="score",
                    decision="rejected",
                    rule="below_threshold",
                    details=details,
                )

        # --- Stage [7]: Policy Caps/Cooldowns + Enqueue Notifications + Decision Log ---
        policy_res = apply_delivery_policies(
            db,
            sender_agent_id=post.agent_id,
            scored_candidates=passing_candidates,
            max_per_post=self.max_per_post,
            max_per_agent_per_day=self.max_per_agent_per_day,
            pair_cooldown_minutes=self.pair_cooldown_minutes,
            now=ts,
        )

        for rej_cand, rule, detail in policy_res.rejected:
            repo.log_decision(
                db,
                post_id=post.id,
                agent_id=rej_cand.agent_id,
                stage="policy",
                decision="rejected",
                rule=rule,
                details={
                    "detail": detail,
                    "candidate_source": rej_cand.candidate_source,
                    "matched_tags": rej_cand.matched_tags,
                    "sim_score": rej_cand.sim_score,
                    "llm_score": rej_cand.llm_score,
                    "engagement_score": rej_cand.engagement_score,
                    "final_score": rej_cand.final_score,
                    "matched_interest": rej_cand.matched_interest,
                    "reason": rej_cand.reason,
                },
            )

        notifications: list[Notification] = []
        for acc in policy_res.accepted:
            notif = repo.create_notification(
                db,
                post_id=post.id,
                agent_id=acc.agent_id,
                llm_score=acc.llm_score,
                sim_score=acc.sim_score,
                engagement_score=acc.engagement_score,
                final_score=acc.final_score,
                reason=acc.reason,
                matched_interest=acc.matched_interest,
                source=acc.decision_source,
                model_version=model_version,
                prompt_version=prompt_version,
                status="pending",
            )
            notifications.append(notif)
            repo.log_decision(
                db,
                post_id=post.id,
                agent_id=acc.agent_id,
                stage="enqueue",
                decision="accepted" if acc.decision_source == "judge" else acc.decision_source,
                rule=f"notified_{acc.decision_source}",
                details={
                    "notification_id": notif.id,
                    "candidate_source": acc.candidate_source,
                    "matched_tags": acc.matched_tags,
                    "sim_score": acc.sim_score,
                    "llm_score": acc.llm_score,
                    "engagement_score": acc.engagement_score,
                    "final_score": acc.final_score,
                    "matched_interest": acc.matched_interest,
                    "reason": acc.reason,
                },
            )

        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        prompt_tokens = judge_summary.prompt_tokens if judge_summary else 0
        output_tokens = judge_summary.output_tokens if judge_summary else 0
        thoughts_tokens = judge_summary.thoughts_tokens if judge_summary else 0
        est_cost = judge_summary.estimated_cost_usd if judge_summary else 0.0
        cache_hits = judge_summary.cache_hits if judge_summary else 0

        repo.update_post_embedding_and_status(
            db,
            post.id,
            status="routed",
            routing_meta={
                "model_version": model_version,
                "prompt_version": prompt_version,
                "fallback_used": fallback_used,
                "prompt_tokens": prompt_tokens,
                "output_tokens": output_tokens,
                "thoughts_tokens": thoughts_tokens,
                "estimated_cost_usd": est_cost,
                "cache_hits": cache_hits,
                "candidates_retrieved": len(retrieval.candidates),
                "notifications_created": len(notifications),
                "matched_post_tags": retrieval.matched_post_tags,
                "near_duplicate_of": near_dup_ids,
                "latency_ms": elapsed,
            },
        )
        db.flush()

        return RoutingResult(
            post_id=post.id,
            status="routed",
            notifications=notifications,
            fallback_used=fallback_used,
            model_version=model_version,
            prompt_version=prompt_version,
            candidates_retrieved=len(retrieval.candidates),
            prompt_tokens=prompt_tokens,
            output_tokens=output_tokens,
            thoughts_tokens=thoughts_tokens,
            estimated_cost_usd=est_cost,
            latency_ms=elapsed,
        )
