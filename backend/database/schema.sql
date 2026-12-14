-- Extensions
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS vector;

-- Users table
CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Resumes table
CREATE TABLE resumes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    file_name TEXT NOT NULL,
    file_type TEXT NOT NULL,
    file_size BIGINT NOT NULL,
    description TEXT,
    parse_status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK (parse_status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED')),
    parsed_data JSONB,
    parse_error TEXT,
    parsed_at TIMESTAMPTZ,
    parse_started_at TIMESTAMPTZ,
    parse_attempts INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Index for finding resumes by user
CREATE INDEX idx_resumes_user_id ON resumes(user_id);

-- Index for finding resumes by user and creation date
CREATE INDEX idx_resumes_user_created ON resumes(user_id, created_at DESC);

-- Index for parsing recovery/worker polling
CREATE INDEX idx_resumes_parse_status ON resumes(parse_status);

-- Jobs table: normalized job listings shared across all users.
-- One row per provider listing; upserts use ON CONFLICT (provider, external_id).
CREATE TABLE jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider TEXT NOT NULL,
    external_id TEXT NOT NULL,
    title TEXT NOT NULL,
    company TEXT,
    location TEXT,
    description TEXT,
    employment_type TEXT NOT NULL DEFAULT 'other'
        CHECK (employment_type IN ('full_time', 'part_time', 'contract',
                                   'internship', 'temporary', 'apprenticeship', 'other')),
    salary_min NUMERIC(12, 2),
    salary_max NUMERIC(12, 2),
    currency TEXT,
    salary_period TEXT
        CHECK (salary_period IS NULL
               OR salary_period IN ('year', 'month', 'week', 'day', 'hour')),
    application_url TEXT NOT NULL,
    posted_at TIMESTAMPTZ,
    raw JSONB NOT NULL DEFAULT '{}'::jsonb,
    first_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT jobs_provider_external_id_key UNIQUE (provider, external_id)
);

-- Recent jobs for feeds and new-job detection
CREATE INDEX idx_jobs_created_at ON jobs(created_at DESC);

-- Job discovery runs: per-user discovery execution status and results.
-- Lifecycle: PENDING -> PROCESSING -> COMPLETED | FAILED (source of truth for
-- retry/recovery, same pattern as resume parsing).
CREATE TABLE job_discovery_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    resume_id UUID REFERENCES resumes(id) ON DELETE SET NULL,
    status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED')),
    queries JSONB,
    jobs_found INTEGER NOT NULL DEFAULT 0,
    matches_created INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_job_discovery_runs_user_created ON job_discovery_runs(user_id, created_at DESC);

-- Supports startup recovery and worker polling (mirrors idx_resumes_parse_status)
CREATE INDEX idx_job_discovery_runs_status ON job_discovery_runs(status);

-- Job matches: user-specific AI relevance results for shared jobs.
-- One current match per user per job; re-evaluation updates the same row.
CREATE TABLE job_matches (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    job_id UUID NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    resume_id UUID REFERENCES resumes(id) ON DELETE SET NULL,
    relevance_score NUMERIC(5, 4) NOT NULL
        CHECK (relevance_score >= 0 AND relevance_score <= 1),
    relevance_summary TEXT,
    matching_skills JSONB NOT NULL DEFAULT '[]'::jsonb,
    missing_skills JSONB NOT NULL DEFAULT '[]'::jsonb,
    experience_assessment TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT job_matches_user_job_key UNIQUE (user_id, job_id)
);

-- Personalized job feed, best matches first
CREATE INDEX idx_job_matches_user_score ON job_matches(user_id, relevance_score DESC);

-- Gmail OAuth connections: one per user. Only the encrypted refresh token is-- stored; reconnect updates the existing row.
CREATE TABLE gmail_connections (
    user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    encrypted_refresh_token TEXT NOT NULL,
    scope TEXT NOT NULL,
    last_synced_at TIMESTAMPTZ,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- Gmail synchronization runs: lifecycle mirrors job_discovery_runs.
CREATE TABLE gmail_sync_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'PENDING'
        CHECK (status IN ('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED')),
    messages_found INTEGER NOT NULL DEFAULT 0,
    messages_processed INTEGER NOT NULL DEFAULT 0,
    jobs_extracted INTEGER NOT NULL DEFAULT 0,
    jobs_stored INTEGER NOT NULL DEFAULT 0,
    matches_created INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_gmail_sync_runs_user_created ON gmail_sync_runs(user_id, created_at DESC);
CREATE INDEX idx_gmail_sync_runs_status ON gmail_sync_runs(status);

-- Message-level idempotency: an email is classified at most once per user.
CREATE TABLE gmail_processed_messages (
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    message_id TEXT NOT NULL,
    classification TEXT NOT NULL,
    jobs_extracted INTEGER NOT NULL DEFAULT 0,
    processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (user_id, message_id)
);

CREATE TABLE applications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    job_id UUID NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'SAVED'
        CHECK (status IN ('SAVED', 'APPLIED', 'INTERVIEW', 'REJECTED', 'OFFER')),
    applied_at DATE,
    notes TEXT,
    application_url TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT applications_user_job_key UNIQUE (user_id, job_id)
);

CREATE INDEX idx_applications_user_status ON applications(user_id, status, updated_at DESC);

CREATE TABLE cover_letters (
    application_id UUID PRIMARY KEY REFERENCES applications(id) ON DELETE CASCADE,
    content TEXT NOT NULL,
    generated_at TIMESTAMPTZ,
    edited_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE calendar_connections (
    user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    encrypted_refresh_token TEXT NOT NULL,
    scope TEXT NOT NULL,
    revoked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE calendar_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    application_id UUID NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('INTERVIEW', 'REMINDER')),
    title TEXT NOT NULL,
    starts_at TIMESTAMPTZ NOT NULL,
    duration_minutes INTEGER NOT NULL DEFAULT 60 CHECK (duration_minutes BETWEEN 5 AND 1440),
    location TEXT,
    notes TEXT,
    google_event_id TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX idx_calendar_events_user_start ON calendar_events(user_id, starts_at);
CREATE INDEX idx_calendar_events_application ON calendar_events(application_id);

CREATE TABLE resume_files (
    resume_id UUID PRIMARY KEY REFERENCES resumes(id) ON DELETE CASCADE,
    content BYTEA NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
