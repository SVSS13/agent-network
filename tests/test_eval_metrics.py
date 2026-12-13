from __future__ import annotations

from scripts.eval import _compute_metrics, _pick_best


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
