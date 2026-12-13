from __future__ import annotations

import csv
import json
from pathlib import Path

from scripts.eval import (
    _compute_metrics,
    _pick_best,
    resolve_default_eval_csv,
    summarize_review_coverage,
)
from scripts.review_labels import load_review_rows, run_review_session


def test_compute_metrics_and_ungrounded_veto():
    pairs = [
        {"relevant": True, "final_score": 0.80, "ungrounded": False},
        {"relevant": True, "final_score": 0.70, "ungrounded": True},  # vetoed -> FN
        {"relevant": False, "final_score": 0.75, "ungrounded": False},  # FP
        {"relevant": False, "final_score": 0.20, "ungrounded": False},  # TN
    ]
    res = _compute_metrics(pairs, "final_score", 0.65, respect_ungrounded=True)
    assert (res["tp"], res["fp"], res["tn"], res["fn"]) == (1, 1, 1, 1)
    assert res["precision"] == 0.5
    assert res["recall"] == 0.5
    assert res["f1"] == 0.5
    assert res["mcc"] == 0.0


def test_pick_best_selects_safe_conservative_threshold_on_plateau():
    rows = [
        {"threshold": 0.40, "f1": 0.975, "precision": 0.987, "recall": 0.963},
        {"threshold": 0.50, "f1": 0.975, "precision": 0.987, "recall": 0.963},
        {"threshold": 0.60, "f1": 0.975, "precision": 0.987, "recall": 0.963},
        {"threshold": 0.65, "f1": 0.975, "precision": 0.987, "recall": 0.963},
        {"threshold": 0.70, "f1": 0.975, "precision": 0.987, "recall": 0.963},
        {"threshold": 0.75, "f1": 0.615, "precision": 1.000, "recall": 0.444},
    ]
    best = _pick_best(rows)
    assert best["threshold"] == 0.65


def test_review_labels_keep_flip_edit_skip_and_resume(tmp_path: Path):
    src_csv = tmp_path / "eval.csv"
    out_csv = tmp_path / "eval.reviewed.csv"
    posts_json = tmp_path / "posts.json"
    agents_json = tmp_path / "agents.json"

    posts_json.write_text(
        json.dumps([{"id": "p1", "agent_id": "swiggy", "type": "offer", "text": "5% off"}]),
        encoding="utf-8",
    )
    agents_json.write_text(
        json.dumps(
            [
                {"id": "swiggy", "name": "Swiggy", "description": "Food", "offers": [], "needs": [], "tags": []},
                {"id": "phonepe", "name": "PhonePe", "description": "UPI", "offers": ["cashback"], "needs": ["food"], "tags": ["upi"]},
                {"id": "bajaj", "name": "Bajaj", "description": "Bikes", "offers": ["EV"], "needs": ["dealers"], "tags": ["ev"]},
                {"id": "hdfc", "name": "HDFC", "description": "Bank", "offers": ["cards"], "needs": ["dining"], "tags": ["cards"]},
            ]
        ),
        encoding="utf-8",
    )
    with src_csv.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["post_id", "agent_id", "relevant", "why"])
        w.writeheader()
        w.writerow({"post_id": "p1", "agent_id": "phonepe", "relevant": "true", "why": "upi tie-in"})
        w.writerow({"post_id": "p1", "agent_id": "bajaj", "relevant": "false", "why": "bikes"})
        w.writerow({"post_id": "p1", "agent_id": "hdfc", "relevant": "true", "why": "cards"})

    # Session 1: keep row 1, flip row 2 with new why, quit before row 3
    inputs_s1 = iter(["", "f", "actually fleet", "q"])
    summary1 = run_review_session(
        source_csv=src_csv,
        reviewed_csv=out_csv,
        posts_json=posts_json,
        agents_json=agents_json,
        input_fn=lambda _: next(inputs_s1),
        print_fn=lambda _: None,
    )
    assert summary1["human_reviewed"] == 2
    assert summary1["session_flipped"] == 1

    # Session 2 resumes at row 3, edits why
    inputs_s2 = iter(["e", "dining cards"])
    summary2 = run_review_session(
        source_csv=src_csv,
        reviewed_csv=out_csv,
        posts_json=posts_json,
        agents_json=agents_json,
        input_fn=lambda _: next(inputs_s2),
        print_fn=lambda _: None,
    )
    assert summary2["human_reviewed"] == 3

    rows = load_review_rows(src_csv, out_csv)
    assert rows[0]["relevant"] == "true" and rows[0]["human_reviewed"] == "true"
    assert rows[1]["relevant"] == "true" and rows[1]["why"] == "actually fleet"
    assert rows[2]["why"] == "dining cards" and rows[2]["human_reviewed"] == "true"

    cov = summarize_review_coverage(rows)
    assert cov == {"pairs": 3, "human_reviewed": 3, "all_reviewed": True}


def test_resolve_default_eval_csv_prefers_reviewed(tmp_path: Path):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    (data_dir / "eval.csv").write_text("post_id,agent_id,relevant,why\n", encoding="utf-8")
    assert resolve_default_eval_csv(tmp_path) == data_dir / "eval.csv"

    (data_dir / "eval.reviewed.csv").write_text(
        "post_id,agent_id,relevant,why,human_reviewed\n", encoding="utf-8"
    )
    assert resolve_default_eval_csv(tmp_path) == data_dir / "eval.reviewed.csv"
