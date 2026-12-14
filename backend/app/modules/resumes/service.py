from datetime import UTC, datetime

from app.core.database import get_db_connection
from app.modules.resumes.parse_service import ResumeParsingService
from app.modules.resumes.parsing import (
    ResumeParsingError,
    validate_resume_file,
)


def _validate_resume_file(
    content: bytes,
    declared_type: str,
    max_size: int = 10 * 1024 * 1024,
    file_name: str | None = None,
) -> str:
    """Validate resume file: type, size, extension, and magic bytes.

    Raises ``ValueError`` on failure and returns the canonical MIME type.
    """
    try:
        return validate_resume_file(
            content,
            declared_type,
            file_name=file_name,
            max_size=max_size,
        )
    except ResumeParsingError as exc:
        raise ValueError(str(exc)) from exc


def _row_to_dict(row) -> dict | None:
    """Map a resume row (id, user_id, file_name, file_type, file_size, ...)."""
    if row is None:
        return None
    parse_status = row[8] if len(row) > 8 else "PENDING"
    parse_error = row[9] if len(row) > 9 else None
    parsed_at = row[10] if len(row) > 10 else None
    return {
        "id": str(row[0]),
        "user_id": str(row[1]),
        "file_name": row[2],
        "file_type": row[3],
        "file_size": row[4],
        "description": row[5],
        "created_at": row[6].isoformat() if row[6] else None,
        "updated_at": row[7].isoformat() if row[7] else None,
        "parse_status": parse_status,
        "parse_error": parse_error,
        "parsed_at": parsed_at.isoformat() if parsed_at else None,
    }


class ResumeService:
    """Business logic for resume upload and management."""

    def __init__(self) -> None:
        self._parser = ResumeParsingService()

    def upload_resume(
        self,
        user_id: str,
        file_name: str,
        content: bytes,
        file_type: str,
        description: str | None = None,
    ) -> dict:
        """Upload a resume and persist metadata.

        Returns dict with resume metadata (including DB-generated ID and
        ``parse_status=PENDING``). Raises ValueError on validation failure.
        Raises RuntimeError on database failure.
        """
        # Validate the file and normalise its MIME type.
        file_type = _validate_resume_file(
            content, file_type, max_size=10 * 1024 * 1024, file_name=file_name
        )

        # Compute timestamps
        now_iso = datetime.now(UTC).isoformat()

        # Metadata row and bytes are written in one transaction, so a failure
        # leaves neither behind. New resumes start PENDING for the parser.
        try:
            with get_db_connection() as conn, conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO resumes (
                        id, user_id, file_name, file_type, file_size,
                        description, created_at, updated_at, parse_status
                    )
                    VALUES (gen_random_uuid(), %s, %s, %s, %s, %s, %s, %s, 'PENDING')
                    RETURNING id, user_id, file_name, file_type, file_size,
                              description, created_at, updated_at, parse_status,
                              parse_error, parsed_at
                    """,
                    (
                        user_id,
                        file_name,
                        file_type,
                        len(content),
                        description,
                        now_iso,
                        now_iso,
                    ),
                )
                row = cur.fetchone()
                cur.execute(
                    "INSERT INTO resume_files (resume_id, content) VALUES (%s, %s)",
                    (row[0], content),
                )
                conn.commit()
        except Exception as e:
            raise RuntimeError(f"Failed to save resume: {e}") from e

        return _row_to_dict(row)

    def parse_resume(self, resume_id: str) -> dict | None:
        """Run the shared parsing service for a resume (background-task safe)."""
        return self._parser.parse_resume(resume_id)

    def request_parse(self, user_id: str, resume_id: str) -> dict:
        """Queue a manual parse/retry for an owned resume."""
        return self._parser.request_parse(user_id, resume_id)

    def get_parsed_resume(self, user_id: str, resume_id: str) -> dict:
        """Return parsing status and structured data for an owned resume."""
        return self._parser.get_parsed_resume(user_id, resume_id)

    def recover_incomplete_jobs(self) -> list[str]:
        """Return parsing jobs that should be re-queued after startup."""
        return self._parser.recover_incomplete_jobs()

    def list_resumes(self, user_id: str) -> list[dict]:
        """List all resumes belonging to the authenticated user."""
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, user_id, file_name, file_type, file_size,
                       description, created_at, updated_at, parse_status,
                       parse_error, parsed_at
                FROM resumes
                WHERE user_id = %s
                ORDER BY created_at DESC
                """,
                (user_id,),
            )
            rows = cur.fetchall()

        return [_row_to_dict(row) for row in rows]

    def get_resume(self, user_id: str, resume_id: str) -> dict:
        """Retrieve metadata for a specific resume. Raises ValueError if not found or not owned."""
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, user_id, file_name, file_type, file_size,
                       description, created_at, updated_at, parse_status,
                       parse_error, parsed_at
                FROM resumes
                WHERE id = %s AND user_id = %s
                """,
                (resume_id, user_id),
            )
            row = cur.fetchone()

        if row is None:
            raise ValueError("Resume not found or access denied")

        return _row_to_dict(row)

    def get_resume_content(self, user_id: str, resume_id: str) -> bytes:
        """Return the stored file bytes for an owned resume."""
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT f.content
                FROM resume_files f
                JOIN resumes r ON r.id = f.resume_id
                WHERE r.id = %s AND r.user_id = %s
                """,
                (resume_id, user_id),
            )
            row = cur.fetchone()

        if row is None:
            raise ValueError("Resume file not found")

        return bytes(row[0])

    def update_description(self, user_id: str, resume_id: str, description: str | None) -> dict:
        """Update resume description. description can be a string or None (to clear it)."""
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(
                """
                UPDATE resumes
                SET description = %s, updated_at = now()
                WHERE id = %s AND user_id = %s
                RETURNING id, user_id, file_name, file_type, file_size,
                          description, created_at, updated_at, parse_status,
                          parse_error, parsed_at
                """,
                (description, resume_id, user_id),
            )
            row = cur.fetchone()
            conn.commit()

        if row is None:
            raise ValueError("Resume not found or access denied")

        return _row_to_dict(row)

    def delete_resume(self, user_id: str, resume_id: str) -> None:
        """Delete a resume; the file row is removed by the FK cascade."""
        with get_db_connection() as conn, conn.cursor() as cur:
            cur.execute(
                "DELETE FROM resumes WHERE id = %s AND user_id = %s",
                (resume_id, user_id),
            )
            if cur.rowcount == 0:
                raise ValueError("Resume not found or access denied")
            conn.commit()


resume_service = ResumeService()
