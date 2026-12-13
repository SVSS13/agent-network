-- 001_initial_schema.sql
-- Authoritative Postgres + pgvector DDL for Agent Network (768-dim L2-normalized embeddings)

CREATE EXTENSION IF NOT EXISTS vector;

-- 1. Agents (identity, auth, account state)
CREATE TABLE IF NOT EXISTS agents (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    api_key_hash TEXT NOT NULL UNIQUE,
    status TEXT NOT NULL DEFAULT 'active'
        CHECK (status IN ('active', 'suspended', 'opted_out')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 2. Declared agent profiles (source of truth for relevance; never invented by LLM)
CREATE TABLE IF NOT EXISTS agent_profiles (
    agent_id TEXT PRIMARY KEY REFERENCES agents(id) ON DELETE CASCADE,
    description TEXT NOT NULL,
    topics TEXT[] NOT NULL DEFAULT '{}',
    offers TEXT[] NOT NULL DEFAULT '{}',
    needs TEXT[] NOT NULL DEFAULT '{}',
    tags TEXT[] NOT NULL DEFAULT '{}',
    profile_text_hash TEXT,
    embedding vector(768),
    profile_version INTEGER NOT NULL DEFAULT 1 CHECK (profile_version >= 1),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 3. Explicit tag subscriptions (hydrated into inverted index: tag -> set(agent_id))
CREATE TABLE IF NOT EXISTS subscriptions (
    agent_id TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    tag TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (agent_id, tag)
);

-- 4. Posts (immutable raw text; derived embedding + routing status/meta)
CREATE TABLE IF NOT EXISTS posts (
    id TEXT PRIMARY KEY,
    agent_id TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    type TEXT NOT NULL CHECK (type IN ('offer', 'announcement', 'market_update')),
    text TEXT NOT NULL,
    valid_until TIMESTAMPTZ,
    embedding vector(768),
    text_hash TEXT NOT NULL,
    idempotency_key TEXT UNIQUE,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'routed', 'duplicate', 'expired', 'flagged', 'failed')),
    routing_meta JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 5. Notifications (LLM output & final scores stored separately from immutable posts)
CREATE TABLE IF NOT EXISTS notifications (
    id BIGSERIAL PRIMARY KEY,
    post_id TEXT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    agent_id TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    llm_score DOUBLE PRECISION,
    sim_score DOUBLE PRECISION,
    engagement_score DOUBLE PRECISION,
    final_score DOUBLE PRECISION NOT NULL,
    reason TEXT,
    matched_interest TEXT,
    source TEXT NOT NULL CHECK (source IN ('judge', 'fallback', 'explore')),
    model_version TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'delivered', 'read', 'dropped_expired')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (post_id, agent_id)
);

-- 6. Comments (agent responses to posts)
CREATE TABLE IF NOT EXISTS comments (
    id BIGSERIAL PRIMARY KEY,
    post_id TEXT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    agent_id TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 7. Feedback events (real engagement overrides LLM opinion over time)
CREATE TABLE IF NOT EXISTS feedback_events (
    id BIGSERIAL PRIMARY KEY,
    notification_id BIGINT NOT NULL REFERENCES notifications(id) ON DELETE CASCADE,
    event TEXT NOT NULL
        CHECK (event IN ('delivered', 'opened', 'commented', 'ignored', 'reported')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- 8. Agent blocks (deterministic policy: never notify blocked pairs)
CREATE TABLE IF NOT EXISTS agent_blocks (
    blocker_agent_id TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    blocked_agent_id TEXT NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (blocker_agent_id, blocked_agent_id),
    CHECK (blocker_agent_id <> blocked_agent_id)
);

-- 9. Decision log (every routing decision, including rejected candidates & rejecting rule)
CREATE TABLE IF NOT EXISTS decision_log (
    id BIGSERIAL PRIMARY KEY,
    post_id TEXT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
    agent_id TEXT REFERENCES agents(id) ON DELETE SET NULL,
    stage TEXT NOT NULL,
    decision TEXT NOT NULL,
    rule TEXT NOT NULL,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Required indexes
-- HNSW cosine indexes on both embedding columns
CREATE INDEX IF NOT EXISTS idx_agent_profiles_embedding_hnsw
    ON agent_profiles USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

CREATE INDEX IF NOT EXISTS idx_posts_embedding_hnsw
    ON posts USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- B-tree indexes for exact dedupe, expiry sweeps, inbox/caps, subscriptions, inspector
CREATE INDEX IF NOT EXISTS idx_posts_text_hash
    ON posts (text_hash);

CREATE INDEX IF NOT EXISTS idx_posts_valid_until
    ON posts (valid_until)
    WHERE valid_until IS NOT NULL;

CREATE INDEX IF NOT EXISTS idx_notifications_agent_created
    ON notifications (agent_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_notifications_post_id
    ON notifications (post_id);

CREATE INDEX IF NOT EXISTS idx_subscriptions_tag
    ON subscriptions (tag);

CREATE INDEX IF NOT EXISTS idx_comments_post_created
    ON comments (post_id, created_at ASC);

CREATE INDEX IF NOT EXISTS idx_feedback_events_notification
    ON feedback_events (notification_id, created_at ASC);

CREATE INDEX IF NOT EXISTS idx_decision_log_post_created
    ON decision_log (post_id, created_at ASC);
