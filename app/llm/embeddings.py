from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.vectors import l2_normalize
from app.db import repo
from app.db.models import Agent, AgentProfile
from app.llm.base import LLMClient
from app.llm.gemini import get_llm_client


def embed_texts(texts: list[str], *, llm: LLMClient | None = None) -> list[list[float]]:
    """Batch-embed texts via the configured LLM adapter and guarantee L2 normalization."""
    if not texts:
        return []
    client = llm or get_llm_client()
    dim = get_settings().embed_dim
    raw_vecs = client.embed(texts)
    return [l2_normalize(v, expected_dim=dim) for v in raw_vecs]


def embed_single_text(text: str, *, llm: LLMClient | None = None) -> list[float]:
    return embed_texts([text], llm=llm)[0]


def embed_missing_profiles(db: Session, *, llm: LLMClient | None = None) -> int:
    """Embed ONLY profiles with embedding IS NULL (Cost Rule #5: embed once per profile text)."""
    rows = db.execute(
        select(Agent, AgentProfile)
        .join(AgentProfile, Agent.id == AgentProfile.agent_id)
        .where(AgentProfile.embedding.is_(None))
        .order_by(Agent.id.asc())
    ).all()
    if not rows:
        return 0

    dim = get_settings().embed_dim
    agent_ids: list[str] = []
    texts: list[str] = []
    for agent, profile in rows:
        agent_ids.append(agent.id)
        texts.append(
            repo.canonical_profile_text(
                name=agent.name,
                description=profile.description,
                topics=profile.topics,
                offers=profile.offers,
                needs=profile.needs,
                tags=profile.tags,
            )
        )

    vectors = embed_texts(texts, llm=llm)
    for aid, vec in zip(agent_ids, vectors, strict=True):
        repo.set_profile_embedding(db, aid, vec, expected_dim=dim)
    db.flush()
    return len(agent_ids)
