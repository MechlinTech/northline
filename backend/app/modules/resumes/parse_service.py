"""Database-backed resume parsing orchestration.

Parsing jobs are persisted on the ``resumes`` table. The status column is the
source of truth, which means a job survives process restarts and can be
recovered/re-queued on startup. A conditional ``UPDATE`` claims a job, providing
concurrency protection when multiple requests or workers try to parse the same
resume.
"""

from __future__ import annotations

import json

from psycopg.types.json import Jsonb

from app.core.database import get_db_connection
from app.modules.resumes.parsing import (
    ResumeParsingError,
    extract_text,
    parse_resume_text,
)
from app.modules.resumes.schemas import ParseStatus


class ParseInProgressError(Exception):
    """Raised when parsing is already running for a resume."""


_PARSE_COLUMNS = "id, parse_status, parsed_data, parse_error, parsed_at, parse_attempts"


def _parse_row_to_dict(row) -> dict | None:
    if row is None:
        return None

    parsed_data = row[2]
    if isinstance(parsed_data, str):
        try:
            parsed_data = json.loads(parsed_data)
        except json.JSONDecodeError:
            parsed_data = None

    return {
        "resume_id": str(row[0]),
        "status": row[1],
        "parsed_data": parsed_data,
        "error": row[3],
        "parsed_at": row[4].isoformat() if row[4] else None,
        "attempts": row[5] or 0,
    }


class ResumeParsingService:
    """Extract and persist structured data from stored resume files."""

    def request_parse(self, user_id: str, resume_id: str) -> dict:
        """Mark a resume for parsing and return its current parse state.

        Raises ``ValueError`` when the resume does not exist or is not owned by
        the user, and :class:`ParseInProgressError` when a parse is already
        running. Completed resumes may be re-parsed.
        """

        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                UPDATE resumes
                SET parse_status = %s,
                    parse_error = NULL,
                    parse_started_at = NULL,
                    updated_at = now()
                WHERE id = %s AND user_id = %s AND parse_status <> %s
                RETURNING id, parse_status, parsed_data, parse_error, parsed_at, parse_attempts
                """,
                (
                    ParseStatus.PENDING.value,
                    resume_id,
                    user_id,
                    ParseStatus.PROCESSING.value,
                ),
            )
            row = cur.fetchone()

            if row is None:
                cur.execute(
                    "SELECT parse_status FROM resumes WHERE id = %s AND user_id = %s",
                    (resume_id, user_id),
                )
                existing = cur.fetchone()
                conn.commit()
                if existing is None:
                    raise ValueError("Resume not found or access denied")
                raise ParseInProgressError("Resume parsing is already in progress")

            conn.commit()

        return _parse_row_to_dict(row)

    def get_parsed_resume(self, user_id: str, resume_id: str) -> dict:
        """Return parsing status and structured data for an owned resume."""

        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {_PARSE_COLUMNS}
                FROM resumes
                WHERE id = %s AND user_id = %s
                """,
                (resume_id, user_id),
            )
            row = cur.fetchone()

        if row is None:
            raise ValueError("Resume not found or access denied")

        return _parse_row_to_dict(row)

    def _claim_job(self, resume_id: str) -> tuple[str, str] | None:
        """Atomically transition a queued/failed job to ``PROCESSING``."""

        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                UPDATE resumes
                SET parse_status = %s,
                    parse_attempts = parse_attempts + 1,
                    parse_error = NULL,
                    parse_started_at = now(),
                    updated_at = now()
                WHERE id = %s AND parse_status IN (%s, %s)
                RETURNING file_type, file_name
                """,
                (
                    ParseStatus.PROCESSING.value,
                    resume_id,
                    ParseStatus.PENDING.value,
                    ParseStatus.FAILED.value,
                ),
            )
            row = cur.fetchone()
            conn.commit()

        if row is None:
            return None
        return str(row[0]), str(row[1])

    def _load_content(self, resume_id: str) -> bytes:
        """Read the stored file bytes; parsing jobs are app-wide, not per user."""

        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(
                "SELECT content FROM resume_files WHERE resume_id = %s",
                (resume_id,),
            )
            row = cur.fetchone()

        if row is None:
            raise ResumeParsingError("Stored resume file not found")
        return bytes(row[0])

    def _mark_completed(self, resume_id: str, parsed_data: dict) -> None:
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                UPDATE resumes
                SET parse_status = %s,
                    parsed_data = %s,
                    parse_error = NULL,
                    parsed_at = now(),
                    parse_started_at = NULL,
                    updated_at = now()
                WHERE id = %s
                """,
                (ParseStatus.COMPLETED.value, Jsonb(parsed_data), resume_id),
            )
            conn.commit()

    def _mark_failed(self, resume_id: str, error: str) -> None:
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                UPDATE resumes
                SET parse_status = %s,
                    parse_error = %s,
                    parse_started_at = NULL,
                    updated_at = now()
                WHERE id = %s
                """,
                (ParseStatus.FAILED.value, error[:2000], resume_id),
            )
            conn.commit()

    def parse_resume(self, resume_id: str) -> dict | None:
        """Run one parsing job.

        This method is safe to use as a background task: it claims the job
        atomically, records success/failure in the database, and never raises
        for expected parsing failures.
        """

        claimed = self._claim_job(resume_id)
        if claimed is None:
            # Another worker/request already claimed or completed this job.
            return None

        file_type, file_name = claimed

        try:
            content = self._load_content(resume_id)
            text = extract_text(content, file_type, file_name)
            parsed = parse_resume_text(text)
            parsed_data = parsed.model_dump(mode="json")
            self._mark_completed(resume_id, parsed_data)
            return parsed_data
        except Exception as exc:
            self._mark_failed(resume_id, str(exc))
            return None

    def recover_incomplete_jobs(self) -> list[str]:
        """Return resume IDs that need parsing after an application restart.

        Jobs left in ``PROCESSING`` for longer than 15 minutes are considered
        stale and reset to ``PENDING``. Queued ``PENDING`` jobs are returned as
        well so the caller can re-schedule them.
        """

        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                UPDATE resumes
                SET parse_status = %s,
                    parse_started_at = NULL,
                    updated_at = now()
                WHERE parse_status = %s
                  AND (parse_started_at IS NULL OR parse_started_at < now() - interval '15 minutes')
                RETURNING id
                """,
                (ParseStatus.PENDING.value, ParseStatus.PROCESSING.value),
            )
            recovered = [str(row[0]) for row in cur.fetchall()]

            cur.execute(
                "SELECT id FROM resumes WHERE parse_status = %s ORDER BY created_at",
                (ParseStatus.PENDING.value,),
            )
            pending = [str(row[0]) for row in cur.fetchall()]
            conn.commit()

        # Preserve order while removing duplicates.
        return list(dict.fromkeys([*recovered, *pending]))
