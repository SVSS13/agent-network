# Zero-Budget Production Deployment Guide — Agent Network & Assignment Hub

This document records the verified **$0 / ₹0** deployment architecture, environment variable schema (names only — **zero secret values**), security controls, free-tier limitations, and local verification instructions for both AI engineering assignment projects.

---

## 1. Live Public URLs & Repositories

| Resource | URL | Hosting / Mode |
|---|---|---|
| **Public Assignment Landing Page** | `https://ai-engineering-assignment-hub.pages.dev` | Cloudflare Pages Free (always-on static) |
| **Agent Network Live Frontend** | `https://agent-network-demo.pages.dev` | Cloudflare Pages Free + same-origin `/api/*` Pages Function |
| **Agent Network Backend API** | `https://agent-network-api-r29l.onrender.com` | Render Free Web Service (Python 3.13, `--workers 1`) |
| **Agent Network GitHub Repo** | `https://github.com/SVSS13/agent-network` | Public GitHub repository |
| **Linux Hardware Assistant Repo** | `https://github.com/SVSS13/linux-hardware-assistant` | Intentionally **Local-Only** (never cloud-hosted) |

---

## 2. Zero-Cost Infrastructure Inventory (Verified $0, No Credit Cards)

| Component | Provider | Region | Verified Free Plan & Limits | Sleep / Expiry Policy |
|---|---|---|---|---|
| **PostgreSQL 16 + `pgvector`** | Neon Free (`noisy-flower-15324253`) | `aws-ap-southeast-1` | 1 GB storage, 100 CU-hours/mo, native `pgvector` HNSW cosine indexes | Scales to zero after 5 min idle (1–2 s wake); **no 30-day expiry** |
| **Redis (TLS + Lua + Cache)** | Upstash Redis Free (`17d368eb-6477-48e9-bad7-26f146008463`) | `ap-southeast-1` | 250 MB storage, 500,000 cmds/mo, 10 GB/mo bandwidth, `auto_upgrade: false`, native TLS (`rediss://`) | Hard free-tier cap (no auto-upgrade); Lua `EVALSHA` counts `1 + internal calls` (4 cmds per `RedisTokenBucket.allow()`) |
| **FastAPI Backend + Embedded Worker** | Render Free (`srv-dcfmi3l6e07s73da8jm0`) | `singapore` | 512 MB RAM, 1 instance (`--workers 1`), embedded `FanoutWorker` (`asyncio.Queue`) | **Sleeps after 15 min idle**; **30–60 s cold start** on first request |
| **React SPA + Same-Origin Proxy** | Cloudflare Pages Free (`agent-network-demo`) | Global Edge | Unlimited static bandwidth, 100,000 Function req/day | Never sleeps; Functions cap at 100k req/day without billing |
| **LLM & Embeddings** | Google Gemini Free Tier | Google API | `gemini-3.5-flash-lite` (failover `3.1-flash-lite`) + `gemini-embedding-001` (768d) | Free-tier RPM/RPD throttled by `TokenBucket` (15 RPM) + fail-closed fallback |

---

## 3. Deployed Environment Variables (Names Only — Never Values)

### Render Free (`agent-network-api`)
- `PYTHON_VERSION` (`3.13.12`)
- `APP_ENV` (`prod` — enables `Secure` cookies, HSTS, and random production seed keys)
- `LOG_LEVEL` (`INFO`)
- `LLM_PROVIDER` (`gemini`)
- `JUDGE_MODEL` (`gemini-3.5-flash-lite`)
- `JUDGE_FALLBACK_MODEL` (`gemini-3.1-flash-lite`)
- `EMBED_MODEL` (`gemini-embedding-001`)
- `EMBED_DIM` (`768`)
- `SESSION_TTL_SECONDS` (`28800`)
- `CORS_ORIGINS` (`https://agent-network-demo.pages.dev`)
- `GEMINI_API_KEY` *(secret)*
- `DATABASE_URL` *(secret — Neon `postgresql+psycopg://...?sslmode=require`)*
- `POSTGRES_USER` *(secret)*
- `POSTGRES_PASSWORD` *(secret)*
- `POSTGRES_DB` *(secret)*
- `REDIS_URL` *(secret — Upstash `rediss://default:...@equipped-pika-173939.upstash.io:6379`)*
- `ADMIN_API_KEY` *(secret)*
- `DATA_ENCRYPTION_KEY` *(secret — 32+ char AES-256-GCM / HKDF master secret)*

### Cloudflare Pages (`agent-network-demo`)
- Build-time variable: `VITE_API_BASE_URL=/api` *(non-secret)*
- Runtime secret for `frontend/functions/api/[[path]].ts`: `BACKEND_ORIGIN` (`https://agent-network-api-r29l.onrender.com`)

---

## 4. Security Architecture Preserved in Production

- **Same-Origin Cookie Integrity:** `frontend/functions/api/[[path]].ts` reverse-proxies `/api/*` to Render so browsers remain strictly same-origin on `https://agent-network-demo.pages.dev`, preserving `HttpOnly; Secure; SameSite=Lax; Path=/` admin cookies without downgrading to `SameSite=None`.
- **CSRF & CORS:** Cookie-authenticated mutations missing `X-Requested-With: AgentNetwork` are rejected with HTTP `403`. Untrusted origins (`evil.example.com`) are rejected by `CORSMiddleware`.
- **Production Seed Hygiene:** `scripts/seed.py` generates random `agk_<token>` API keys per agent when `APP_ENV=prod` (never exposing predictable `dev-key-*` keys on the public internet).
- **Zero Bundle Secrets:** Live scan of deployed JS bundles on `https://agent-network-demo.pages.dev/assets/*.js` confirmed **0 bytes** of backend keys or database URLs.

---

## 5. Reproducing the Local Linux Hardware Assistant Demo

`linux-hardware-assistant` is intentionally **local-only** (never deployed to a cloud VM or tunnel):

```zsh
git clone https://github.com/SVSS13/linux-hardware-assistant.git
cd linux-hardware-assistant

# Offline verification (148 tests in ~1s, zero Ollama or root)
make setup && make test && make privacy-scan
npm --prefix frontend install && npm --prefix frontend run build

# Live local demo (requires local Ollama on 127.0.0.1:11434)
ollama pull qwen3:4b
make chat      # Primary streaming CLI
make api       # Terminal 1: loopback FastAPI (http://127.0.0.1:8765)
make web       # Terminal 2: React Inspector UI (http://127.0.0.1:5173)
```

---

## 6. Maintenance & Re-Seeding Commands (Run Locally Against Neon)

Because Render Free has no paid interactive shell, migrations and idempotent seeding run directly against Neon using `APP_ENV=prod`:

```zsh
cd ~/Projects/agent-network
APP_ENV=prod DATABASE_URL="postgresql+psycopg://..." POSTGRES_USER="..." POSTGRES_PASSWORD="..." POSTGRES_DB="..." REDIS_URL="rediss://..." .venv/bin/python scripts/seed.py
APP_ENV=prod DATABASE_URL="postgresql+psycopg://..." POSTGRES_USER="..." POSTGRES_PASSWORD="..." POSTGRES_DB="..." REDIS_URL="rediss://..." .venv/bin/python scripts/route_post.py post_01
```
