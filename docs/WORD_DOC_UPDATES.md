# Word Document Update Sheet (`Agent_Network_Project_Document.docx`)

Use the exact copy-paste blocks below to bring your hand-edited Word document in sync with the current codebase, tests, benchmark (`data/bench_latest.json`), and evaluation metadata (`data/eval_latest.json`, `data/heldout_latest.json`).

---

## 1. Test Count Update
**Where to update:**
- **Cover Page** (4-KPI strip, 4th card — currently `53 / 53 Pass`)
- **Section 11 — How to Use the Application** (`make test` comment line)
- **Section 12 — 5-Minute Interviewer Evaluation Checklist** (Row 5)

**Exact copy-paste text:**
- **Cover KPI card headline:** `61 / 61 Pass`
- **Cover KPI card subtext:** `61 offline tests (+1 opt-in live test via make test-live)`
- **Inline / checklist wording:**
```text
61 offline tests (+1 opt-in live test via `make test-live`), running against an isolated `<POSTGRES_DB>_test` database and Redis `/1` with zero Gemini API calls by default.
```

---

## 2. Setup-Time Sentence & Fresh-Clone Order
**Where to update:**
- **Section 12 — Interviewer Setup Guide (Git Clone or .zip Delivery)** (replace `"in under 3 minutes"` and update Step 3/4 command order)

**Exact copy-paste text:**
```text
Setup takes about 30 seconds on a machine with warm Docker/pip/npm caches (measured from a fresh clone: `make setup && make check-env && make up && make seed && make test` = 28.8 s); a first-time install takes longer.

If the model names in `.env.example` are not available to your key, change `JUDGE_MODEL` and `EMBED_MODEL` in `.env`. `frontend/.env` needs only `VITE_API_BASE_URL=http://localhost:8000`; admin write actions use the Admin Sign In cookie login with your own `ADMIN_API_KEY`.
```

**Updated Step 3 & Step 4 commands (Section 12):**
```bash
# 3. Install deps, check env, start Postgres+Redis (waits for TCP healthcheck), seed, and run 61 offline tests
make setup && make check-env && make up && make seed && make test

# 4. Launch API + Dashboard (route_post.py is optional and uses live Gemini quota)
# Optional: .venv/bin/python scripts/route_post.py post_01
make api   # Terminal 1 -> http://localhost:8000/health
make web   # Terminal 2 -> http://localhost:5173/inspector
```

---

## 3. Eval Caveat & Label Review Status (Read from `data/eval_latest.json`)
**Where to update:**
- **Cover Page** (1st KPI card subtext)
- **Section 02 — Problem Statement 1 Coverage** (`Relevance Quality` row)
- **Section 10 — Measured Accuracy, Cost & Why Collaboration Works** (opening paragraph, table caption, and bullets)
- **Section 12 — 5-Minute Interviewer Evaluation Checklist** (Row 5)

**Current values in `data/eval_latest.json`:**
- `pairs`: `160` (`20` posts: `81` positive / `79` negative)
- `human_reviewed`: `0` of `160` (`all_reviewed: false`)

**Exact copy-paste text (use beside every F1 / Precision / Recall figure until `all_reviewed` is `true`):**
```text
in-sample, on 160 draft labels (0 of 160 labels human-reviewed; threshold t = 0.65 was tuned on this same dataset; held-out evaluation: not run yet)
```

**Exact replacement opening paragraph for Section 10:**
```text
Evaluated in-sample, on 160 draft labels across 20 posts (81 positive, 79 negative; 0 of 160 labels human-reviewed so far in `data/eval_latest.json`), spanning all 8 verticals, Hindi/Hinglish posts, vague announcements, and prompt-injection attacks. Embeddings-Only reaches 0.824 F1 (P=0.809, R=0.840, MCC=0.649) at t=0.60, and Embeddings + LLM Judge reaches 0.975 F1 (P=0.987, R=0.963, MCC=0.950; 95% Wilson CI: P [0.93, 1.00], R [0.90, 0.99]) at t=0.65 — all in-sample, on 160 draft labels. Threshold t=0.65 was tuned on this same dataset; do not describe these labels as "hand-labeled" until all 160 rows are reviewed via `make review-labels`.
```

---

## 4. Held-Out Evaluation Status (Read from `data/heldout_latest.json`)
**Where to update:**
- **Section 10 — Measured Accuracy, Cost & Why Collaboration Works** (add a short subsection right after the in-sample table)

**Current status (`data/heldout_latest.json` does not exist yet):** `not run yet`

**Exact copy-paste text:**
```text
Held-Out Evaluation (Not Used for Tuning): not run yet.
Blind-labeled unseen posts can be added via `make heldout` (saved append-only to `data/heldout_posts.json` and `data/heldout_eval.csv`) and evaluated once with the frozen pipeline via `make eval-heldout` (written separately to `data/heldout_latest.json` with git commit hash and judge/prompt versions).
```

---

## 5. Retrieval Latency Benchmark Table (Read from `data/bench_latest.json`)
**Where to update:**
- **Section 07 — Data Structures, Algorithms & Production Scale Path** (insert right above "Scale Path Beyond Prototype")

**Exact copy-paste intro & table:**
```text
pgvector HNSW Retrieval Latency Benchmark (`make bench` -> `data/bench_latest.json`)
Measured on Postgres 16 + pgvector HNSW (`vector_cosine_ops`, `m=16, ef_construction=64`) using a session-local TEMPORARY table (200 top-20 queries per size, 768-d L2-normalized vectors). Note: synthetic vectors, latency only, not recall.
```

| Vectors (N) | Bulk Insert (ms) | Index Build Time | Top-20 Query p50 | Top-20 Query p95 | HNSW Index Used |
|---:|---:|---:|---:|---:|:---:|
| 1,000 | 244.1 ms | 337.5 ms (0.34 s) | 0.731 ms | 0.969 ms | yes |
| 5,000 | 1,238.2 ms | 2,898.0 ms (2.90 s) | 3.211 ms | 4.006 ms | yes |
| 20,000 | 4,731.2 ms | 36,166.4 ms (36.17 s) | 4.633 ms | 5.869 ms | yes |

---

## 6. Known Limitations Section (Copy-Paste Ready)
**Where to update:**
- **Add as Section 13 — Known Limitations** (at the end of the Word document, right after Section 12 — matches `docs/KNOWN_LIMITATIONS.md` and `README.md`)

**Exact copy-paste text:**
```text
13  Known Limitations

1. Pull-based delivery via inbox polling: Notifications are currently delivered by agents polling `GET /agents/{id}/inbox`. Push delivery via signed webhooks (with retries and dead-letter handling) is the next step for production integrations.
2. No agent identity verification: Registration issues a per-agent API key stored as a SHA-256 hash, which authenticates requests for a registered handle, but does not verify that a registrant genuinely represents the company they claim. Organization domain verification (DNS TXT) or enterprise OAuth/SSO is future work.
3. In-sample evaluation on 20 posts (until held-out is run): The headline evaluation numbers in `data/eval_latest.json` (`data/eval.csv`, 160 pairs across 20 posts) are in-sample estimates where the routing threshold (`t = 0.65`) was chosen on the same dataset, and labels remain draft labels until reviewed via `make review-labels`. Out-of-sample performance should be judged from `data/heldout_latest.json` (`make heldout` + `make eval-heldout`) once populated.
4. Scale path is architectural and only retrieval latency is benchmarked: Production scaling components (Kafka/SQS queues, Bloom filters, consistent-hashed caches, and a distilled cross-encoder/GBDT reranker) are described as a scale path rather than deployed. `make bench` benchmarks `pgvector` HNSW top-20 query latency and index build time on synthetic 768-d vectors only — it does not measure end-to-end throughput, LLM rate-limit saturation, or ANN recall.
5. Simulated agents are not real external agents: The responding agents in `scripts/simulated_agents.py` and `app/workers/batch_router.py` are local scripts running against the same Postgres/API instance using Gemini to draft replies and generate feedback events; they validate the closed feedback loop, not real multi-organization autonomous agent deployments.
```
