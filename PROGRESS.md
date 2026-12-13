# Progress Log

## Task 1 — Label Review Tool & Eval Label-Status Wording
- Added interactive resumable CLI [scripts/review_labels.py](scripts/review_labels.py) and `make review-labels` target supporting Enter (keep), `f` (flip), `e` (edit why), `s` (skip), and `q` (save & quit) with atomic save after every row to `data/eval.reviewed.csv` (`human_reviewed` column).
- Updated [scripts/eval.py](scripts/eval.py) to auto-select `data/eval.reviewed.csv` when present and record `human_reviewed` and `all_reviewed` inside `data/eval_latest.json`.
- Updated [frontend/src/pages/Eval.tsx](frontend/src/pages/Eval.tsx) and [scripts/demo.py](scripts/demo.py) to derive `"N of 160 labels human-reviewed"` and use `"hand-labeled"` only when all rows are human-reviewed (otherwise `"draft labels"`), removing all hardcoded `"hand-labeled"` text.
- Did not review or modify any rows in `data/eval.csv` or create `data/eval.reviewed.csv`; verified tool behavior in isolated `tmp_path` unit tests in [tests/test_eval_metrics.py](tests/test_eval_metrics.py).

## Task 2 — Held-Out Blind Labeling & Frozen-Pipeline Evaluation
- Added [scripts/create_heldout.py](scripts/create_heldout.py) and `make heldout` for blind, append-only held-out post creation and labeling (`data/heldout_posts.json` and `data/heldout_eval.csv`) without showing any LLM scores or suggestions.
- Added [scripts/eval_heldout.py](scripts/eval_heldout.py) and `make eval-heldout` to evaluate the frozen `config.yaml` pipeline (no tuning, no mutation of real DB tables) and write separate metrics + `git_commit` + judge/prompt versions to `data/heldout_latest.json`.
- Added `GET /eval/heldout` in [app/api/metrics.py](app/api/metrics.py) and the separate **"Held-out (not used for tuning)"** card on [frontend/src/pages/Eval.tsx](frontend/src/pages/Eval.tsx) (showing `"not run yet"` until `make eval-heldout` is run).
- Added unit tests in [tests/test_heldout.py](tests/test_heldout.py).
