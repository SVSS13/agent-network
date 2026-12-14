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

## Task 3 — pgvector HNSW Retrieval Scale Benchmark
- Added [scripts/bench_retrieval.py](scripts/bench_retrieval.py) and `make bench` running against a session-local `TEMPORARY` table (`_bench_vectors`, dropped in `finally`, never touching real agent tables).
- Benchmarked 768-d L2-normalized synthetic vectors (`m=16, ef_construction=64`, 200 top-20 queries/size, zero LLM calls) and saved results to [data/bench_latest.json](data/bench_latest.json):
  - `N=1,000`: index build `0.34s`, p50 `0.731ms`, p95 `0.969ms`
  - `N=5,000`: index build `2.90s`, p50 `3.211ms`, p95 `4.006ms`
  - `N=20,000`: index build `36.17s`, p50 `4.633ms`, p95 `5.869ms`
- Explicitly documented in script output, JSON report, and [README.md](README.md) that synthetic vectors measure latency only, not retrieval recall.

## Task 4 — Cleanups (VITE_ADMIN_KEY, Cost Alignment, README Setup Verification)
- Verified zero `VITE_ADMIN_KEY` references remain in `frontend/`, `frontend/.env.example`, or [README.md](README.md); added a non-printing deprecation warning in [scripts/check_env.py](scripts/check_env.py) if `VITE_ADMIN_KEY` is still present in local `frontend/.env` (without reading/printing any secret values or modifying real `.env` files).
- Aligned cost-per-post denominators across [scripts/eval.py](scripts/eval.py) and [app/api/metrics.py](app/api/metrics.py) (both average shadow LLM judge cost over evaluated/processed posts using identical `config.yaml` unit prices) and added explicit one-line explanations on [frontend/src/pages/Metrics.tsx](frontend/src/pages/Metrics.tsx) and [frontend/src/pages/Eval.tsx](frontend/src/pages/Eval.tsx) clarifying why full-funnel live routing (~20–25 retrieved candidates/post) costs more per post than offline eval (8 labeled candidates/post).
- Audited and updated [README.md](README.md) setup order (`make setup` before `make check-env`), all `Makefile` targets (`review-labels`, `heldout`, `eval-heldout`, `bench`), env files, and Docker/API/web ports (`5432`, `6379`, `8000`, `5173`).

## Task 5 — Known Limitations Documentation
- Added a plain-language **Known Limitations** section to [README.md](README.md) and created a standalone copy at [docs/KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md) covering pull-based polling vs webhooks, lack of agent identity verification, in-sample 20-post eval caveat vs held-out, retrieval-latency-only scale benchmark, and simulated vs real external agents.

## Task 6 — Final Verification
- `make test`: **58 passed** (0 failures, 0 skipped).
- `npm --prefix frontend run build`: **0 errors** (TypeScript + Vite production build).
- Headless Chromium check across all 7 live pages (`/inspector`, `/feed`, `/compose`, `/agents`, `/inbox`, `/metrics`, `/eval`): **0 console errors** on every page, confirmed `"0 of 160 labels human-reviewed (draft labels)"` with zero `"hand-labeled"` occurrences while unreviewed, and confirmed `"Held-out (not used for tuning)"` shows `"not run yet"`.
- Verified neither `.env` nor `frontend/.env` was staged or committed; did not run `git push`.

## Fresh-Clone Fix — Task 1 (Postgres TCP Healthcheck)
- Updated `docker-compose.yml` Postgres healthcheck to `pg_isready -h 127.0.0.1 -U ${POSTGRES_USER:-agentnet} -d ${POSTGRES_DB:-agentnet}` so it probes TCP and cannot report healthy during the Unix-socket-only init phase; kept the Redis healthcheck unchanged.

## Fresh-Clone Fix — Task 2 (`make up` Health Wait Loop)
- Updated `Makefile` `up` target to run `$(COMPOSE) up -d` and poll both `agentnet-postgres` and `agentnet-redis` health status for up to 90s (compatible with both `docker compose` and `docker-compose`), printing a clear timeout error with service statuses if 90s elapses.

## Fresh-Clone Fix — Task 3 (`wait_for_db()` with Retry & Backoff)
- Added `wait_for_db()` (exponential backoff up to 60s, prints `"Waiting for Postgres..."` without ever exposing connection URLs/credentials) and `reset_db_caches()` to [app/db/session.py](app/db/session.py).
- Wired `wait_for_db()` into `apply_migrations()`, [scripts/seed.py](scripts/seed.py), [app/main.py](app/main.py) FastAPI lifespan startup, and [app/workers/fanout.py](app/workers/fanout.py) standalone worker startup.

## Fresh-Clone Fix — Task 4 (`wait_for_db()` Unit Test Without Docker)
- Added [tests/test_db_wait.py](tests/test_db_wait.py) proving `wait_for_db()` retries with exponential backoff against a closed local TCP port, prints `"Waiting for Postgres..."` without leaking credentials/URL/port, raises `TimeoutError` at timeout, and recovers cleanly after transient connection failures.

## Fresh-Clone Fix — Task 5 (Isolated `<POSTGRES_DB>_test` & Redis `/1` Test Environment)
- Added [tests/conftest.py](tests/conftest.py) to redirect `DATABASE_URL` to `<POSTGRES_DB>_test` and `REDIS_URL` to DB `/1` before test collection, clear `get_settings()` and SQLAlchemy caches, auto-create `<POSTGRES_DB>_test` with `CREATE EXTENSION IF NOT EXISTS vector`, apply migrations, truncate all test tables at session start, and flush only Redis `/1`.
- Updated [app/main.py](app/main.py) so `SecurityHeadersMiddleware` and `/health` read `get_settings()` dynamically rather than holding a stale module-level snapshot.

## Fresh-Clone Fix — Task 6 (Recorded Embeddings & `post_01` Judge Fixtures + Offline Stubs)
- Recorded real L2-normalized 768-d embeddings for all 40 profiles and 50 posts into [tests/fixtures/embeddings.npz](tests/fixtures/embeddings.npz) + [tests/fixtures/embeddings_index.json](tests/fixtures/embeddings_index.json) (vectors only, zero secrets) and recorded real `post_01` judge decisions into [tests/fixtures/post_01_judge.json](tests/fixtures/post_01_judge.json).
- Added `StubEmbedder` and `StubLLM` in [tests/fixtures/stubs.py](tests/fixtures/stubs.py) and wired [tests/conftest.py](tests/conftest.py) to seed `<POSTGRES_DB>_test` with all 40 agents, 50 posts, recorded embeddings, and deterministically routed `post_01` (PhonePe & HDFC Bank notified; Bajaj Auto rejected at retrieval) with zero Gemini calls.

## Fresh-Clone Fix — Task 7 (`@pytest.mark.live` & `make test-live`)
- Registered the `live` marker and configured `addopts = -m "not live"` in [pytest.ini](pytest.ini) so live Gemini tests are skipped by default during `make test`.
- Added `make test-live` (`pytest -m live`) in [Makefile](Makefile) and tagged `test_live_gemini_embed_and_judge_smoke` in [tests/test_llm_adapter.py](tests/test_llm_adapter.py) with `@pytest.mark.live`.

## Fresh-Clone Fix — Task 8 (Hermetic Fixture-Backed Tests & Empty Dev DB Proof)
- Exposed `seeded_test_db` fixture in [tests/conftest.py](tests/conftest.py) and updated the 4 previously dev-DB-dependent tests in [tests/test_api_and_worker.py](tests/test_api_and_worker.py) and [tests/test_security.py](tests/test_security.py) to use it explicitly (asserting PhonePe & HDFC Bank accepted and Bajaj Auto rejected with `outside_ann_top_k`).
- Proved hermetic isolation by running `make test` with `DATABASE_URL` and `POSTGRES_DB` pointed at a nonexistent dev database (`nonexistent_empty_dev_probe`): **60 passed, 1 deselected** (`live`), dev DB was never created/touched, and the temporary probe test DB was cleaned up afterward.

## Fresh-Clone Fix — Task C (README & Project Docs Alignment)
- Updated [README.md](README.md) and [PROJECT_DOCUMENT.md](PROJECT_DOCUMENT.md) setup order to `make setup && make check-env && make up && make seed && make test`, marked `.venv/bin/python scripts/route_post.py post_01` as optional (uses live Gemini quota), added `make test-live`, and updated all test counts to **60 offline tests** (+ 1 opt-in live test).

## Final Wrap-Up — Task 1 (Rebuild Dev Database — STOPPED)
- Checked `docker ps` compose project labels and found `agentnet-postgres` and `agentnet-redis` are currently owned by leftover compose project `an-test` (`/tmp/an-test`) rather than `agent-network`.
- Stopped Task 1 immediately per instructions without touching containers, volumes, or dev DB.

## Final Wrap-Up — Task 2 (Docs Alignment)
- Verified real test count via `make test`: **60 offline tests (+1 opt-in live test via `make test-live`)** (`61` collected, `60 passed, 1 deselected`).
- Updated [README.md](README.md) and [PROJECT_DOCUMENT.md](PROJECT_DOCUMENT.md) with: exact test counts everywhere, measured warm-cache setup-time wording (`28.8 s`), explicit `"in-sample, on 160 draft labels"` + `"not run yet"` held-out caveats beside every F1/precision/recall figure (zero `"hand-labeled"` occurrences), and the **Interviewer Quick Start** section in [README.md](README.md).
- Confirmed **Known Limitations** in [README.md](README.md) and [docs/KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md) are present and consistent.

## Final Wrap-Up — Task 3 (Word Document Update Sheet)
- Created [docs/WORD_DOC_UPDATES.md](docs/WORD_DOC_UPDATES.md) with section-by-section exact copy-paste blocks covering the 60-test count, warm-cache setup-time sentence (`28.8 s`), eval caveat & `0 of 160` draft review status from `data/eval_latest.json`, held-out status (`not run yet`), retrieval latency benchmark table from `data/bench_latest.json` (marked synthetic vectors, latency only, not recall), and the full Known Limitations text.

## Final Wrap-Up — Task 4 (Dashboard Demo Script)
- Created [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md): a concise 2–3 minute screen-recording script with exact click paths and 1–2 sentence voiceover notes covering Admin Sign In, Compose (Swiggy Diwali), Routing Inspector funnel, "Why not Bajaj Auto?", prompt-injection test in Compose + Inspector, Feed comments, Metrics, and Eval page with caveats.

## Final Wrap-Up — Task 5 (Final Hygiene, Secret Scan, Tests & Build)
- Confirmed `git status --short` clean, `0` `.env` files in `git ls-files`, `0` hits for `GEMINI_API_KEY` / `POSTGRES_PASSWORD` / `ADMIN_API_KEY` across all tracked files and `git log --all -S`, and `0` hits for `git grep -I -l AIza`.
- Verified `make test`: **60 passed, 1 deselected** (`1.71s`) and `npm --prefix frontend run build`: **0 errors** (`277ms`).

## Local Dev Auto-Session Fix (Zero-Friction for Local Evaluators, Locked Down in Prod)
- Added loopback-only `POST /auth/dev-login` (gated strictly to direct localhost + `APP_ENV=dev`, rejecting `X-Forwarded-For`, missing `X-Requested-With: AgentNetwork`, and any non-dev `APP_ENV` with `403`) in [app/api/auth.py](app/api/auth.py), minting the exact same `HttpOnly`, `SameSite=Lax`, AES-256-GCM encrypted session cookie.
- Wired automatic dev session minting on mount in [frontend/src/components/Layout.tsx](frontend/src/components/Layout.tsx) (respecting manual sign-out and offering a "Local Dev Sign In" button when signed out) so local users and interviewers never hit 401 errors or need to copy `ADMIN_API_KEY`, with zero secrets in browser JS or `localStorage`.
- Added security test `test_dev_login_loopback_only_and_blocked_in_production` in [tests/test_security.py](tests/test_security.py) (**61 passed, 1 deselected**) and updated docs (`README.md`, `PROJECT_DOCUMENT.md`, `docs/WORD_DOC_UPDATES.md`).

## Final Wrap-Up — Task 1 (Dev Database Rebuilt & All Pending Posts Routed — PASS)
- Confirmed `an-test` containers were gone and started `agentnet-postgres` + `agentnet-redis` strictly under compose project `agent-network` via `make up` (both `healthy`).
- Verified `make seed` (40/40 agents embedded, 50 seeded posts + 1 user post = 51 posts) and canonical `post_01` funnel (`40 -> 25 -> 25 -> 7`: PhonePe & HDFC Bank notified; `bajaj_auto` rejected with `outside_ann_top_k`).
- Completed `make route-all` (`routed=28, skipped=6, failed=0`; simulated agents: `commented=40, ignored=56, reported=8`).
- Final dev DB totals: **51 posts** (`routed: 42, expired: 3, duplicate: 2, flagged: 4, pending: 0`), **293 notifications**, **62 comments**, feedback (`delivered: 130, commented: 62, ignored: 57, reported: 10, opened: 5`), and `GET /health` returned `postgres: ok, redis: ok, worker: running`.

## Hosted Public Demo Support (`DEMO_MODE` & Cross-Domain `SameSite=None`)
- Added opt-in `DEMO_MODE=false` (default) and `COOKIE_SAMESITE` (defaults to `none` with `Secure=True` in `APP_ENV=prod` for cross-domain HTTPS frontends, `lax` in `dev`) in [app/core/config.py](app/core/config.py) and [.env.example](.env.example).
- Updated [app/api/auth.py](app/api/auth.py) and [app/core/auth.py](app/core/auth.py) so hosted public demo deployments with `DEMO_MODE=true` work seamlessly across cross-domain frontends and strict third-party-cookie browsers (Brave/Safari) via CORS-protected `X-Requested-With: AgentNetwork`, while default `DEMO_MODE=false` stays locked down in `APP_ENV=prod`.
- Extended `test_dev_login_loopback_only_and_blocked_in_production` in [tests/test_security.py](tests/test_security.py) (**61 passed, 1 deselected**).
