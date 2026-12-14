-- Migration: 011_add_resume_files
-- Description: Store uploaded resume bytes in PostgreSQL (replaces Supabase
--              Storage). Kept in its own table so resume metadata queries never
--              read the blobs.
-- Created: 2026-12-14

CREATE TABLE resume_files (
    resume_id UUID PRIMARY KEY REFERENCES resumes(id) ON DELETE CASCADE,
    content BYTEA NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

COMMENT ON TABLE resume_files IS 'Uploaded resume file bytes (one per resume)';
COMMENT ON COLUMN resume_files.resume_id IS 'Owning resume (cascade on delete)';
COMMENT ON COLUMN resume_files.content IS 'Raw file bytes (PDF or DOCX, max 10 MB)';
