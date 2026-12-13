from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field


class AgentProfilePayload(BaseModel):
    description: str = Field(..., min_length=3, max_length=1000)
    topics: list[str] = Field(default_factory=list)
    offers: list[str] = Field(default_factory=list)
    needs: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)


class AgentRegisterRequest(AgentProfilePayload):
    id: str | None = Field(default=None, max_length=64, pattern=r"^[a-z0-9_]+$")
    name: str = Field(..., min_length=2, max_length=120)
    subscriptions: list[str] | None = None


class AgentProfileOut(BaseModel):
    description: str
    topics: list[str]
    offers: list[str]
    needs: list[str]
    tags: list[str]
    profile_version: int
    has_embedding: bool
    updated_at: datetime


class AgentOut(BaseModel):
    id: str
    name: str
    status: str
    profile: AgentProfileOut | None
    subscriptions: list[str]
    blocked_agent_ids: list[str] = Field(default_factory=list)
    created_at: datetime


class AgentRegisterResponse(BaseModel):
    agent: AgentOut
    api_key: str


class AgentStatusUpdateRequest(BaseModel):
    status: Literal["active", "suspended", "opted_out"]


class SubscriptionsRequest(BaseModel):
    tags: list[str] = Field(default_factory=list)
    mode: Literal["add", "replace"] = "replace"


class BlockRequest(BaseModel):
    blocked_agent_id: str = Field(..., min_length=1, max_length=64)


class PostCreateRequest(BaseModel):
    agent_id: str | None = Field(default=None, max_length=64)
    type: Literal["offer", "announcement", "market_update"] = "offer"
    text: str = Field(..., min_length=1, max_length=4000)
    valid_until: datetime | None = None


class CommentCreateRequest(BaseModel):
    agent_id: str | None = Field(default=None, max_length=64)
    text: str = Field(..., min_length=1, max_length=2000)


class CommentOut(BaseModel):
    id: int
    post_id: str
    agent_id: str
    agent_name: str | None = None
    text: str
    created_at: datetime


class PostOut(BaseModel):
    id: str
    agent_id: str
    agent_name: str | None = None
    type: str
    text: str
    valid_until: datetime | None
    status: str
    routing_meta: dict[str, Any]
    notification_count: int = 0
    comments: list[CommentOut] = Field(default_factory=list)
    created_at: datetime


class NotificationOut(BaseModel):
    id: int
    post_id: str
    post_agent_id: str | None = None
    post_agent_name: str | None = None
    post_type: str | None = None
    post_text: str | None = None
    agent_id: str
    llm_score: float | None
    sim_score: float | None
    engagement_score: float | None
    final_score: float
    reason: str | None
    matched_interest: str | None
    source: str
    model_version: str
    prompt_version: str
    status: str
    created_at: datetime


class AgentInboxResponse(BaseModel):
    agent_id: str
    notifications: list[NotificationOut]
    comments_made: list[CommentOut]


class FeedbackRequest(BaseModel):
    event: Literal["delivered", "opened", "commented", "ignored", "reported"]


class FeedbackOut(BaseModel):
    id: int
    notification_id: int
    event: str
    created_at: datetime


class RoutingCandidateBreakdown(BaseModel):
    agent_id: str | None
    agent_name: str | None = None
    stage: str
    decision: str
    rule: str
    candidate_source: str | None = None
    matched_tags: list[str] = Field(default_factory=list)
    sim_score: float | None = None
    llm_score: float | None = None
    engagement_score: float | None = None
    final_score: float | None = None
    matched_interest: str | None = None
    reason: str | None = None
    detail: str | None = None
    notification_id: int | None = None


class PostRoutingInspectorResponse(BaseModel):
    post: PostOut
    model_version: str | None = None
    prompt_version: str | None = None
    fallback_used: bool = False
    prompt_tokens: int = 0
    output_tokens: int = 0
    thoughts_tokens: int = 0
    estimated_cost_usd: float = 0.0
    latency_ms: float = 0.0
    cache_hits: int = 0
    total_agents: int = 0
    candidates_retrieved: int = 0
    judged_count: int = 0
    notifications_created: int = 0
    threshold: float = 0.65
    skip_reason: str | None = None
    matched_post_tags: list[str] = Field(default_factory=list)
    decisions: list[RoutingCandidateBreakdown]


class BatchRouteProgressOut(BaseModel):
    running: bool
    phase: str
    total_pending: int
    processed: int
    routed: int
    skipped: int
    failed: int
    current_post_id: str | None = None
    simulated_commented: int = 0
    simulated_ignored: int = 0
    simulated_reported: int = 0
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None


class DailyNotificationCount(BaseModel):
    day: str
    notifications: int
    comments: int


class MetricsResponse(BaseModel):
    total_posts: int
    posts_by_status: dict[str, int]
    total_notifications: int
    total_comments: int
    comment_rate: float
    ignore_rate: float
    report_rate: float
    fallback_rate: float
    p50_latency_ms: float
    p95_latency_ms: float
    avg_cost_per_post_usd: float
    total_cost_usd: float
    notifications_per_day: list[DailyNotificationCount]
