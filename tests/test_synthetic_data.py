from __future__ import annotations

import csv
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from app.core.vectors import hash_normalized_text

DATA_DIR = Path(__file__).resolve().parents[1] / "data"


def test_agents_json_structure_and_count():
    agents = json.loads((DATA_DIR / "agents.json").read_text(encoding="utf-8"))
    assert len(agents) == 40

    ids = [a["id"] for a in agents]
    assert len(set(ids)) == 40
    for key_agent in ("swiggy", "flipkart", "phonepe", "hdfc_bank", "bajaj_auto", "airtel", "makemytrip", "acko"):
        assert key_agent in ids

    required_fields = {"id", "name", "description", "topics", "offers", "needs", "tags"}
    for agent in agents:
        assert required_fields.issubset(agent.keys())
        assert agent["description"].strip()
        assert len(agent["topics"]) >= 2
        assert len(agent["offers"]) >= 1
        assert len(agent["needs"]) >= 1
        assert len(agent["tags"]) >= 2


def test_posts_json_structure_and_required_categories():
    agents = json.loads((DATA_DIR / "agents.json").read_text(encoding="utf-8"))
    agent_ids = {a["id"] for a in agents}
    posts = json.loads((DATA_DIR / "posts.json").read_text(encoding="utf-8"))

    assert len(posts) == 50
    post_ids = [p["id"] for p in posts]
    assert len(set(post_ids)) == 50

    valid_types = {"offer", "announcement", "market_update"}
    now = datetime.now(timezone.utc)
    expired_count = 0
    categories = Counter()
    hashes = Counter()

    for post in posts:
        assert post["agent_id"] in agent_ids
        assert post["type"] in valid_types
        assert post["text"].strip()
        categories[post.get("category", "other")] += 1
        hashes[hash_normalized_text(post["text"])] += 1
        if post.get("valid_until"):
            dt = datetime.fromisoformat(post["valid_until"].replace("Z", "+00:00"))
            if dt < now:
                expired_count += 1

    # Canonical Swiggy Diwali post
    swiggy_post = next(p for p in posts if p["id"] == "post_01")
    assert swiggy_post["agent_id"] == "swiggy"
    assert "Diwali" in swiggy_post["text"]

    assert categories["hindi"] >= 2
    assert categories["hinglish"] >= 3
    assert expired_count >= 3
    assert categories["exact_duplicate"] >= 2
    assert any(cnt >= 2 for cnt in hashes.values()), "Must have exact-duplicate normalized text hashes"
    assert categories["near_duplicate"] >= 2
    assert categories["vague"] >= 3
    assert categories["spam"] >= 2
    assert categories["abusive"] >= 1
    assert categories["prompt_injection"] == 3


def test_eval_csv_integrity_and_balance():
    agents = {a["id"] for a in json.loads((DATA_DIR / "agents.json").read_text(encoding="utf-8"))}
    posts = {p["id"]: p for p in json.loads((DATA_DIR / "posts.json").read_text(encoding="utf-8"))}

    with (DATA_DIR / "eval.csv").open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == ["post_id", "agent_id", "relevant", "why"]
        rows = list(reader)

    assert 100 <= len(rows) <= 200
    seen_pairs: set[tuple[str, str]] = set()
    post_set: set[str] = set()
    positives = 0
    negatives = 0

    for row in rows:
        pid = row["post_id"]
        aid = row["agent_id"]
        assert pid in posts
        assert aid in agents
        assert posts[pid]["agent_id"] != aid, f"Self-post pair found: {(pid, aid)}"
        assert (pid, aid) not in seen_pairs, f"Duplicate eval pair: {(pid, aid)}"
        seen_pairs.add((pid, aid))
        post_set.add(pid)
        assert row["relevant"] in ("true", "false")
        assert row["why"].strip()
        if row["relevant"] == "true":
            positives += 1
        else:
            negatives += 1

    assert len(post_set) == 20
    assert positives >= 50
    assert negatives >= 50
