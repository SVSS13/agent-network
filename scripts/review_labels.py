"""Interactive CLI for human review of data/eval.csv labels.

Displays each (post, candidate agent) pair with full post text, posting agent,
candidate declared profile (description, offers, needs, tags), and current
label/rationale. Saves atomically to data/eval.reviewed.csv after every row
and resumes from the first unreviewed row on subsequent runs.

Keys:
    Enter : keep current label and rationale, mark human_reviewed=true
    f     : flip relevant (true <-> false), optional rationale update, mark reviewed
    e     : edit the "why" rationale, mark human_reviewed=true
    s     : skip for now (leave human_reviewed=false)
    q     : save and quit
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from pathlib import Path
from typing import Callable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE_CSV = PROJECT_ROOT / "data" / "eval.csv"
DEFAULT_OUTPUT_CSV = PROJECT_ROOT / "data" / "eval.reviewed.csv"
DEFAULT_POSTS_JSON = PROJECT_ROOT / "data" / "posts.json"
DEFAULT_AGENTS_JSON = PROJECT_ROOT / "data" / "agents.json"

FIELDNAMES = ["post_id", "agent_id", "relevant", "why", "human_reviewed"]


def _is_true(val: str | bool | None) -> bool:
    if isinstance(val, bool):
        return val
    return str(val or "").strip().lower() == "true"


def load_review_rows(source_csv: Path, reviewed_csv: Path) -> list[dict[str, str]]:
    """Load source rows merged with any existing progress in reviewed_csv."""
    with source_csv.open("r", encoding="utf-8", newline="") as fh:
        source_rows = list(csv.DictReader(fh))

    existing: dict[tuple[str, str], dict[str, str]] = {}
    if reviewed_csv.exists():
        with reviewed_csv.open("r", encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                key = (row["post_id"].strip(), row["agent_id"].strip())
                existing[key] = {
                    "post_id": key[0],
                    "agent_id": key[1],
                    "relevant": "true" if _is_true(row.get("relevant")) else "false",
                    "why": (row.get("why") or "").strip(),
                    "human_reviewed": "true" if _is_true(row.get("human_reviewed")) else "false",
                }

    merged: list[dict[str, str]] = []
    for row in source_rows:
        key = (row["post_id"].strip(), row["agent_id"].strip())
        if key in existing:
            merged.append(existing[key])
        else:
            merged.append(
                {
                    "post_id": key[0],
                    "agent_id": key[1],
                    "relevant": "true" if _is_true(row.get("relevant")) else "false",
                    "why": (row.get("why") or "").strip(),
                    "human_reviewed": "false",
                }
            )
    return merged


def save_review_rows(reviewed_csv: Path, rows: list[dict[str, str]]) -> None:
    """Atomically write all review rows to reviewed_csv."""
    reviewed_csv.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = reviewed_csv.with_suffix(".csv.tmp")
    with tmp_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=FIELDNAMES)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k, "") for k in FIELDNAMES})
    os.replace(tmp_path, reviewed_csv)


def _format_list(items: list[str] | None) -> str:
    if not items:
        return "(none)"
    return "; ".join(items)


def run_review_session(
    *,
    source_csv: Path = DEFAULT_SOURCE_CSV,
    reviewed_csv: Path = DEFAULT_OUTPUT_CSV,
    posts_json: Path = DEFAULT_POSTS_JSON,
    agents_json: Path = DEFAULT_AGENTS_JSON,
    review_all: bool = False,
    input_fn: Callable[[str], str] = input,
    print_fn: Callable[[str], None] = print,
) -> dict[str, int]:
    """Run an interactive label review session, saving after every row."""
    posts_list = json.loads(posts_json.read_text(encoding="utf-8"))
    agents_list = json.loads(agents_json.read_text(encoding="utf-8"))
    posts_by_id = {p["id"]: p for p in posts_list}
    agents_by_id = {a["id"]: a for a in agents_list}

    rows = load_review_rows(source_csv, reviewed_csv)
    save_review_rows(reviewed_csv, rows)

    total = len(rows)
    reviewed_before = sum(1 for r in rows if _is_true(r["human_reviewed"]))
    print_fn(
        f"Loaded {total} pairs ({reviewed_before}/{total} already human-reviewed). "
        f"Saving after every row -> {reviewed_csv}"
    )

    session_reviewed = 0
    session_flipped = 0
    session_skipped = 0

    for idx, row in enumerate(rows, start=1):
        if (not review_all) and _is_true(row["human_reviewed"]):
            continue

        post = posts_by_id.get(row["post_id"], {})
        poster_id = post.get("agent_id", "unknown")
        poster = agents_by_id.get(poster_id, {})
        cand = agents_by_id.get(row["agent_id"], {})
        reviewed_now = sum(1 for r in rows if _is_true(r["human_reviewed"]))

        print_fn("\n" + "-" * 78)
        print_fn(
            f"Row {idx}/{total}  |  Human-reviewed: {reviewed_now}/{total}  |  "
            f"Pair: ({row['post_id']}, {row['agent_id']})"
        )
        print_fn("-" * 78)
        print_fn(
            f"POSTING AGENT : {poster.get('name', poster_id)} (@{poster_id})  "
            f"[type: {post.get('type', 'unknown')}]"
        )
        print_fn(f"POST TEXT     : {post.get('text', '(post text not found)')}")
        print_fn("")
        print_fn(f"CANDIDATE     : {cand.get('name', row['agent_id'])} (@{row['agent_id']})")
        print_fn(f"  description : {cand.get('description', '(none)')}")
        print_fn(f"  offers      : {_format_list(cand.get('offers'))}")
        print_fn(f"  needs       : {_format_list(cand.get('needs'))}")
        print_fn(f"  tags        : {_format_list(cand.get('tags'))}")
        print_fn("")
        print_fn(f"CURRENT LABEL : relevant={row['relevant']}")
        print_fn(f"CURRENT WHY   : {row['why']}")

        while True:
            try:
                cmd = input_fn(
                    "\nAction [Enter=keep | f=flip | e=edit why | s=skip | q=save & quit]: "
                ).strip().lower()
            except (EOFError, KeyboardInterrupt):
                cmd = "q"

            if cmd == "":
                row["human_reviewed"] = "true"
                session_reviewed += 1
                save_review_rows(reviewed_csv, rows)
                break
            if cmd == "f":
                row["relevant"] = "false" if _is_true(row["relevant"]) else "true"
                try:
                    new_why = input_fn(
                        f"Flipped to relevant={row['relevant']}. New why (Enter to keep current): "
                    ).strip()
                except (EOFError, KeyboardInterrupt):
                    new_why = ""
                if new_why:
                    row["why"] = new_why
                row["human_reviewed"] = "true"
                session_reviewed += 1
                session_flipped += 1
                save_review_rows(reviewed_csv, rows)
                break
            if cmd == "e":
                try:
                    new_why = input_fn("New why (Enter to keep current): ").strip()
                except (EOFError, KeyboardInterrupt):
                    new_why = ""
                if new_why:
                    row["why"] = new_why
                row["human_reviewed"] = "true"
                session_reviewed += 1
                save_review_rows(reviewed_csv, rows)
                break
            if cmd == "s":
                session_skipped += 1
                save_review_rows(reviewed_csv, rows)
                break
            if cmd == "q":
                save_review_rows(reviewed_csv, rows)
                reviewed_final = sum(1 for r in rows if _is_true(r["human_reviewed"]))
                print_fn(
                    f"\nSaved -> {reviewed_csv} ({reviewed_final}/{total} human-reviewed; "
                    f"this session: {session_reviewed} reviewed, {session_flipped} flipped, "
                    f"{session_skipped} skipped)."
                )
                return {
                    "total": total,
                    "human_reviewed": reviewed_final,
                    "session_reviewed": session_reviewed,
                    "session_flipped": session_flipped,
                    "session_skipped": session_skipped,
                }
            print_fn("Invalid key. Use Enter, f, e, s, or q.")

    save_review_rows(reviewed_csv, rows)
    reviewed_final = sum(1 for r in rows if _is_true(r["human_reviewed"]))
    print_fn(
        f"\nReview complete. Saved -> {reviewed_csv} ({reviewed_final}/{total} human-reviewed; "
        f"this session: {session_reviewed} reviewed, {session_flipped} flipped, "
        f"{session_skipped} skipped)."
    )
    return {
        "total": total,
        "human_reviewed": reviewed_final,
        "session_reviewed": session_reviewed,
        "session_flipped": session_flipped,
        "session_skipped": session_skipped,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Interactively review data/eval.csv and save progress to data/eval.reviewed.csv."
    )
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE_CSV)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_CSV)
    parser.add_argument(
        "--all",
        action="store_true",
        help="Re-review rows that are already marked human_reviewed=true.",
    )
    args = parser.parse_args()
    run_review_session(
        source_csv=args.source,
        reviewed_csv=args.output,
        review_all=args.all,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
