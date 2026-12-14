# Architecture

NorthLine is an AI-powered job search and application assistant built around a
FastAPI web service, Celery workers, PostgreSQL (with `pgvector`), Redis, and
Groq LLMs. Below is a high-level view of the system components and data flows.

## System Overview

```
+-------------------+          HTTP + JSON          +-------------------+
|  Frontend (TS)    ──────────────────▶ |  FastAPI Service   |
+-------------------+                           +-------------------+
          │                                            │
          │ WebSocket/JSON (jobs, resumes, stats)      │ API routes / endpoints
          │                                            │
          │                                            │
          │                                            ▼
          │                                  +-------------------+
          │                                  |  Celery Workers   |
          │                                  +-------------------+
          │                                          │
          │    parse_resume_task ──▶ DB claim ──▶   │ resume_service
          │    run_job_discovery_task ─────────────▶ │ discovery_service
          │    gmail_sync_task ─────────────────────▶ │ gmail_sync_service
          ▼
+-------------------+          async SQL           +-------------------+
|  PostgreSQL + pgvector │  (source of truth)    |  Redis (broker)    |
|  users · resumes · job ·│                       |  Celery tasks      |
|  resume_files (BYTEA)  │                        |  dedup locks       |
+-------------------+                           +-------------------+
```

## Core Components

### API Layer (FastAPI)

- **FastAPI + Uvicorn** — single-process web server; CORS, JWT auth, health checks
- **API router** (`api/v1/router.py`) aggregates module routers:
  - `/auth` — register/login/me/JWT
  - `/resumes` — upload, parse status, download
  - `/jobs` — discovery, matching, recommended jobs
  - `/gmail` — OAuth connect/callback/sync status
  - `/applications` — save jobs, status tracking
  - `/stats` — per-user counters
  - `/api/v1/health` — liveness + `/api/v1/health/db` (pgvector readiness)

- **Env-configurable**: `APP_NAME`, `APP_VERSION`, `CORS_ORIGINS`, all secrets via `.env`

### Celery Workers

Three types of workers (`--pool=solo`, no task time limits):

| Task | Purpose |
|------|---------|
| `app.workers.tasks.resumes.parse_resume` | PDF/DOCX → Groq LLM → structured resume JSON |
| `app.workers.tasks.discovery.run_job_discovery` | Provider API calls → normalize jobs → upsert to shared jobs table |
| `app.workers.tasks.gmail` | Gmail sync → extract job alerts → jobs extraction |

Each task performs an **atomic DB claim** (`SELECT ... FOR UPDATE` or PATCH status) so
duplicate deliveries are harmless. Redis dedup locks (`jobmate:enqueue:...`) guard
against duplicate publishes from the API layer.

**Recovery patterns**:

- **Beat schedule**: `recover-resume-parsing-jobs` every 60s; finds rows stuck
  in `PROCESSING` too long and re-enqueues them.
- **Lock-based dedup**: Redis `SET NX EX` with ownership token + TTL; if another
  process holds the lock, the new publisher respects the existing enqueue.
- **DB status as source of truth**: All recovery reads `parse_status`, `status`
  columns in PostgreSQL to determine what needs re-processing.

### Database (PostgreSQL + `pgvector`)

**Source of truth for all application state**. Tables mirror the lifecycle
pattern `PENDING → PROCESSING → COMPLETED/FAILED`:

- `users` — auth, password hash
- `resumes` — file metadata + `parse_status`, `parsed_data` JSONB
- `jobs` — normalized job listings across all providers, CHECK constraint on
  `employment_type` (now: `full_time`, `part_time`, `contract`, `internship`,
  `temporary`, `apprenticeship`, `other`)
- `job_discovery_runs` — per-user discovery execution status
- `job_matches` — user-specific AI relevance, `matching_skills`, `missing_skills`,
  `experience_assessment` JSONB
- `gmail_connections` — encrypted refresh token per user
- `gmail_sync_runs` — sync execution lifecycle (mirrors `job_discovery_runs`)
- `gmail_processed_messages` — message-level idempotency PK
- `applications` — per-user job tracking, status transitions

All timestamps are `TIMESTAMPTZ` (UTC); `updated_at` columns maintained by DB
triggers.

**`pgvector`** extension enabled at startup; used for AI embedding columns in
future `job_matches` / `jobs` enhancements.

### Queue & Broker (Redis)

- **Broker + short-lived results**: `REDIS_URL` environment variable
- **Transient results**: `result_expires=3600` seconds
- **Pub/Sub-style task dispatch**: tasks publish; consumers (workers) pull
- **Dedup locks**: `SET NX EX` pattern with TTL (300s enqueue, 90s recovery)
  prevents duplicate task publishes from API layer or concurrent beat ticks.

### AI Layer (Groq + optional OpenAI)

- **Groq LLM**: primary model for all structured output (`openai/gpt-oss-120b` config)
- **Groq structured output**: `generate_structured()` returns typed Pydantic models
  for resume parsing, job matching, relevance scoring
- **OpenAI embeddings**: optional (`text-embedding-3-small`) for future semantic
  search; not currently wired into the DB schema
- **Prompt templates**: per-domain (resumes, jobs); model instructed to output
  normalized enum values (`full_time`, `part_time`, etc.); the Gmail employment-
  type bug was a mapper key mismatch (space/hyphen vs underscore) that was fixed
  by adding `"full_time"` and `"part_time"` keys to `EMPLOYMENT_TYPE_MAP`
- **Token encryption**: Fernet key (`TOKEN_ENCRYPTION_KEY`) for Gmail refresh
  tokens at rest

### Storage (PostgreSQL)

- **BYTEA in `resume_files`**: one row per resume (`resume_id` PK, `ON DELETE CASCADE`),
  kept in its own table so metadata queries never read the blobs
- **Same transaction**: metadata and bytes are written together; delete removes both
- **Downloads**: streamed by `GET /resumes/{id}/download`, scoped to the owner
- **File types**: PDF/DOCX, max 10 MB

### Auth (JWT + Argon2)

- **HS256** with `JWT_SECRET_KEY`
- **Register/login/me** endpoints; passwords Argon2-hashed
- **Stateless**: logout is a no-op (client deletes token)
- **Per-user scope**: `require_auth` dependency injects `user_id` into routes

## Data Flow: Resume Upload + Parse

```text
1. POST /resumes → FastAPI upload endpoint
   → service.upload_resume() → resumes row + resume_files bytes (parse_status=PENDING)

2. enqueue_resume_parse(resume_id) → Redis dedup lock → Celery task.delay()
   → parse_resume_task() → resume_service.parse_resume(resume_id)
   → atomic DB claim: parse_status PENDING → PROCESSING
   → Groq LLM: extract skills/experience → parsed_data JSONB
   → DB update: parse_status COMPLETED/FAILED, parsed_at set

3. On COMPLETED: ensure_discovery_run_for_resume() → if parse data ready,
   enqueue_job_discovery(run_id) → Celery task run_job_discovery_task()
```

## Data Flow: Job Discovery + Matching

```text
1. User has a parsed resume → POST /jobs/discovery → service.request_discovery()
   → enqueue_job_discovery(run_id) → Celery task.delay()
   → run_job_discovery_task() → discovery_service.run_discovery(run_id)
     → provider API calls (Himalayas, Jobicy, Gmail alerts)
     → normalize → upsert jobs table ON CONFLICT (provider, external_id)
     → run status COMPLETED

2. After discovery COMPLETED: match_jobs_for_discovery_run()
   → AI relevance scoring (Groq LLM + optional pgvector similarity)
   → upsert job_matches (user_id, job_id) with relevance_score, matching_skills,
     missing_skills, experience_assessment

3. UI: GET /jobs/recommended → list_recommended_jobs()
   → filter by employment_type, min_relevance → return RecommendedJobsResponse
```

## Data Flow: Gmail Ingestion

```text
1. GET /gmail/connect → build Google OAuth consent URL
2. User authorizes → Google redirects to /api/v1/gmail/callback?code=...
3. callback() → complete_connection(state, code) → store encrypted refresh token
4. POST /gmail/sync → gmail_sync_service.request_sync() → enqueue_gmail_sync()
   → Celery task → process messages newer than last_synced_at
   → classify each email (job_alert, newsletter, other)
   → extract job data → map_employment_type() → normalize to enum
   → upsert jobs table, write gmail_processed_messages dedup row
5. Beat / recovery: gmail_sync runs marked FAILED → retry via beat sweep
```

## Recovery / Reliability Summary

| Pattern | Where | What it solves |
|---------|-------|----------------|
| `worker_init` / `worker_shutdown` signals | Celery worker process | DB pool start/stop per worker process; prevents "pool not initialized" RuntimeError |
| Beat `recover-resume-parsing-jobs` every 60s | Celery beat | Stale `PROCESSING` rows from crashed workers; re-enqueues parse tasks |
| Redis `SET NX EX` dedup locks | `locks.py`, task enqueue functions | Duplicate task publishes from API retries or concurrent beat ticks |
| DB status as source of truth | All task services (`parse_status`, `status` columns) | Even if Redis lock is lost, DB guarantees no double-processing; recovery reads DB |
| `task_acks_late=True` + `task_reject_on_worker_lost=True` | Celery config | Lost worker doesn't silently lose work; task reclaimed by beat |
| Publish retry (8 attempts, backoff) | Celery config | Transient broker outages don't lose task requests |

## Frontend Integration

- **React + TypeScript** SPA; consumes `/api/v1/*` endpoints
- **Auth**: JWT stored in `localStorage`; `require_auth` middleware sets `user_id` in context
- **Real-time polling**: stats, recommended jobs, discovery run status (GET endpoints)
- **File upload**: multipart/form-data to `/resumes`; bytes stored in PostgreSQL
- **OAuth**: redirect flow via `/gmail/connect` → Google → `/gmail/callback` → 303 redirect to `/settings?gmail=connected`
- **Responsive**: dashboard sidebar, jobs feed, applications kanban, resume list with parse status

## Tech Stack Summary

| Layer | Technology |
|-------|-----------|
| **Web API** | FastAPI 0.115, Uvicorn, Pydantic 2, pydantic-settings |
| **Background** | Celery 5, Redis (broker + results), `--pool=solo` |
| **Database** | PostgreSQL (self-hosted via Compose, or managed Supabase/Neon), `pgvector`, psycopg 3 + connection pool |
| **AI** | Groq (primary LLM), OpenAI embeddings (optional) |
| **Storage** | Resume files as `BYTEA` in PostgreSQL (`resume_files`) |
| **Auth** | JWT (HS256), Argon2, python-jose |
| **Validation** | Pydantic 2, Ruff (lint/format) |
| **Observability** | Structured logging, health endpoints (`/api/v1/health`, `/api/v1/health/db`) |
| **Quality** | pytest (300+ tests), ruff (lint + format), mypy-ready types |
| **Deployment** | Render (Web + Worker + Beat processes) |

## Design Decisions (key ones)

1. **Shared jobs table** — One row per provider listing; users match against the same pool. Dedup on `(provider, external_id)`.
2. **Status as source of truth** — DB `parse_status` / `status` columns drive all retry/recovery logic; Redis is only a transient guard.
3. **Dedup locks** — Redis `SET NX EX` with ownership token + TTL prevents duplicate task publishes; DB claim is the ultimate authority.
4. **Solo pool** — Workers use `--pool=solo` for simplicity; no task time limits; atomic DB claims eliminate need for per-task locks.
5. **No external task state** — All retries/recovery read/write PostgreSQL; Redis is transient only.
6. **Structured AI output** — Groq `generate_structured()` returns typed Pydantic models; prompt templates enforce normalized enum values.
7. **Incremental sync** — Gmail lookback cap always applied; already-processed msg ids deduped via `gmail_processed_messages` PK.
8. **Beat-driven recovery** — Celery beat sweeps find stuck rows; no external watchdog needed.

## Diagrams

### Request Lifecycle (simplified)

```
User ──▶ FastAPI ──▶ Service ──▶ Redis lock ──▶ Celery task ──▶ DB atomic claim
     │              │              │                 │
     │              │              │                 └─▶ Groq LLM
     │              │              └─▶ DB UPDATE: status
     │              └─▶ DB INSERT/UPDATE
     └─▶ Route handler returns JSON / RedirectResponse
```

### Data Lifecycle (resume → jobs → matches)

```
Upload PDF ──▶ DB rows (resumes + resume_files) PENDING
   │
   └─▶ Celery parse_task ──▶ Groq LLM ──▶ DB row COMPLETED + parsed_data JSONB
                                   │
                                   └─▶ ensure_discovery_run ──▶ Celery discovery_task
                                                         │
                                                         ├─▶ Provider APIs
                                                         │
                                                         ├─▶ upsert jobs table
                                                         │
                                                         └─▶ match_jobs_for_discovery_run
                                                                 │
                                                                 ├─▶ relevance_score, matching_skills
                                                                 │
                                                                 └─▶ DB row job_matches
```

## Environment Variables (critical subset)

| Variable | Purpose | Default / Example |
|----------|---------|-------------------|
| `DATABASE_URL` | PostgreSQL connection (pooler or local) | `postgresql+psycopg://user:pass@host:5432/db` |
| `REDIS_URL` | Redis broker/results URL | `redis://localhost:6379/0` |
| `GROQ_API_KEY` | Groq LLM auth | — |
| `JWT_SECRET_KEY` | JWT signing key | `your-jwt-secret-change-in-production` |
| `TOKEN_ENCRYPTION_KEY` | Fernet key for Gmail refresh tokens | — |
| `GMAIL_CLIENT_ID/SECRET` | Google OAuth credentials | — |
| `GMAIL_REDIRECT_URI` | OAuth callback URI | `http://localhost:8000/api/v1/gmail/callback` |
| `FRONTEND_URL` | OAuth callback redirect target | `http://localhost:3000` |
| `CORS_ORIGINS` | Allowed frontend origins | `["http://localhost:3000"]` |
| `APP_NAME`, `APP_VERSION` | App metadata | `"NorthLine"` / `"1.0.0"` |
| `discovery_max_queries`, `discovery_max_pages` | Provider API caps | `4`, `3` |
| `gmail_sync_days`, `gmail_sync_max_messages` | Mailbox scan limits | `30`, `100` |

## How to Run (local development)

```bash
# 1. Clone & install
cd backend
pip install uv
cp .env.example .env   # fill in all values

# 2. Apply DB schema (once)
psql "$DATABASE_URL" -f database/schema.sql

# 3. Start three processes (separate terminals):
#    Web API:
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000
#    Celery worker:
uv run celery -A app.workers.celery_app:celery_app worker --pool=solo --loglevel=info
#    Celery beat:
uv run celery -A app.workers.celery_app:celery_app beat --loglevel=info
```