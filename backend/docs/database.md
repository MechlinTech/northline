# Database

PostgreSQL with the `pgvector` extension. Runs self-contained in Docker Compose (`pgvector/pgvector:pg16`), or on a managed provider such as Supabase/Neon. Schema is defined in two places:

- `database/schema.sql` — the complete, consolidated DDL (run this once; Docker Compose loads it automatically on first start).
- `database/migrations/001..011_*.sql` — incremental migrations (apply in order if starting from an empty DB).

The application also creates the `vector` extension at startup (`CREATE EXTENSION IF NOT EXISTS vector`).

## How to Apply

**Option A — run schema.sql once:**

```bash
psql "$DATABASE_URL" -f database/schema.sql
```

**Option B — apply migrations in order (empty database):**

```bash
for f in database/migrations/*.sql; do
  psql "$DATABASE_URL" -f "$f"
done
```

**Option C — use the Supabase SQL editor (managed Supabase only):** run `schema.sql` verbatim.

**Option D — Docker Compose:** `docker compose up` initialises an empty `postgres-data` volume with `schema.sql` on first start.

## Migrations

| File | Purpose |
|------|---------|
| `001_initial_auth.sql` | Create `users` table |
| `002_create_resumes.sql` | Create `resumes` table + indexes + `updated_at` trigger |
| `003_add_resume_parsing.sql` | Add parsing columns to `resumes` (`parse_status`, `parsed_data`, `parse_error`, `parsed_at`, `parse_started_at`, `parse_attempts`) + status check constraint + index |
| `004_add_job_discovery.sql` | Create `jobs`, `job_discovery_runs`, `job_matches` + indexes + `updated_at` triggers |
| `005_add_job_match_details.sql` | Add `matching_skills`, `missing_skills`, `experience_assessment` to `job_matches` |
| `006_add_gmail_connections.sql` | Create `gmail_connections` (encrypted refresh token) |
| `007_add_gmail_ingestion.sql` | Add `last_synced_at`, `revoked_at` to `gmail_connections`; create `gmail_sync_runs`, `gmail_processed_messages` |
| `008_add_applications.sql` | Create `applications` |
| `009_add_cover_letters.sql` | Create `cover_letters` (one per application) |
| `010_add_calendar.sql` | Create `calendar_connections`, `calendar_events` |
| `011_add_resume_files.sql` | Create `resume_files` — resume file bytes (`BYTEA`), replaces Supabase Storage |

## Schema Reference

### `users`

| Column | Type | Notes |
|--------|------|-------|
| `id` | UUID PK | `gen_random_uuid()` |
| `name` | TEXT NOT NULL | |
| `email` | TEXT UNIQUE NOT NULL | Login identifier |
| `password_hash` | TEXT NOT NULL | Argon2 hash |
| `created_at`, `updated_at` | TIMESTAMPTZ | |

### `resumes`

| Column | Type | Notes |
|--------|------|-------|
| `id` | UUID PK | |
| `user_id` | UUID FK → users | `ON DELETE CASCADE` |
| `file_type`, `file_size`, `file_name` | Metadata for the upload |
| `description` | TEXT | User note |
| `parse_status` | TEXT | CHECK in (`PENDING`, `PROCESSING`, `COMPLETED`, `FAILED`), default `PENDING` |
| `parsed_data` | JSONB | Structured parsed resume |
| `parse_error` | TEXT | Last parse error |
| `parsed_at`, `parse_started_at` | TIMESTAMPTZ | |
| `parse_attempts` | INTEGER | Default 0 |

Indexes: `idx_resumes_user_id`, `idx_resumes_user_created`, `idx_resumes_parse_status`.

### `resume_files`

| Column | Type | Notes |
|--------|------|-------|
| `resume_id` | UUID PK → resumes | `ON DELETE CASCADE` — one file per resume |
| `content` | BYTEA NOT NULL | Raw PDF/DOCX bytes (max 10 MB) |
| `created_at` | TIMESTAMPTZ | |

Kept separate from `resumes` so metadata queries never read the blobs.

### `jobs`

| Column | Type | Notes |
|--------|------|-------|
| `id` | UUID PK | |
| `provider`, `external_id` | TEXT | Dedup key: `UNIQUE (provider, external_id)` |
| `title` | TEXT NOT NULL | |
| `company`, `location`, `description` | TEXT | Nullable |
| `employment_type` | TEXT NOT NULL | CHECK in (`full_time`, `part_time`, `contract`, `internship`, `temporary`, `apprenticeship`, `other`), default `other` |
| `salary_min`, `salary_max` | NUMERIC(12,2) | |
| `currency` | TEXT | 3 letters |
| `salary_period` | TEXT | CHECK in (`year`, `month`, `week`, `day`, `hour`) |
| `application_url` | TEXT NOT NULL | Apply link |
| `posted_at` | TIMESTAMPTZ | |
| `raw` | JSONB NOT NULL DEFAULT '{}' | Original provider payload |
| `first_seen_at`, `last_seen_at`, `created_at`, `updated_at` | TIMESTAMPTZ | |

Index: `idx_jobs_created_at`.

### `job_discovery_runs`

| Column | Type | Notes |
|--------|------|-------|
| `id` | UUID PK | |
| `user_id` | UUID FK → users | CASCADE |
| `resume_id` | UUID FK → resumes | SET NULL on resume delete |
| `status` | TEXT | CHECK in (`PENDING`, `PROCESSING`, `COMPLETED`, `FAILED`) |
| `queries` | JSONB | AI-generated search queries for the run |
| `jobs_found`, `matches_created` | INTEGER | Counters |
| `error` | TEXT | |
| `started_at`, `completed_at` | TIMESTAMPTZ | |
| `attempts` | INTEGER | Default 0 |
| `created_at`, `updated_at` | TIMESTAMPTZ | |

Indexes: `idx_job_discovery_runs_user_created`, `idx_job_discovery_runs_status`.

### `job_matches`

| Column | Type | Notes |
|--------|------|-------|
| `id` | UUID PK | |
| `user_id`, `job_id` | FK | CASCADE; UNIQUE (`user_id`, `job_id`) — one match per user per job |
| `resume_id` | UUID FK → resumes | SET NULL on resume delete |
| `relevance_score` | NUMERIC(5,4) | CHECK 0..1 |
| `relevance_summary` | TEXT | |
| `matching_skills`, `missing_skills` | JSONB | Default `[]` |
| `experience_assessment` | TEXT | |
| `created_at`, `updated_at` | TIMESTAMPTZ | |

Index: `idx_job_matches_user_score` (user, relevance DESC).

### `gmail_connections`

| Column | Type | Notes |
|--------|------|-------|
| `user_id` | UUID PK → users | CASCADE |
| `encrypted_refresh_token` | TEXT NOT NULL | Fernet-encrypted; never returned |
| `scope` | TEXT NOT NULL | |
| `last_synced_at` | TIMESTAMPTZ | Sync watermark |
| `revoked_at` | TIMESTAMPTZ | Revocation signal |
| `created_at`, `updated_at` | TIMESTAMPTZ | |

### `gmail_sync_runs`

Mirrors `job_discovery_runs`:
| Column | Notes |
|--------|-------|
| `id`, `user_id`, `status` (CHECK), `messages_found`, `messages_processed`, `jobs_extracted`, `jobs_stored`, `matches_created`, `error`, `started_at`, `completed_at`, `attempts`, `created_at`, `updated_at` | Same as job_discovery_runs minus `queries` |

Indexes: `idx_gmail_sync_runs_user_created`, `idx_gmail_sync_runs_status`.

### `gmail_processed_messages`

| Column | Notes |
|--------|-------|
| `user_id`, `message_id` | PK `(user_id, message_id)` — dedup per user |
| `classification` | TEXT | e.g. `job_alert`, `newsletter`, `other` |
| `jobs_extracted` | INTEGER | |
| `processed_at` | TIMESTAMPTZ | |

### `applications`

| Column | Notes |
|--------|-------|
| `id` | UUID PK |
| `user_id`, `job_id` | FK CASCADE; UNIQUE (`user_id`, `job_id`) |
| `status` | CHECK in (`SAVED`, `APPLIED`, `INTEREST`, `INTERVIEW`, `REJECTED`, `OFFER`) |
| `applied_at` | DATE |
| `notes`, `application_url` | TEXT, nullable |
| `created_at`, `updated_at` | TIMESTAMPTZ |

Index: `idx_applications_user_status`.

## Row Lifecycle Patterns

### PENDING → PROCESSING → COMPLETED/FAILED

Used by `resumes` (parse), `job_discovery_runs`, and `gmail_sync_runs`. The status column is the source of truth; tasks claim rows atomically:

```sql
UPDATE gmail_sync_runs
SET status = 'PROCESSING', started_at = now()
WHERE id = %s AND status = 'PENDING';
```

Recovery/beat sweeps find rows stuck in `PROCESSING` past a threshold and re-enqueue; failure handling resets to `PENDING` (transient errors) or `FAILED` (permanent).

### Idempotent ingestion

- Jobs upsert on `(provider, external_id)`.
- Gmail messages are deduped via `gmail_processed_messages` PK; each message is classified/extracted at most once.
- Resume parse rows are keyed by `resume_id`; re-parse requests return the existing row (409 if a parse is in progress).

## Connection Pool

The app uses `psycopg_pool` (min 1, max 30 by default; `DATABASE_POOL_SIZE`/`DATABASE_MAX_OVERFLOW` env overrides). `get_db_connection()` raises if the pool isn't started (worker init signal / FastAPI lifespan).

## Notes

- `updated_at` columns are maintained by trigger functions (`update_updated_at_column`).
- All timestamps are `TIMESTAMPTZ` (UTC).
- UUIDs are generated with `gen_random_uuid()` (requires `pgcrypto` or PG 13+ built-in).