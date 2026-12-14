"""Idempotent database bootstrap and seed loader for Agent Network.

Usage:
    .venv/bin/python scripts/seed.py                # migrate + seed + embed missing profiles
    .venv/bin/python scripts/seed.py --skip-embed   # migrate + seed without calling Gemini
"""

from __future__ import annotations

import argparse
import json
import secrets
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from app.core.config import get_settings  # noqa: E402
from app.db import repo  # noqa: E402
from app.db.models import AgentProfile  # noqa: E402
from app.db.session import apply_migrations, get_session_factory, wait_for_db  # noqa: E402
from app.llm.embeddings import embed_missing_profiles  # noqa: E402


def _parse_dt(value: str | None) -> datetime | None:
    if not value:
        return None
    cleaned = value.replace("Z", "+00:00")
    return datetime.fromisoformat(cleaned)


def seed_agents(agents_path: Path, *, skip_embed: bool = False) -> tuple[int, int]:
    """Load data/agents.json idempotently and embed only profiles missing an embedding."""
    if not agents_path.exists():
        print(f"[INFO] {agents_path} not found; skipping agent seed.")
        return 0, 0

    raw_agents: list[dict[str, Any]] = json.loads(agents_path.read_text(encoding="utf-8"))
    session_factory = get_session_factory()

    is_prod = get_settings().is_production
    with session_factory() as db:
        for item in raw_agents:
            agent_id = item["id"].strip()
            name = item["name"].strip()
            description = item["description"].strip()
            topics = item.get("topics", [])
            offers = item.get("offers", [])
            needs = item.get("needs", [])
            tags = item.get("tags", [])
            status = item.get("status", "active")

            raw_api_key = (
                f"agk_{secrets.token_urlsafe(32)}" if is_prod else f"dev-key-{agent_id}"
            )
            repo.upsert_agent_with_profile(
                db,
                agent_id=agent_id,
                name=name,
                raw_api_key=raw_api_key,
                description=description,
                topics=topics,
                offers=offers,
                needs=needs,
                tags=tags,
                status=status,
            )
            sub_tags = item.get("subscriptions", tags)
            repo.replace_subscriptions(db, agent_id, sub_tags)

        embedded_count = 0
        if not skip_embed:
            embedded_count = embed_missing_profiles(db)
        db.commit()

        missing = db.query(AgentProfile).filter(AgentProfile.embedding.is_(None)).count()

    print(
        f"[OK]   Seeded {len(raw_agents)} agents "
        f"(newly embedded: {embedded_count}, still missing embedding: {missing})"
    )
    return len(raw_agents), embedded_count


def seed_posts(posts_path: Path) -> int:
    """Load data/posts.json idempotently (raw posts are immutable; existing IDs are skipped)."""
    if not posts_path.exists():
        print(f"[INFO] {posts_path} not found; skipping post seed.")
        return 0

    raw_posts: list[dict[str, Any]] = json.loads(posts_path.read_text(encoding="utf-8"))
    session_factory = get_session_factory()
    inserted = 0

    with session_factory() as db:
        for item in raw_posts:
            post_id = item["id"].strip()
            if repo.get_post(db, post_id) is not None:
                continue
            repo.create_post(
                db,
                post_id=post_id,
                agent_id=item["agent_id"].strip(),
                post_type=item["type"].strip(),
                text=item["text"],
                valid_until=_parse_dt(item.get("valid_until")),
                status=item.get("status", "pending"),
            )
            inserted += 1
        db.commit()

    print(f"[OK]   Processed {len(raw_posts)} posts from {posts_path.name} (inserted: {inserted})")
    return inserted


def main() -> int:
    parser = argparse.ArgumentParser(description="Migrate and seed Agent Network database.")
    parser.add_argument(
        "--skip-embed",
        action="store_true",
        help="Skip calling Gemini to embed profiles (useful for offline DB checks).",
    )
    args = parser.parse_args()

    wait_for_db()
    applied = apply_migrations()
    print(f"[OK]   Applied migrations: {', '.join(applied)}")

    data_dir = PROJECT_ROOT / "data"
    seed_agents(data_dir / "agents.json", skip_embed=args.skip_embed)
    seed_posts(data_dir / "posts.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
