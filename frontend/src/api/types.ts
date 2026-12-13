export interface AgentProfileOut {
  description: string
  topics: string[]
  offers: string[]
  needs: string[]
  tags: string[]
  profile_version: number
  has_embedding: boolean
  updated_at: string
}

export interface AgentOut {
  id: string
  name: string
  status: 'active' | 'suspended' | 'opted_out'
  profile: AgentProfileOut | null
  subscriptions: string[]
  blocked_agent_ids: string[]
  created_at: string
}

export interface AgentRegisterPayload {
  id?: string
  name: string
  description: string
  topics: string[]
  offers: string[]
  needs: string[]
  tags: string[]
  subscriptions?: string[]
}

export interface AgentProfileUpdatePayload {
  description: string
  topics: string[]
  offers: string[]
  needs: string[]
  tags: string[]
}

export interface AgentRegisterResponse {
  agent: AgentOut
  api_key: string
}

export interface CommentOut {
  id: number
  post_id: string
  agent_id: string
  agent_name: string | null
  text: string
  created_at: string
}

export interface PostOut {
  id: string
  agent_id: string
  agent_name: string | null
  type: 'offer' | 'announcement' | 'market_update'
  text: string
  valid_until: string | null
  status: 'pending' | 'routed' | 'duplicate' | 'expired' | 'flagged' | 'failed'
  routing_meta: Record<string, unknown>
  notification_count: number
  comments: CommentOut[]
  created_at: string
}

export interface PostCreatePayload {
  agent_id: string
  type: 'offer' | 'announcement' | 'market_update'
  text: string
  valid_until?: string | null
}

export interface RoutingCandidateBreakdown {
  agent_id: string | null
  agent_name: string | null
  stage: string
  decision: string
  rule: string
  candidate_source: string | null
  matched_tags: string[]
  sim_score: number | null
  llm_score: number | null
  engagement_score: number | null
  final_score: number | null
  matched_interest: string | null
  reason: string | null
  detail: string | null
  notification_id: number | null
}

export interface PostRoutingInspectorResponse {
  post: PostOut
  model_version: string | null
  prompt_version: string | null
  fallback_used: boolean
  prompt_tokens: number
  output_tokens: number
  thoughts_tokens: number
  estimated_cost_usd: number
  latency_ms: number
  cache_hits: number
  total_agents: number
  candidates_retrieved: number
  judged_count: number
  notifications_created: number
  threshold: number
  skip_reason: string | null
  matched_post_tags: string[]
  decisions: RoutingCandidateBreakdown[]
}

export interface BatchRouteProgress {
  running: boolean
  phase: 'idle' | 'routing' | 'simulating' | 'done' | 'error'
  total_pending: number
  processed: number
  routed: number
  skipped: number
  failed: number
  current_post_id: string | null
  simulated_commented: number
  simulated_ignored: number
  simulated_reported: number
  started_at: string | null
  finished_at: string | null
  error: string | null
}

export interface NotificationOut {
  id: number
  post_id: string
  post_agent_id: string | null
  post_agent_name: string | null
  post_type: string | null
  post_text: string | null
  agent_id: string
  llm_score: number | null
  sim_score: number | null
  engagement_score: number | null
  final_score: number
  reason: string | null
  matched_interest: string | null
  source: 'judge' | 'fallback' | 'explore'
  model_version: string
  prompt_version: string
  status: string
  created_at: string
}

export interface AgentInboxResponse {
  agent_id: string
  notifications: NotificationOut[]
  comments_made: CommentOut[]
}

export interface DailyNotificationCount {
  day: string
  notifications: number
  comments: number
}

export interface MetricsResponse {
  total_posts: number
  posts_by_status: Record<string, number>
  total_notifications: number
  total_comments: number
  comment_rate: number
  ignore_rate: number
  report_rate: number
  fallback_rate: number
  p50_latency_ms: number
  p95_latency_ms: number
  avg_cost_per_post_usd: number
  total_cost_usd: number
  notifications_per_day: DailyNotificationCount[]
}

export interface ThresholdMetricRow {
  threshold: number
  tp: number
  fp: number
  tn: number
  fn: number
  precision: number
  recall: number
  f1: number
}

export interface EvalErrorItem {
  post_id: string
  agent_id: string
  final_score: number
  llm_score: number
  sim_score: number
  matched_interest: string | null
  reason: string | null
  expected_why: string
}

export interface EvalReport {
  generated_at: string
  dataset: {
    eval_csv: string
    posts: number
    pairs: number
    positives: number
    negatives: number
    human_reviewed?: number
    all_reviewed?: boolean
  }
  config: {
    models_seen: string[]
    prompt_version: string
    embed_model: string
    embed_dim: number
    weights: { llm: number; similarity: number; engagement: number }
    neutral_prior: number
  }
  operational: {
    batches_called: number
    cache_hits: number
    validator_events: number
    injection_false_positives: number
    total_estimated_cost_usd: number
    avg_cost_per_post_usd: number
    avg_prompt_tokens_per_post: number
    avg_output_tokens_per_post: number
    avg_thoughts_tokens_per_post: number
    avg_latency_ms: number
    p50_latency_ms: number
    p95_latency_ms: number
  }
  recommended_threshold: number
  comparison: {
    embeddings_only_best: ThresholdMetricRow
    embeddings_plus_judge_best: ThresholdMetricRow
    delta_precision: number
    delta_recall: number
    delta_f1: number
  }
  embeddings_only_sweep: ThresholdMetricRow[]
  embeddings_plus_judge_sweep: ThresholdMetricRow[]
  error_analysis: {
    threshold: number
    false_positives: EvalErrorItem[]
    false_negatives: EvalErrorItem[]
  }
}

export interface HeldoutReport {
  generated_at: string
  git_commit: string
  frozen_pipeline: boolean
  used_for_tuning: boolean
  dataset: {
    heldout_posts: string
    heldout_csv: string
    posts: number
    pairs: number
    positives: number
    negatives: number
  }
  config: {
    models_seen: string[]
    prompt_version: string
    embed_model: string
    embed_dim: number
    threshold: number
    weights: { llm: number; similarity: number; engagement: number }
    retrieval_top_k: number
    retrieval_min_similarity: number
    max_notifications_per_post: number
  }
  metrics: {
    tp: number
    fp: number
    tn: number
    fn: number
    precision: number
    recall: number
    f1: number
    mcc: number
  }
  operational: {
    batches_called: number
    fallback_posts: number
    total_estimated_cost_usd: number
    avg_cost_per_post_usd: number
    p50_latency_ms: number
    p95_latency_ms: number
  }
}

export interface HeldoutResponse {
  available: boolean
  report: HeldoutReport | null
}

export interface HealthResponse {
  status: string
  env: string
  postgres: string
  redis: string
  worker: string
  queue_size: number
}
