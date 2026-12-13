"""Interactive blind labeling tool for building a held-out evaluation set.

Prompts the user for a new post (posting agent, type, text), then displays
every other registered agent one at a time (name, description, offers, needs)
and asks y/n for whether that agent should be notified. Never displays any LLM
score, embedding similarity, or suggestion so human labels remain unanchored.

Appends completed posts to data/heldout_posts.json and labels to
data/heldout_eval.csv without overwriting prior entries.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_AGENTS_JSON = PROJECT_ROOT / "data" / "agents.json"
DEFAULT_POSTS_JSON = PROJECT_ROOT / "data" / "heldout_posts.json"
DEFAULT_EVAL_CSV = PROJECT_ROOT / "data" / "heldout_eval.csv"

VALID_POST_TYPES = ("offer", "announcement", "market_update")
HELDOUT_CSV_FIELDS = ["post_id", "agent_id", "relevant", "labeled_at"]


def _format_list(items: list[str] | None) -> str:
    if not items:
        return "(none)"
    return "; ".join(items)


def _next_post_id(existing_posts: list[dict[str, Any]]) -> str:
    max_num = 0
    for post in existing_posts:
        pid = str(post.get("id", ""))
        if pid.startswith("heldout_"):
            suffix = pid[len("heldout_") :]
            if suffix.isdigit():
                max_num = max(max_num, int(suffix))
    return f"heldout_{max_num + 1:02d}"


def _load_heldout_posts(posts_json: Path) -> list[dict[str, Any]]:
    if not posts_json.exists():
        return []
    raw = posts_json.read_text(encoding="utf-8").strip()
    if not raw:
        return []
    return list(json.loads(raw))


def _save_heldout_posts(posts_json: Path, posts: list[dict[str, Any]]) -> None:
    posts_json.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = posts_json.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(posts, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, posts_json)


def _append_heldout_labels(eval_csv: Path, rows: list[dict[str, str]]) -> None:
    eval_csv.parent.mkdir(parents=True, exist_ok=True)
    needs_header = (not eval_csv.exists()) or eval_csv.stat().st_size == 0
    with eval_csv.open("a", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=HELDOUT_CSV_FIELDS)
        if needs_header:
            writer.writeheader()
        for row in rows:
            writer.writerow({k: row[k] for k in HELDOUT_CSV_FIELDS})


def run_heldout_creator(
    *,
    agents_json: Path = DEFAULT_AGENTS_JSON,
    posts_json: Path = DEFAULT_POSTS_JSON,
    eval_csv: Path = DEFAULT_EVAL_CSV,
    input_fn: Callable[[str], str] = input,
    print_fn: Callable[[str], None] = print,
) -> dict[str, Any] | None:
    """Create and blind-label one new held-out post, appending to disk."""
    agents: list[dict[str, Any]] = sorted(
        json.loads(agents_json.read_text(encoding="utf-8")),
        key=lambda a: a["id"],
    )
    agents_by_id = {a["id"]: a for a in agents}

    print_fn("Available posting agents:")
    for idx, agent in enumerate(agents, start=1):
        print_fn(f"  {idx:2d}. {agent['id']:<18s} ({agent['name']})")

    posting_agent: dict[str, Any] | None = None
    while posting_agent is None:
        raw = input_fn("\nChoose posting agent (ID or number, or 'q' to cancel): ").strip()
        if raw.lower() == "q":
            print_fn("Cancelled. Nothing saved.")
            return None
        if raw.isdigit():
            idx_num = int(raw)
            if 1 <= idx_num <= len(agents):
                posting_agent = agents[idx_num - 1]
                break
        if raw in agents_by_id:
            posting_agent = agents_by_id[raw]
            break
        print_fn(f"Unknown agent {raw!r}. Enter a valid agent ID or number 1-{len(agents)}.")

    post_type = ""
    while post_type not in VALID_POST_TYPES:
        raw_t = input_fn(
            f"Post type [{' / '.join(VALID_POST_TYPES)}] (default: offer): "
        ).strip().lower()
        if raw_t == "":
            post_type = "offer"
        elif raw_t in VALID_POST_TYPES:
            post_type = raw_t
        else:
            print_fn(f"Invalid type {raw_t!r}. Choose one of: {', '.join(VALID_POST_TYPES)}.")

    post_text = ""
    while not post_text:
        post_text = input_fn("Post text: ").strip()
        if not post_text:
            print_fn("Post text cannot be empty.")

    existing_posts = _load_heldout_posts(posts_json)
    post_id = _next_post_id(existing_posts)
    created_at = datetime.now(timezone.utc).isoformat()

    candidates = [a for a in agents if a["id"] != posting_agent["id"]]
    print_fn(
        f"\nBlind labeling for {post_id} by {posting_agent['name']} (@{posting_agent['id']}) "
        f"[{post_type}]:\n  \"{post_text}\"\n"
        f"Reviewing {len(candidates)} candidate agents (no model scores or suggestions shown)."
    )

    label_rows: list[dict[str, str]] = []
    for idx, cand in enumerate(candidates, start=1):
        print_fn("\n" + "-" * 74)
        print_fn(f"[{idx}/{len(candidates)}] {cand['name']} (@{cand['id']})")
        print_fn(f"  description : {cand.get('description', '(none)')}")
        print_fn(f"  offers      : {_format_list(cand.get('offers'))}")
        print_fn(f"  needs       : {_format_list(cand.get('needs'))}")

        while True:
            try:
                ans = input_fn("Should be notified? [y/n/q]: ").strip().lower()
            except (EOFError, KeyboardInterrupt):
                ans = "q"

            if ans in ("y", "yes"):
                label_rows.append(
                    {
                        "post_id": post_id,
                        "agent_id": cand["id"],
                        "relevant": "true",
                        "labeled_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
                break
            if ans in ("n", "no"):
                label_rows.append(
                    {
                        "post_id": post_id,
                        "agent_id": cand["id"],
                        "relevant": "false",
                        "labeled_at": datetime.now(timezone.utc).isoformat(),
                    }
                )
                break
            if ans == "q":
                print_fn("\nAborted before completing all agents. Nothing appended.")
                return None
            print_fn("Enter 'y', 'n', or 'q' to abort.")

    new_post = {
        "id": post_id,
        "agent_id": posting_agent["id"],
        "type": post_type,
        "text": post_text,
        "created_at": created_at,
    }
    existing_posts.append(new_post)
    _save_heldout_posts(posts_json, existing_posts)
    _append_heldout_labels(eval_csv, label_rows)

    positives = sum(1 for r in label_rows if r["relevant"] == "true")
    print_fn(
        f"\nSaved {post_id} -> {posts_json} and appended {len(label_rows)} labels "
        f"({positives} positive / {len(label_rows) - positives} negative) -> {eval_csv}."
    )
    return {
        "post": new_post,
        "pairs": len(label_rows),
        "positives": positives,
        "negatives": len(label_rows) - positives,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Interactively add and blind-label a new held-out post."
    )
    parser.add_argument("--agents", type=Path, default=DEFAULT_AGENTS_JSON)
    parser.add_argument("--posts-out", type=Path, default=DEFAULT_POSTS_JSON)
    parser.add_argument("--eval-out", type=Path, default=DEFAULT_EVAL_CSV)
    args = parser.parse_args()
    run_heldout_creator(
        agents_json=args.agents,
        posts_json=args.posts_out,
        eval_csv=args.eval_out,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
