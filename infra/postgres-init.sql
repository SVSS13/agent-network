-- Bootstrap pgvector extension for cosine similarity search on 768-dim embeddings.
-- Full schema is applied idempotently via app/db/migrations/001_initial_schema.sql.
CREATE EXTENSION IF NOT EXISTS vector;
