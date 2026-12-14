# Northline

AI-powered job intelligence and application management platform — a Next.js frontend on a FastAPI backend. Northline parses your resume, discovers and scores real job listings, ingests job-alert email from Gmail, tracks applications end to end, drafts cover letters grounded in your resume, and schedules interviews and follow-ups in Google Calendar.

- **Web app:** [https://northline-amber.vercel.app](https://northline-amber.vercel.app)
- **API docs:** [https://northline-prcx.onrender.com/docs](https://northline-prcx.onrender.com/docs)
- **Source:** [GitHub Repository](https://github.com/nk-bhardwaj/northline)

---

## Contents

- [Product surfaces](#product-surfaces)
- [Features](#features)
- [Architecture](#architecture)
- [Tech stack](#tech-stack)
- [API reference](#api-reference)
- [Data model](#data-model)
- [Background processing](#background-processing)
- [Security and privacy](#security-and-privacy)
- [Project structure](#project-structure)
- [Getting started](#getting-started)
- [Testing and code quality](#testing-and-code-quality)
- [Environment variables](#environment-variables)
- [Deployment](#deployment)
- [Documentation](#documentation)

---

## Product surfaces

| Route | Page | What it does |
|---|---|---|
| `/` | Landing | Marketing entry point with sign-in / sign-up |
| `/login`, `/signup` | Auth | Email + password authentication |
| `/overview` | Overview | Resume upload, post-upload processing tracker, recommended jobs, search-health stats, application pipeline, upcoming interviews/reminders, Gmail nudge |
| `/jobs` | Jobs | Start a discovery run, follow its progress, browse the ranked recommended feed, open a job, save it to the tracker |
| `/jobs/[jobId]` | Job detail | Full listing, description, and AI match evidence (matching/missing skills, relevance summary) |
| `/resumes` | My Resumes | Upload PDF/DOCX, watch parsing progress, inspect parsed skills/experience/education, download, delete |
| `/applications` | Applications | Stat tiles as filters, clean row list of every tracked application |
| `/applications/[applicationId]` | Application detail | View/edit status, applied date, URL and notes; per-application cover letter editor; interviews and follow-ups |
| `/settings` | Settings | Gmail and Google Calendar connection cards, Gmail sync status and counters |

`/discovery` and `/recommended-jobs` exist as redirects to `/jobs`.

---
AI-powered job intelligence and application management platform — a Next.js frontend on a FastAPI backend. Northline parses your resume, discovers and scores real job listings, ingests job-alert email from Gmail, tracks applications end to end, drafts cover letters grounded in your resume, and schedules interviews and follow-ups in Google Calendar.

- **Web app:** [https://northline-amber.vercel.app](https://northline-amber.vercel.app)
- **API docs:** [https://northline-prcx.onrender.com/docs](https://northline-prcx.onrender.com/docs)
- **Source:** [GitHub Repository](https://github.com/nk-bhardwaj/northline)

---

## Contents

- [Product surfaces](#product-surfaces)
- [Features](#features)
- [Architecture](#architecture)
- [Tech stack](#tech-stack)
- [API reference](#api-reference)
- [Data model](#data-model)
- [Background processing](#background-processing)
- [Security and privacy](#security-and-privacy)
- [Project structure](#project-structure)
- [Getting started](#getting-started)
- [Testing and code quality](#testing-and-code-quality)
- [Environment variables](#environment-variables)
- [Deployment](#deployment)
- [Documentation](#documentation)

---

## Product surfaces

| Route | Page | What it does |
|---|---|---|
| `/` | Landing | Marketing entry point with sign-in / sign-up |
| `/login`, `/signup` | Auth | Email + password authentication |
| `/overview` | Overview | Resume upload, post-upload processing tracker, recommended jobs, search-health stats, application pipeline, upcoming interviews/reminders, Gmail nudge |
| `/jobs` | Jobs | Start a discovery run, follow its progress, browse the ranked recommended feed, open a job, save it to the tracker |
| `/jobs/[jobId]` | Job detail | Full listing, description, and AI match evidence (matching/missing skills, relevance summary) |
| `/resumes` | My Resumes | Upload PDF/DOCX, watch parsing progress, inspect parsed skills/experience/education, download, delete |
| `/applications` | Applications | Stat tiles as filters, clean row list of every tracked application |
| `/applications/[applicationId]` | Application detail | View/edit status, applied date, URL and notes; per-application cover letter editor; interviews and follow-ups |
| `/settings` | Settings | Gmail and Google Calendar connection cards, Gmail sync status and counters |

`/discovery` and `/recommended-jobs` exist as redirects to `/jobs`.

---

## Features

### 1. Authentication

**Backend**
- Register, login, `me`, and logout endpoints under `/api/v1/auth`.
- Passwords hashed with **Argon2id**; sessions are **JWT (HS256)** bearer tokens with configurable expiry (60 minutes by default).
- A single `require_auth` dependency decodes the token and scopes every protected query to the caller's user ID.

**Frontend**
- Auth forms with password visibility toggle and inline validation; token stored in `sessionStorage` and attached by the shared `apiRequest` client.
- Route groups separate the public landing/auth pages from the authenticated dashboard shell (sidebar + topbar).

### 2. Resume management and AI parsing

**Backend**
- Upload **PDF** (text-based, `pypdf`) or **DOCX** (`python-docx`) up to **10 MB**; legacy `.doc` and scanned-image PDFs are intentionally rejected.
- Files live in a private Supabase Storage bucket; downloads are streamed through the API from that bucket.
- Parsing is asynchronous: `POST /resumes/{id}/parse` enqueues a Celery task that extracts text, asks Groq for structured data (skills, experience, education, summary, contact info), and validates the result with Pydantic.
- Lifecycle `PENDING → PROCESSING → COMPLETED/FAILED` is stored in PostgreSQL with an atomic claim, stale-run recovery, and bounded retries for transient AI failures.
- Parsed output is returned by `GET /resumes/{id}/parsed`; the same evidence powers search-query generation, matching, and cover letters.

**Frontend**
- Upload card with drag/drop and file validation; resume list with parse status.
- `ProcessingTracker` stepper: after parsing completes it automatically starts a job-discovery run, shows live counters and the top matches, and can be collapsed.
- Parsed-resume view grouped by skills, experience, education, and contact details, plus resume preview and download.

### 3. Job discovery

**Backend**
- AI generates targeted search phrases from the parsed resume (skills, titles, seniority) with bounded/deduplicated output.
- Listings come from two search providers plus Gmail ingestion:
  - **Himalayas** (`himalayas.app` search API)
  - **Jobicy** (`jobicy.com` jobs API)
  - **Gmail** job-alert email (see below)
- Provider adapters normalize listings into one schema; everything is upserted into a shared `jobs` table keyed by `provider + external_id`, preserving the provider payload in `raw`.
- Discovery runs use the same `PENDING → PROCESSING → COMPLETED/FAILED` lifecycle as resume parsing, with atomic claiming, stale recovery, and retry-on-transient-failure.
- Endpoints: start a run for a resume, poll run status, list the ranked recommended feed.

**Frontend**
- Jobs page runs discovery for the newest parsed resume and polls progress until it settles.
- Recommended feed shows match score and evidence, with **Save** → **In tracker** state; already-tracked jobs stay visible instead of disappearing.
- Job detail page renders the listing and its match breakdown.

### 4. AI job matching

**Backend**
- For each candidate job, Groq evaluates the resume evidence against the listing and returns a **0–100 relevance score**, matching skills, missing skills, and a short rationale.
- Match rows are stored per `(user, job, resume)` and refreshed on new runs.
- `GET /jobs/matches/{job_id}` returns the evidence shown on the job detail page.

**Frontend**
- Score badges and skill chips on recommendations and job detail; only real parsed data is displayed.

### 5. Gmail job ingestion

**Backend**
- OAuth 2.0 connection with the read-only scope `gmail.readonly`, `access_type=offline`, and forced consent so a refresh token is always returned.
- Only the refresh token is stored, encrypted with Fernet (`TOKEN_ENCRYPTION_KEY`); access tokens are minted per request.
- One structured AI call classifies each candidate email into exactly one category and extracts jobs **only** for `job_alert` mail. A job is kept only when its title exists and its application URL appears verbatim in the email.
- `external_id = "{message_id}:{index}"` deduplicates messages and allows multiple jobs per email; processed message IDs are tracked.
- Sync runs mirror the discovery lifecycle (`PENDING/PROCESSING/COMPLETED/FAILED`) with counters for messages found/processed, jobs extracted/stored, and matches created, plus retries and a 15-minute stale sweep.
- Disconnect revokes the token at Google (best effort) and deletes the local connection.

**Frontend**
- Settings Gmail card: connection status, connect/reconnect, disconnect, **Sync now**, and the latest run's counters.
- Optional Gmail prompt on Overview; results land in the same recommended feed.

### 6. Application tracking

**Backend**
- Statuses: **SAVED, APPLIED, INTERVIEW, REJECTED, OFFER**, plus applied date, application URL and notes (up to 10,000 characters).
- One application per `(user_id, job_id)` enforced by a unique constraint; inserts use `ON CONFLICT DO NOTHING` and a duplicate save returns 409 instead of creating a second row.
- Every read and write filters by `user_id`; cross-user IDs return 404.
- Endpoints cover list, save-by-job, get-by-job, get, patch, and delete, and feed per-user application counts into stats.

**Frontend**
- Applications page: stat tiles double as status filters over a compact row list linking to each detail page.
- Detail page: header with status pill and actions; a **view-only** Details card that switches to edit mode for status pills, applied date, URL and notes; Remove lives in edit mode behind a confirmation.
- Saving a job from Jobs/Overview shows an inline confirmation with an **Open tracker** link while keeping the job visible as "In tracker".

### 7. AI cover letters

**Backend**
- One cover letter per application (`PRIMARY KEY application_id`, cascade delete).
- Generation is **explicit only**: `POST /applications/{id}/cover-letter/generate`. The prompt receives only resume evidence and the job listing, and forbids inventing employers, achievements, metrics, technologies, or degrees. Missing resume evidence raises a 422 instead of fabricating.
- Drafts are capped at **6,000 characters** and stored; edits are saved with `PUT` (last write wins) and `GET` returns the stored letter or `null`.
- Ownership is checked on every cover-letter call.

**Frontend**
- Editor embedded on the application detail page: generate/regenerate, free editing, unsaved-change warning before regeneration and on unload, word/character count, save/discard, copy, and download as `.txt`.

### 8. Google Calendar

**Backend**
- Separate OAuth connection with the `calendar.events` scope, sharing the Google client and a signed `state` value; only the encrypted refresh token is stored.
- Connect reuses an existing Gmail grant (`include_granted_scopes`, existing refresh token) and verifies that calendar access was actually granted before saving.
- Events are local `calendar_events` rows linked to an owned application:
  - `INTERVIEW` or `REMINDER`
  - title, start time, duration (5–1440 minutes), location, notes
  - Google event ID once synced
- Writes go to Google **first**; if the Calendar API fails, nothing is stored locally. Updates are pushed before the row changes; deletes are idempotent (a 404 at Google is fine).
- `invalid_grant` marks the connection revoked and returns a reconnect-required error. Disconnect revokes at Google, then removes the local row.
- Upcoming interviews/reminders for the next 30 days are exposed for the dashboard.

**Frontend**
- Settings Calendar card: status, connect/reconnect, disconnect, and revoked-access messaging, side by side with Gmail.
- Application detail: a schedule card lists the application's events and reveals a compact add form only when **Add** is clicked; scheduling is blocked with a Settings link when the calendar isn't connected.
- Overview: "Upcoming interviews & reminders" card linking back to each application.
- Nothing is created or modified without an explicit user action.

### 9. Dashboard analytics

**Backend**
- `GET /api/v1/stats` returns per-user aggregates:
  - resumes: total / analyzed / pending / processing / failed
  - discovery: jobs discovered, runs, last run
  - matches: total, relevant, high relevance, average and top score
  - applications: totals per status

**Frontend**
- Overview "Search health" (gauge + split bars + metrics) and an application pipeline bar, all driven by real stats.
- Processing tracker surfaces the live resume → discovery pipeline above recommendations.

---

## Architecture

```text
┌────────────────────────────┐        HTTPS / JSON        ┌────────────────────────────┐
│  Next.js 16 (App Router)   │ ─────────────────────────► │  FastAPI (app/api/v1)      │
│  React 19 · TypeScript     │ ◄───────────────────────── │  JWT auth · Pydantic       │
│  Tailwind 4 · lucide-react │                            └────────────┬───────────────┘
└────────────────────────────┘                                         │
                                                                       ├── PostgreSQL (Supabase)
                                                                       ├── Supabase Storage (resumes, private bucket)
                                                                       ├── Groq (parse, queries, matching, email, letters)
                                                                       └── Google APIs (Gmail readonly, Calendar events)
                                                                                  ▲
                                                              ┌───────────────────┴───────────────────┐
                                                              │  Celery worker + beat (Redis broker)  │
                                                              │  resume parsing · discovery · Gmail   │
                                                              │  recovery sweeps                      │
                                                              └───────────────────────────────────────┘
```

- PostgreSQL is the source of truth for all state; Redis only transports tasks and short-lived results.
- Long-running work never blocks a request: uploads, discovery, and Gmail sync enqueue Celery tasks and the frontend polls status endpoints.
- The API is versioned under `/api/v1`; interactive docs at `/docs`.

---

## Tech stack

| Layer | Technologies |
|---|---|
| Frontend | Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS 4, lucide-react |
| Backend | FastAPI, Uvicorn, Pydantic 2, pydantic-settings |
| Database | PostgreSQL (Supabase), psycopg 3 + connection pool |
| Storage | Supabase Storage (private bucket) |
| AI | Groq (resume parsing, query generation, matching, email extraction, cover letters) |
| Background tasks | Celery 5 + Redis (worker and beat) |
| Auth | JWT (HS256), Argon2id, PyJWT |
| Integrations | Google OAuth 2.0 — Gmail (read-only), Google Calendar (events) |
| Document parsing | pypdf (PDF), python-docx (DOCX) |
| Deployment | Vercel (frontend), Render (API + workers) |
| Quality | Ruff, pytest (journey-level fake-DB tests), ESLint, `tsc` |

---

## API reference

Base URL: `/api/v1`. All endpoints except auth, OAuth callbacks, and health require `Authorization: Bearer <token>`.

| Module | Method + path | Purpose |
|---|---|---|
| **Auth** | `POST /auth/register` | Create an account |
| | `POST /auth/login` | Exchange credentials for a JWT |
| | `GET /auth/me` | Current user |
| | `POST /auth/logout` | Logout acknowledgement |
| **Resumes** | `POST /resumes` | Upload PDF/DOCX (≤10 MB) |
| | `GET /resumes` | List resumes with parse status |
| | `GET /resumes/{id}` | Resume metadata |
| | `POST /resumes/{id}/parse` | Queue AI parsing |
| | `GET /resumes/{id}/parsed` | Structured parsed data |
| | `PATCH /resumes/{id}` | Update the resume description |
| | `DELETE /resumes/{id}` | Delete resume metadata and stored file |
| | `GET /resumes/{id}/download` | Stream the stored file |
| **Jobs** | `POST /jobs/discover` | Start a discovery run for a parsed resume |
| | `GET /jobs/discovery/{run_id}` | Run status and counters |
| | `GET /jobs/recommended` | Ranked recommendations with scores |
| | `GET /jobs/matches/{job_id}` | Match evidence for one job |
| | `GET /jobs/{job_id}` | Job detail |
| **Stats** | `GET /stats` | Per-user resumes, discovery, matches, applications |
| **Gmail** | `GET /gmail/connect` | Google consent URL |
| | `GET /gmail/callback` | OAuth redirect target |
| | `GET /gmail/status` | Connection status |
| | `DELETE /gmail/connection` | Revoke and disconnect |
| | `POST /gmail/sync` | Start an ingestion run |
| | `GET /gmail/sync/status` | Latest run and counters |
| **Applications** | `GET /applications` | List (with status stats) |
| | `POST /applications/jobs/{job_id}` | Save a job to the tracker |
| | `GET /applications/jobs/{job_id}` | Lookup by job |
| | `GET /applications/{id}` | Application detail |
| | `PATCH /applications/{id}` | Status, applied date, URL, notes |
| | `DELETE /applications/{id}` | Remove from tracker |
| | `GET /applications/{id}/cover-letter` | Stored letter or `null` |
| | `PUT /applications/{id}/cover-letter` | Save edits |
| | `POST /applications/{id}/cover-letter/generate` | AI draft (explicit) |
| **Calendar** | `GET /calendar/connect` | Google consent URL |
| | `GET /calendar/callback` | OAuth redirect target |
| | `GET /calendar/status` | Connection status |
| | `DELETE /calendar/connection` | Revoke and disconnect |
| | `GET /calendar/events/upcoming` | Next 30 days (dashboard) |
| | `GET /calendar/events/application/{id}` | Events for one application |
| | `POST /calendar/events/application/{id}` | Create interview/reminder |
| | `PATCH /calendar/events/{id}` | Update event (local + Google) |
| | `DELETE /calendar/events/{id}` | Delete event (local + Google) |
| **Health** | `GET /api/v1/health` | Liveness |

---

## Data model

Schema lives in [`backend/database/schema.sql`](backend/database/schema.sql); ordered changes are in [`backend/database/migrations`](backend/database/migrations).

| Table | Purpose / key constraints |
### 1. Authentication

**Backend**
- Register, login, `me`, and logout endpoints under `/api/v1/auth`.
- Passwords hashed with **Argon2id**; sessions are **JWT (HS256)** bearer tokens with configurable expiry (60 minutes by default).
- A single `require_auth` dependency decodes the token and scopes every protected query to the caller's user ID.

**Frontend**
- Auth forms with password visibility toggle and inline validation; token stored in `sessionStorage` and attached by the shared `apiRequest` client.
- Route groups separate the public landing/auth pages from the authenticated dashboard shell (sidebar + topbar).

### 2. Resume management and AI parsing

**Backend**
- Upload **PDF** (text-based, `pypdf`) or **DOCX** (`python-docx`) up to **10 MB**; legacy `.doc` and scanned-image PDFs are intentionally rejected.
- Files live in a private Supabase Storage bucket; downloads are streamed through the API from that bucket.
- Parsing is asynchronous: `POST /resumes/{id}/parse` enqueues a Celery task that extracts text, asks Groq for structured data (skills, experience, education, summary, contact info), and validates the result with Pydantic.
- Lifecycle `PENDING → PROCESSING → COMPLETED/FAILED` is stored in PostgreSQL with an atomic claim, stale-run recovery, and bounded retries for transient AI failures.
- Parsed output is returned by `GET /resumes/{id}/parsed`; the same evidence powers search-query generation, matching, and cover letters.

**Frontend**
- Upload card with drag/drop and file validation; resume list with parse status.
- `ProcessingTracker` stepper: after parsing completes it automatically starts a job-discovery run, shows live counters and the top matches, and can be collapsed.
- Parsed-resume view grouped by skills, experience, education, and contact details, plus resume preview and download.

### 3. Job discovery

**Backend**
- AI generates targeted search phrases from the parsed resume (skills, titles, seniority) with bounded/deduplicated output.
- Listings come from two search providers plus Gmail ingestion:
  - **Himalayas** (`himalayas.app` search API)
  - **Jobicy** (`jobicy.com` jobs API)
  - **Gmail** job-alert email (see below)
- Provider adapters normalize listings into one schema; everything is upserted into a shared `jobs` table keyed by `provider + external_id`, preserving the provider payload in `raw`.
- Discovery runs use the same `PENDING → PROCESSING → COMPLETED/FAILED` lifecycle as resume parsing, with atomic claiming, stale recovery, and retry-on-transient-failure.
- Endpoints: start a run for a resume, poll run status, list the ranked recommended feed.

**Frontend**
- Jobs page runs discovery for the newest parsed resume and polls progress until it settles.
- Recommended feed shows match score and evidence, with **Save** → **In tracker** state; already-tracked jobs stay visible instead of disappearing.
- Job detail page renders the listing and its match breakdown.

### 4. AI job matching

**Backend**
- For each candidate job, Groq evaluates the resume evidence against the listing and returns a **0–100 relevance score**, matching skills, missing skills, and a short rationale.
- Match rows are stored per `(user, job, resume)` and refreshed on new runs.
- `GET /jobs/matches/{job_id}` returns the evidence shown on the job detail page.

**Frontend**
- Score badges and skill chips on recommendations and job detail; only real parsed data is displayed.

### 5. Gmail job ingestion

**Backend**
- OAuth 2.0 connection with the read-only scope `gmail.readonly`, `access_type=offline`, and forced consent so a refresh token is always returned.
- Only the refresh token is stored, encrypted with Fernet (`TOKEN_ENCRYPTION_KEY`); access tokens are minted per request.
- One structured AI call classifies each candidate email into exactly one category and extracts jobs **only** for `job_alert` mail. A job is kept only when its title exists and its application URL appears verbatim in the email.
- `external_id = "{message_id}:{index}"` deduplicates messages and allows multiple jobs per email; processed message IDs are tracked.
- Sync runs mirror the discovery lifecycle (`PENDING/PROCESSING/COMPLETED/FAILED`) with counters for messages found/processed, jobs extracted/stored, and matches created, plus retries and a 15-minute stale sweep.
- Disconnect revokes the token at Google (best effort) and deletes the local connection.

**Frontend**
- Settings Gmail card: connection status, connect/reconnect, disconnect, **Sync now**, and the latest run's counters.
- Optional Gmail prompt on Overview; results land in the same recommended feed.

### 6. Application tracking

**Backend**
- Statuses: **SAVED, APPLIED, INTERVIEW, REJECTED, OFFER**, plus applied date, application URL and notes (up to 10,000 characters).
- One application per `(user_id, job_id)` enforced by a unique constraint; inserts use `ON CONFLICT DO NOTHING` and a duplicate save returns 409 instead of creating a second row.
- Every read and write filters by `user_id`; cross-user IDs return 404.
- Endpoints cover list, save-by-job, get-by-job, get, patch, and delete, and feed per-user application counts into stats.

**Frontend**
- Applications page: stat tiles double as status filters over a compact row list linking to each detail page.
- Detail page: header with status pill and actions; a **view-only** Details card that switches to edit mode for status pills, applied date, URL and notes; Remove lives in edit mode behind a confirmation.
- Saving a job from Jobs/Overview shows an inline confirmation with an **Open tracker** link while keeping the job visible as "In tracker".

### 7. AI cover letters

**Backend**
- One cover letter per application (`PRIMARY KEY application_id`, cascade delete).
- Generation is **explicit only**: `POST /applications/{id}/cover-letter/generate`. The prompt receives only resume evidence and the job listing, and forbids inventing employers, achievements, metrics, technologies, or degrees. Missing resume evidence raises a 422 instead of fabricating.
- Drafts are capped at **6,000 characters** and stored; edits are saved with `PUT` (last write wins) and `GET` returns the stored letter or `null`.
- Ownership is checked on every cover-letter call.

**Frontend**
- Editor embedded on the application detail page: generate/regenerate, free editing, unsaved-change warning before regeneration and on unload, word/character count, save/discard, copy, and download as `.txt`.

### 8. Google Calendar

**Backend**
- Separate OAuth connection with the `calendar.events` scope, sharing the Google client and a signed `state` value; only the encrypted refresh token is stored.
- Connect reuses an existing Gmail grant (`include_granted_scopes`, existing refresh token) and verifies that calendar access was actually granted before saving.
- Events are local `calendar_events` rows linked to an owned application:
  - `INTERVIEW` or `REMINDER`
  - title, start time, duration (5–1440 minutes), location, notes
  - Google event ID once synced
- Writes go to Google **first**; if the Calendar API fails, nothing is stored locally. Updates are pushed before the row changes; deletes are idempotent (a 404 at Google is fine).
- `invalid_grant` marks the connection revoked and returns a reconnect-required error. Disconnect revokes at Google, then removes the local row.
- Upcoming interviews/reminders for the next 30 days are exposed for the dashboard.

**Frontend**
- Settings Calendar card: status, connect/reconnect, disconnect, and revoked-access messaging, side by side with Gmail.
- Application detail: a schedule card lists the application's events and reveals a compact add form only when **Add** is clicked; scheduling is blocked with a Settings link when the calendar isn't connected.
- Overview: "Upcoming interviews & reminders" card linking back to each application.
- Nothing is created or modified without an explicit user action.

### 9. Dashboard analytics

**Backend**
- `GET /api/v1/stats` returns per-user aggregates:
  - resumes: total / analyzed / pending / processing / failed
  - discovery: jobs discovered, runs, last run
  - matches: total, relevant, high relevance, average and top score
  - applications: totals per status

**Frontend**
- Overview "Search health" (gauge + split bars + metrics) and an application pipeline bar, all driven by real stats.
- Processing tracker surfaces the live resume → discovery pipeline above recommendations.

---

## Architecture

```text
┌────────────────────────────┐        HTTPS / JSON        ┌────────────────────────────┐
│  Next.js 16 (App Router)   │ ─────────────────────────► │  FastAPI (app/api/v1)      │
│  React 19 · TypeScript     │ ◄───────────────────────── │  JWT auth · Pydantic       │
│  Tailwind 4 · lucide-react │                            └────────────┬───────────────┘
└────────────────────────────┘                                         │
                                                                       ├── PostgreSQL (Supabase)
                                                                       ├── Supabase Storage (resumes, private bucket)
                                                                       ├── Groq (parse, queries, matching, email, letters)
                                                                       └── Google APIs (Gmail readonly, Calendar events)
                                                                                  ▲
                                                              ┌───────────────────┴───────────────────┐
                                                              │  Celery worker + beat (Redis broker)  │
                                                              │  resume parsing · discovery · Gmail   │
                                                              │  recovery sweeps                      │
                                                              └───────────────────────────────────────┘
```

- PostgreSQL is the source of truth for all state; Redis only transports tasks and short-lived results.
- Long-running work never blocks a request: uploads, discovery, and Gmail sync enqueue Celery tasks and the frontend polls status endpoints.
- The API is versioned under `/api/v1`; interactive docs at `/docs`.

---

## Tech stack

| Layer | Technologies |
|---|---|
| Frontend | Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS 4, lucide-react |
| Backend | FastAPI, Uvicorn, Pydantic 2, pydantic-settings |
| Database | PostgreSQL (Supabase), psycopg 3 + connection pool |
| Storage | Supabase Storage (private bucket) |
| AI | Groq (resume parsing, query generation, matching, email extraction, cover letters) |
| Background tasks | Celery 5 + Redis (worker and beat) |
| Auth | JWT (HS256), Argon2id, PyJWT |
| Integrations | Google OAuth 2.0 — Gmail (read-only), Google Calendar (events) |
| Document parsing | pypdf (PDF), python-docx (DOCX) |
| Deployment | Vercel (frontend), Render (API + workers) |
| Quality | Ruff, pytest (journey-level fake-DB tests), ESLint, `tsc` |

---

## API reference

Base URL: `/api/v1`. All endpoints except auth, OAuth callbacks, and health require `Authorization: Bearer <token>`.

| Module | Method + path | Purpose |
|---|---|---|
| **Auth** | `POST /auth/register` | Create an account |
| | `POST /auth/login` | Exchange credentials for a JWT |
| | `GET /auth/me` | Current user |
| | `POST /auth/logout` | Logout acknowledgement |
| **Resumes** | `POST /resumes` | Upload PDF/DOCX (≤10 MB) |
| | `GET /resumes` | List resumes with parse status |
| | `GET /resumes/{id}` | Resume metadata |
| | `POST /resumes/{id}/parse` | Queue AI parsing |
| | `GET /resumes/{id}/parsed` | Structured parsed data |
| | `PATCH /resumes/{id}` | Update the resume description |
| | `DELETE /resumes/{id}` | Delete resume metadata and stored file |
| | `GET /resumes/{id}/download` | Stream the stored file |
| **Jobs** | `POST /jobs/discover` | Start a discovery run for a parsed resume |
| | `GET /jobs/discovery/{run_id}` | Run status and counters |
| | `GET /jobs/recommended` | Ranked recommendations with scores |
| | `GET /jobs/matches/{job_id}` | Match evidence for one job |
| | `GET /jobs/{job_id}` | Job detail |
| **Stats** | `GET /stats` | Per-user resumes, discovery, matches, applications |
| **Gmail** | `GET /gmail/connect` | Google consent URL |
| | `GET /gmail/callback` | OAuth redirect target |
| | `GET /gmail/status` | Connection status |
| | `DELETE /gmail/connection` | Revoke and disconnect |
| | `POST /gmail/sync` | Start an ingestion run |
| | `GET /gmail/sync/status` | Latest run and counters |
| **Applications** | `GET /applications` | List (with status stats) |
| | `POST /applications/jobs/{job_id}` | Save a job to the tracker |
| | `GET /applications/jobs/{job_id}` | Lookup by job |
| | `GET /applications/{id}` | Application detail |
| | `PATCH /applications/{id}` | Status, applied date, URL, notes |
| | `DELETE /applications/{id}` | Remove from tracker |
| | `GET /applications/{id}/cover-letter` | Stored letter or `null` |
| | `PUT /applications/{id}/cover-letter` | Save edits |
| | `POST /applications/{id}/cover-letter/generate` | AI draft (explicit) |
| **Calendar** | `GET /calendar/connect` | Google consent URL |
| | `GET /calendar/callback` | OAuth redirect target |
| | `GET /calendar/status` | Connection status |
| | `DELETE /calendar/connection` | Revoke and disconnect |
| | `GET /calendar/events/upcoming` | Next 30 days (dashboard) |
| | `GET /calendar/events/application/{id}` | Events for one application |
| | `POST /calendar/events/application/{id}` | Create interview/reminder |
| | `PATCH /calendar/events/{id}` | Update event (local + Google) |
| | `DELETE /calendar/events/{id}` | Delete event (local + Google) |
| **Health** | `GET /api/v1/health` | Liveness |

---

## Data model

Schema lives in [`backend/database/schema.sql`](backend/database/schema.sql); ordered changes are in [`backend/database/migrations`](backend/database/migrations).

| Table | Purpose / key constraints |
|---|---|
| `users` | Accounts; Argon2 password hash, unique email |
| `resumes` | Uploaded files + storage path, parse status and parsed JSON |
| `jobs` | Normalized listings; unique `(provider, external_id)`, raw provider payload |
| `job_discovery_runs` | Discovery lifecycle and counters per resume/user |
| `job_matches` | Per-user/job/resume relevance score, matching and missing skills, summary |
| `gmail_connections` | Encrypted refresh token, scope, revocation timestamp (one per user) |
| `gmail_sync_runs` | Sync lifecycle and ingestion counters |
| `gmail_processed_messages` | Message-level deduplication |
| `applications` | Tracked jobs; unique `(user_id, job_id)`, status check, applied date, URL, notes |
| `cover_letters` | One per application (`application_id` PK), cascade delete |
| `calendar_connections` | Encrypted calendar refresh token, scope, revocation timestamp |
| `calendar_events` | Interview/reminder rows linked to an application, optional Google event ID |

Migrations `001`–`010` cover auth, resumes/storage, parsing, discovery, match details, Gmail connection/ingestion, applications, cover letters, and calendar. There is **no automatic migration runner** — apply migrations (and the matching `schema.sql`) before starting the backend.

---

## Background processing

- **Celery tasks:** resume parsing, job discovery, Gmail sync; beat runs a resume-parsing recovery sweep every 60 seconds.
- **Reliable delivery:** `task_acks_late`, `task_reject_on_worker_lost`, and `worker_prefetch_multiplier=1`; broker publish retries ride out short Redis/DNS outages.
- **Idempotency:** status is claimed atomically in PostgreSQL before work starts, so duplicate deliveries cannot process the same resume/run twice; stale claims are recovered.
- **Retries:** transient AI/network/provider errors retry with bounded attempts; permanent failures (auth revoked, invalid input) are marked `FAILED` with a readable error.
- **Frontend polling:** the UI follows `PENDING/PROCESSING` runs on an interval and stops when they settle.

---

## Security and privacy

- JWT bearer auth on every protected route; all resource queries filter by `user_id`, and cross-user access returns 404 rather than leaking existence.
- Argon2id password hashing; secrets come from the environment and are never committed.
- Google refresh tokens encrypted at rest with Fernet; access tokens are never persisted or logged; OAuth `state` is a short-lived signed JWT bound to the purpose.
- Gmail is **read-only** (`gmail.readonly`): Northline never sends, edits, or deletes mail.
- Calendar events are written only on explicit create/update/delete requests, and only for applications the user owns.
- Resume uploads validate MIME type, extension, size, and magic bytes; storage buckets are private and files are only served through authenticated API routes.
- AI generation is grounded in resume evidence; prompts forbid inventing experience, and cover-letter generation refuses when there is no evidence.
- CORS is restricted to configured frontend origins.

---

## Project structure
| `users` | Accounts; Argon2 password hash, unique email |
| `resumes` | Uploaded files + storage path, parse status and parsed JSON |
| `jobs` | Normalized listings; unique `(provider, external_id)`, raw provider payload |
| `job_discovery_runs` | Discovery lifecycle and counters per resume/user |
| `job_matches` | Per-user/job/resume relevance score, matching and missing skills, summary |
| `gmail_connections` | Encrypted refresh token, scope, revocation timestamp (one per user) |
| `gmail_sync_runs` | Sync lifecycle and ingestion counters |
| `gmail_processed_messages` | Message-level deduplication |
| `applications` | Tracked jobs; unique `(user_id, job_id)`, status check, applied date, URL, notes |
| `cover_letters` | One per application (`application_id` PK), cascade delete |
| `calendar_connections` | Encrypted calendar refresh token, scope, revocation timestamp |
| `calendar_events` | Interview/reminder rows linked to an application, optional Google event ID |

Migrations `001`–`010` cover auth, resumes/storage, parsing, discovery, match details, Gmail connection/ingestion, applications, cover letters, and calendar. There is **no automatic migration runner** — apply migrations (and the matching `schema.sql`) before starting the backend.

---

## Background processing

- **Celery tasks:** resume parsing, job discovery, Gmail sync; beat runs a resume-parsing recovery sweep every 60 seconds.
- **Reliable delivery:** `task_acks_late`, `task_reject_on_worker_lost`, and `worker_prefetch_multiplier=1`; broker publish retries ride out short Redis/DNS outages.
- **Idempotency:** status is claimed atomically in PostgreSQL before work starts, so duplicate deliveries cannot process the same resume/run twice; stale claims are recovered.
- **Retries:** transient AI/network/provider errors retry with bounded attempts; permanent failures (auth revoked, invalid input) are marked `FAILED` with a readable error.
- **Frontend polling:** the UI follows `PENDING/PROCESSING` runs on an interval and stops when they settle.

---

## Security and privacy

- JWT bearer auth on every protected route; all resource queries filter by `user_id`, and cross-user access returns 404 rather than leaking existence.
- Argon2id password hashing; secrets come from the environment and are never committed.
- Google refresh tokens encrypted at rest with Fernet; access tokens are never persisted or logged; OAuth `state` is a short-lived signed JWT bound to the purpose.
- Gmail is **read-only** (`gmail.readonly`): Northline never sends, edits, or deletes mail.
- Calendar events are written only on explicit create/update/delete requests, and only for applications the user owns.
- Resume uploads validate MIME type, extension, size, and magic bytes; storage buckets are private and files are only served through authenticated API routes.
- AI generation is grounded in resume evidence; prompts forbid inventing experience, and cover-letter generation refuses when there is no evidence.
- CORS is restricted to configured frontend origins.

---

## Project structure

```text
northline/
├── backend/
│   ├── app/
│   │   ├── api/v1/            # Versioned router + health endpoints
│   │   ├── core/              # Config, DB pool, JWT middleware, crypto, Google OAuth helper
│   │   ├── modules/
│   │   │   ├── auth/          # Register / login / me
│   │   │   ├── resumes/       # Upload, storage, parsing lifecycle
│   │   │   ├── jobs/          # Discovery, providers, matching, recommendations
│   │   │   ├── gmail/         # OAuth, email extraction, sync service
│   │   │   ├── applications/  # Tracker CRUD + AI cover letters
│   │   │   ├── calendar/      # OAuth, local events, Google Calendar sync
│   │   │   └── stats/         # Aggregate dashboard counters
│   │   ├── ai/                # Groq client and structured generation
│   │   └── workers/           # Celery app, tasks, locks, recovery
│   ├── database/              # schema.sql + migrations 001–010
│   ├── tests/                 # pytest suite (fake DB, route and service tests)
│   └── README.md
├── frontend/
│   ├── src/app/               # App Router: (auth), (dashboard), routes
│   ├── src/components/        # Domain components (overview, jobs, resumes, applications, calendar, ...)
│   ├── src/lib/api/           # Typed API client + error handling
│   └── README.md
├── docs/                      # Architecture, database, API, deployment, environment
├── scripts/                   # Operational utilities
├── backend/
│   ├── app/
│   │   ├── api/v1/            # Versioned router + health endpoints
│   │   ├── core/              # Config, DB pool, JWT middleware, crypto, Google OAuth helper
│   │   ├── modules/
│   │   │   ├── auth/          # Register / login / me
│   │   │   ├── resumes/       # Upload, storage, parsing lifecycle
│   │   │   ├── jobs/          # Discovery, providers, matching, recommendations
│   │   │   ├── gmail/         # OAuth, email extraction, sync service
│   │   │   ├── applications/  # Tracker CRUD + AI cover letters
│   │   │   ├── calendar/      # OAuth, local events, Google Calendar sync
│   │   │   └── stats/         # Aggregate dashboard counters
│   │   ├── ai/                # Groq client and structured generation
│   │   └── workers/           # Celery app, tasks, locks, recovery
│   ├── database/              # schema.sql + migrations 001–010
│   ├── tests/                 # pytest suite (fake DB, route and service tests)
│   └── README.md
├── frontend/
│   ├── src/app/               # App Router: (auth), (dashboard), routes
│   ├── src/components/        # Domain components (overview, jobs, resumes, applications, calendar, ...)
│   ├── src/lib/api/           # Typed API client + error handling
│   └── README.md
├── docs/                      # Architecture, database, API, deployment, environment
├── scripts/                   # Operational utilities
└── README.md
```

---

## Getting started
---

## Getting started

### Prerequisites

- Python 3.13+
- Node.js and npm
- Supabase project (PostgreSQL + Storage)
- Supabase project (PostgreSQL + Storage)
- Redis instance
- Groq API key
- Google Cloud OAuth client (for Gmail and Calendar)
- Google Cloud OAuth client (for Gmail and Calendar)

### Backend
### Backend

```bash
cd backend
cp .env.example .env
# Fill in DATABASE_URL, REDIS_URL, SUPABASE_*, GROQ_API_KEY,
# JWT_SECRET_KEY, TOKEN_ENCRYPTION_KEY, GMAIL_CLIENT_ID/SECRET, CORS_ORIGINS, FRONTEND_URL
```

Install dependencies and apply the schema/migrations to PostgreSQL:
Install dependencies and apply the schema/migrations to PostgreSQL:

```bash
pip install uv
pip install uv
uv sync
# apply database/schema.sql or database/migrations/*.sql in order (001 → 010)
# apply database/schema.sql or database/migrations/*.sql in order (001 → 010)
```

Start the API, worker, and beat (three processes):
Start the API, worker, and beat (three processes):

```bash
uv run uvicorn app.main:app --reload
uv run celery -A app.workers.celery_app:celery_app worker --pool=solo --loglevel=info
uv run celery -A app.workers.celery_app:celery_app beat --loglevel=info
```

Or run all three with Docker (hosted Postgres, Redis and Storage — no database container):

```bash
cd backend
docker compose up --build    # API on :8000, plus worker and beat
```

The API and worker/beat share `backend/Dockerfile`; deployment with Docker, Compose or the Render blueprint is covered in [backend/docs/deployment.md](backend/docs/deployment.md).

API docs: [http://localhost:8000/docs](http://localhost:8000/docs)

Google OAuth redirect URIs to register for local development:
Google OAuth redirect URIs to register for local development:

```text
http://localhost:8000/api/v1/gmail/callback
http://localhost:8000/api/v1/calendar/callback
```
```text
http://localhost:8000/api/v1/gmail/callback
http://localhost:8000/api/v1/calendar/callback
```

### Frontend
### Frontend

```bash
cd frontend
npm install
cp .env.example .env.local
# set NEXT_PUBLIC_API_URL=http://localhost:8000
# set NEXT_PUBLIC_API_URL=http://localhost:8000
npm run dev
```

Open [http://localhost:3000](http://localhost:3000).

---
---

## Testing and code quality
## Testing and code quality

```bash
# Backend
# Backend
cd backend
uv run pytest
uv run ruff check .
uv run ruff format --check .

# Frontend
cd frontend
npm run lint
npx tsc --noEmit
```

The pytest suite covers auth, resume upload/parsing, discovery and provider normalization, matching, Gmail OAuth/ingestion, application CRUD, cover letters, calendar OAuth/events, stats, and error paths.

---

## Environment variables

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection string (Supabase) |
| `REDIS_URL` | Celery broker and result backend |
| `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY` | Storage access (classic `SUPABASE_ANON_KEY` / `SUPABASE_SERVICE_ROLE_KEY` aliases accepted) |
| `GROQ_API_KEY`, `GROQ_MODEL` | AI parsing, matching, extraction, letters |
| `JWT_SECRET_KEY`, `JWT_ALGORITHM`, `JWT_EXPIRE_MINUTES` | Authentication tokens |
| `TOKEN_ENCRYPTION_KEY` | Fernet key for encrypted Google refresh tokens |
| `GMAIL_CLIENT_ID`, `GMAIL_CLIENT_SECRET`, `GMAIL_REDIRECT_URI` | Shared Google OAuth client (Gmail + Calendar) |
| `GMAIL_SYNC_DAYS`, `GMAIL_SYNC_MAX_MESSAGES`, `GMAIL_SYNC_MAX_PAGES`, `GMAIL_SYNC_MAX_ATTEMPTS` | Gmail ingestion bounds |
| `CORS_ORIGINS` | Allowed frontend origins (JSON array) |
| `FRONTEND_URL` | Where OAuth callbacks redirect |
| `NEXT_PUBLIC_API_URL` (frontend) | Backend base URL |

Generate the token encryption key with:

```bash
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

---


---

## Deployment

- **Frontend:** Vercel — [https://northline-amber.vercel.app](https://northline-amber.vercel.app)
- **API:** Render — [https://northline-prcx.onrender.com](https://northline-prcx.onrender.com)
- **API docs:** [https://northline-prcx.onrender.com/docs](https://northline-prcx.onrender.com/docs)

For deployed Google OAuth, register these redirect URIs (they are derived from `GMAIL_REDIRECT_URI`):

```text
https://<api-host>/api/v1/gmail/callback
https://<api-host>/api/v1/calendar/callback
```

Run at least one Celery worker and one beat scheduler alongside the API; without them resumes, discovery, and Gmail sync remain queued.

### Docker

The backend ships as one image (`backend/Dockerfile`) used for both the API and the Celery worker/beat. Supabase hosts the database and storage, and Redis is external, so no database container is needed.

```bash
cd backend
cp .env.example .env
docker compose up --build          # API :8000 + worker + beat
```

Or, individually:

```bash
docker build -t northline-backend .
docker run --env-file .env -p 8000:8000 northline-backend                    # API
docker run --env-file .env northline-backend \
  celery -A app.workers.celery_app:celery_app worker --pool=solo             # Worker
docker run --env-file .env northline-backend \
  celery -A app.workers.celery_app:celery_app beat                           # Beat
```

`render.yaml` at the repository root deploys all three services on Render from that same image. Full steps, the environment matrix and the Google OAuth setup are in [backend/docs/deployment.md](backend/docs/deployment.md).

---

## Documentation

- [Backend documentation](backend/README.md)
- [Frontend documentation](frontend/README.md)
- [Architecture](docs/architecture.md)
- [Database](docs/database.md)
- [API reference](docs/api.md)
- [Deployment](docs/deployment.md)
- [Environment variables](docs/environment.md)

## License

No license has been specified yet.

