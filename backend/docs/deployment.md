# Deployment

Northline's backend is two processes built from **one Docker image**:
the FastAPI API and the Celery worker/beat. The default deployment is
**fully self-contained**: `backend/docker-compose.yml` runs PostgreSQL
(`pgvector/pgvector:pg16`) and Redis alongside the API, with persistent
volumes. Resume files are stored as `BYTEA` in PostgreSQL (`resume_files`), so
there is **no object storage** dependency.

For a managed setup (e.g. Render + hosted Postgres/Redis), point
`DATABASE_URL` / `REDIS_URL` at those services instead and skip the compose
`db`/`redis` containers.

| Process | Command | Purpose |
|---------|---------|---------|
| API | `uvicorn app.main:app --host 0.0.0.0 --port $PORT` | FastAPI server |
| Worker | `celery -A app.workers.celery_app:celery_app worker --pool=solo --loglevel=info` | Resume parsing, discovery, Gmail sync |
| Beat | `celery -A app.workers.celery_app:celery_app beat --loglevel=info` | Recovery sweeps |

## Files

| File | Purpose |
|------|---------|
| `backend/Dockerfile` | Production image (Python 3.13, non-root, healthcheck, `uv.lock` install) |
| `backend/.dockerignore` | Keeps secrets, virtualenvs and tests out of the build context |
| `backend/docker-compose.yml` | Compose stack: PostgreSQL (pgvector), Redis, API, worker, beat |
| `backend/.env.example` | Complete environment template |
| `render.yaml` | Render blueprint: one image, three services (managed DB/Redis) |

## Environment variables to configure

Copy `backend/.env.example` → `.env`. The same values are given to the API,
worker and beat.

| Variable | Required | Notes |
|----------|----------|-------|
| `DATABASE_URL` | yes | PostgreSQL connection string. With Compose, `postgresql://northline:northline@db:5432/northline`. Also accepts `postgres://` / `postgresql+psycopg://` (normalized automatically). Prefer a pooler host on port `6543` for serverless/managed deploys. |
| `REDIS_URL` | yes | Celery broker + result backend. Compose default `redis://redis:6379/0`; use `rediss://` with TLS for managed Redis. |
| `GROQ_API_KEY` | yes | AI parsing, discovery queries, matching, email extraction, cover letters. |
| `GROQ_MODEL` | no | Default `openai/gpt-oss-120b`. |
| `JWT_SECRET_KEY` | yes | `openssl rand -hex 32` |
| `TOKEN_ENCRYPTION_KEY` | yes | Fernet key; generate with `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
| `GMAIL_CLIENT_ID` / `GMAIL_CLIENT_SECRET` | yes | Google OAuth "Web application" client, shared by Gmail and Calendar. |
| `GMAIL_REDIRECT_URI` | yes | `https://<api-host>/api/v1/gmail/callback`. The calendar callback `https://<api-host>/api/v1/calendar/callback` is derived from it. |
| `FRONTEND_URL` | yes | Where OAuth callbacks redirect, e.g. `https://app.example.com` |
| `CORS_ORIGINS` | yes | JSON array, e.g. `["https://app.example.com"]` |
| `SUPABASE_*` | no | Only if you still host Postgres/Storage on Supabase; the app itself no longer uses them. |

## Option A — Docker Compose (self-contained, recommended)

```bash
cd backend
cp .env.example .env        # fill in the required values
docker compose up --build
```

This starts `db` (PostgreSQL 16 + pgvector), `redis`, `api`
(http://localhost:8000), `worker` and `beat`. The API has a healthcheck on
`/api/v1/health`; the worker and beat wait for the database, Redis and API
before starting. Data persists in the `postgres-data` and `redis-data` named
volumes; `docker compose down -v` wipes them for a fresh start.

Individual containers from the same image (point `DATABASE_URL`/`REDIS_URL` at
external services):

```bash
docker build -t northline-backend .

# API
docker run --env-file .env -p 8000:8000 northline-backend

# Worker
docker run --env-file .env northline-backend \
  celery -A app.workers.celery_app:celery_app worker --pool=solo --loglevel=info

# Beat
docker run --env-file .env northline-backend \
  celery -A app.workers.celery_app:celery_app beat --loglevel=info
```

## Option B — Render blueprint (`render.yaml`)

Commit `render.yaml`, then in Render choose **New → Blueprint** and connect the
repository. It creates:

- `northline-api` — Docker web service, health check `/api/v1/health`
- `northline-worker` — Docker worker running the Celery worker command
- `northline-beat` — Docker worker running Celery beat

All three use `backend/Dockerfile` and the `northline-backend-env` shared
environment group. Fill the `sync: false` values once in that group.

## Option C — Any Docker host / Kubernetes / Fly

Use the same image and the three commands above. Requirements:

- A reachable Postgres (with `pgvector`) and Redis.
- `$PORT` respected by the API command (the Dockerfile default uses `PORT`).
- Only **one** beat instance runs at a time.

## Database setup

With Compose, `database/schema.sql` is applied automatically on first start
(empty `postgres-data` volume). For any other database, migrations are **not**
run automatically — apply the schema first:

```bash
psql "$DATABASE_URL" -f database/schema.sql
# or incrementally:
for f in database/migrations/*.sql; do psql "$DATABASE_URL" -f "$f"; done
```

`schema.sql` creates the `pgcrypto` and `vector` extensions; the API also runs
`CREATE EXTENSION IF NOT EXISTS vector` at startup.

## Google OAuth

Register both callback URLs in the Google Cloud Console for the OAuth client:

```text
https://<api-host>/api/v1/gmail/callback
https://<api-host>/api/v1/calendar/callback
```

Both must match exactly (scheme, host, path, no trailing slash).

## Health checks

- `GET /api/v1/health` — liveness (no dependencies).
- `GET /api/v1/health/db` — readiness (runs `SELECT 1` and checks pgvector).

Point the platform's health check at `/api/v1/health`; the container's built-in
`HEALTHCHECK` and the Compose healthcheck also probe it. (The full application
health routes live under the `/api/v1` prefix; there is no root-level `/health`.)

## Notes

- The image runs as a non-root user (`uid 10001`).
- Dependencies install from `uv.lock` (`uv sync --frozen --no-dev`), so builds
  are reproducible.
- Secrets are read from the environment only; `.env` is git-ignored and
  excluded from the Docker build context.
- Rotating `TOKEN_ENCRYPTION_KEY` invalidates stored Google refresh tokens —
  users must reconnect Gmail and Calendar.
