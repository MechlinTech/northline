# NorthLine Backend

AI-powered job search and application assistant — FastAPI + Celery + PostgreSQL.

## Overview

NorthLine helps job seekers discover, evaluate, and track job opportunities. It combines:

- **Resume parsing** — PDF/DOCX upload → structured skills/experience via Groq LLM
- **Job discovery** — Multi-provider search (Himalayas, Jobicy, Gmail alerts) → normalized listings
- **AI matching** — Vector similarity + LLM relevance scoring against the user's resume
- **Gmail ingestion** — OAuth → pull job alert emails → extract jobs → match
- **Application tracking** — Kanban-style status board (Saved → Applied → Interview → Rejected → Offer)

All background work runs in Celery workers with Redis broker; recovery sweeps handle crashed tasks.

## Features

| Area | Capability |
|------|------------|
| Auth | JWT (HS256), register/login/me, Argon2 password hashing |
| Resumes | Upload (PDF/DOCX, 10 MB), files stored as BYTEA in PostgreSQL, async parsing, structured JSON output |
| Jobs | Normalized schema across providers, pgvector embeddings, upsert on `provider+external_id` |
| Discovery | Per-resume queries → provider APIs → matching → ranked feed |
| Gmail | OAuth (offline, refresh token encrypted), sync job alerts, extract jobs, match |
| Applications | Per-user tracking, unique `user+job`, status transitions |
| Stats | Aggregate counters (resumes, jobs, matches, applications, sync runs) |
| Health | `/api/v1/health` (liveness), `/api/v1/health/db` (readiness + pgvector) |

## Tech Stack

- **API**: FastAPI 0.115, Uvicorn
- **DB**: PostgreSQL + pgvector, psycopg 3 + connection pool
- **Queue**: Celery 5 + Redis (broker + results)
- **AI**: Groq (primary), OpenAI embeddings (optional)
- **Storage**: PostgreSQL `resume_files` (`BYTEA`), streamed by the API
- **Auth**: JWT, Argon2, python-jose
- **Validation**: Pydantic 2, pydantic-settings
- **Observability**: Structured logging, health endpoints
- **Quality**: Ruff, pytest, mypy-ready types

## Quick Start

```bash
# 1. Clone & enter backend
cd backend

# 2. Install uv (if not present)
pip install uv

# 3. Create .env from example and fill in values
cp .env.example .env
# edit .env — at minimum: DATABASE_URL, REDIS_URL, GROQ_API_KEY,
# JWT_SECRET_KEY, TOKEN_ENCRYPTION_KEY, GMAIL_CLIENT_ID/SECRET,
# CORS_ORIGINS

# 4. Run database migrations (apply schema.sql + migrations/*.sql to your Postgres)

# 5. Start services (three processes):
#    Web API:
uv run uvicorn app.main:app --host 0.0.0.0 --port 8000
#    Celery worker:
uv run celery -A app.workers.celery_app:celery_app worker --pool=solo --loglevel=info
#    Celery beat (scheduler):
uv run celery -A app.workers.celery_app:celery_app beat --loglevel=info
```

## Project Structure

```
backend/
├── app/
│   ├── main.py                 # FastAPI app, lifespan, CORS, health
│   ├── cli.py                  # Typer commands (dev, start, worker, beat, test, lint)
│   ├── core/                   # Config, DB pool, crypto, middleware, exceptions
│   ├── api/v1/                 # Router aggregation + health endpoint
│   ├── modules/
│   │   ├── auth/               # JWT register/login/me
│   │   ├── resumes/            # Upload, parse, list, download
│   │   ├── jobs/               # Discovery, matching, recommended feed
│   │   ├── gmail/              # OAuth, sync, extraction
│   │   ├── applications/       # Tracker CRUD
│   │   └── stats/              # Per-user counters
│   ├── workers/
│   │   ├── celery_app.py       # Celery config, signals, beat schedule
│   │   └── tasks/
│   │       ├── resumes.py      # Parse task + recovery sweep
│   │       ├── discovery.py    # Job discovery task
│   │       ├── gmail.py        # Gmail sync task
│   │       └── locks.py        # Redis distributed locks
│   └── ai/                     # Groq client, structured output
├── database/
│   ├── schema.sql              # Full DDL (run first)
│   └── migrations/             # Incremental .sql files (apply in order)
├── tests/                      # 300+ unit/integration tests (pytest)
├── pyproject.toml              # Dependencies, scripts, tool config
├── uv.lock                     # Reproducible lockfile
└── .env.example                # Template for environment variables
```

## Key Design Decisions

1. **Shared jobs table** — One row per provider listing; users match against the same pool.
2. **Status as source of truth** — `PENDING/PROCESSING/COMPLETED/FAILED` in DB drives Celery claim/recovery.
3. **Dedup locks** — Redis `SET NX EX` prevents duplicate task enqueue for same entity.
4. **Solo pool** — Workers use `--pool=solo` (single-threaded) for simplicity; no task time limits.
5. **No external task state** — All retries/recovery read/write PostgreSQL; Redis is transient.
6. **Structured AI output** — Groq `generate_structured` returns typed Pydantic models.

## Testing

```bash
uv run pytest                    # all tests (~325)
uv run pytest tests/test_gmail_ingestion.py -v
uv run pytest -k "not integration" # fast subset
```

## Linting / Formatting

```bash
uv run ruff check .              # lint
uv run ruff format .             # format
uv run ruff format --check .     # check only
```

## Deployment

See [docs/deployment.md](docs/deployment.md) for the self-contained Docker Compose stack and Render setup.

## Environment Variables

See [docs/environment.md](docs/environment.md) for the complete list.
