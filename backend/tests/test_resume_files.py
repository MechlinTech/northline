"""ResumeService database storage: upload, download, ownership and delete."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import patch

import pytest

from app.modules.resumes.service import ResumeService, _row_to_dict

USER_ID = "11111111-1111-1111-1111-111111111111"
OTHER_USER_ID = "22222222-2222-2222-2222-222222222222"
RESUME_ID = "33333333-3333-3333-3333-333333333333"
PDF = b"%PDF-1.4\n" + b"x" * 100
NOW = datetime(2026, 1, 1, tzinfo=UTC)

ROW = (
    RESUME_ID,
    USER_ID,
    "resume.pdf",
    "application/pdf",
    len(PDF),
    None,
    NOW,
    NOW,
    "PENDING",
    None,
    None,
)


class _FakeCursor:
    def __init__(self, rows=None, rowcount: int = 0) -> None:
        self.rows = list(rows or [])
        self.executed: list[tuple[str, tuple]] = []
        self.rowcount = rowcount

    def execute(self, sql, params=None):
        self.executed.append((sql, params or ()))

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None

    def __enter__(self):
        return self

    def __exit__(self, *args) -> bool:
        return False


class _FakeConn:
    def __init__(self, cursor) -> None:
        self._cursor = cursor
        self.commits = 0

    def cursor(self):
        return self._cursor

    def commit(self) -> None:
        self.commits += 1

    def __enter__(self):
        return self

    def __exit__(self, *args) -> bool:
        return False


def _patch_db(cursor):
    return patch(
        "app.modules.resumes.service.get_db_connection",
        return_value=_FakeConn(cursor),
    )


def test_upload_writes_bytes_in_the_same_transaction():
    cursor = _FakeCursor([ROW])

    with _patch_db(cursor):
        result = ResumeService().upload_resume(USER_ID, "resume.pdf", PDF, "application/pdf")

    assert result["id"] == RESUME_ID
    assert result["parse_status"] == "PENDING"
    inserts = [sql for sql, _ in cursor.executed if "INSERT INTO" in sql]
    assert len(inserts) == 2
    assert "resume_files" in inserts[1]
    assert cursor.executed[1][1][1] == PDF


def test_upload_failure_raises_runtime_error():
    class _BrokenCursor(_FakeCursor):
        def execute(self, sql, params=None):
            raise Exception("boom")

    with _patch_db(_BrokenCursor()), pytest.raises(RuntimeError, match="Failed to save resume"):
        ResumeService().upload_resume(USER_ID, "resume.pdf", PDF, "application/pdf")


def test_list_and_get_never_select_legacy_storage_path():
    """storage_path no longer exists on resumes; any SELECT mentioning it fails."""
    cursor = _FakeCursor([ROW])
    with _patch_db(cursor):
        ResumeService().get_resume(USER_ID, RESUME_ID)

    sql = cursor.executed[0][0]
    assert "storage_path" not in sql
    assert "file_size" in sql


def test_row_to_dict_maps_columns_without_storage_path():
    """The row shape must match the SELECT list: no storage_path slot."""
    mapped = _row_to_dict(ROW)

    assert "storage_path" not in mapped
    assert mapped["file_type"] == "application/pdf"
    assert mapped["file_size"] == len(PDF)
    assert mapped["parse_status"] == "PENDING"


def test_get_resume_content_returns_bytes_for_owner():
    cursor = _FakeCursor([(memoryview(PDF),)])

    with _patch_db(cursor):
        assert ResumeService().get_resume_content(USER_ID, RESUME_ID) == PDF

    sql, params = cursor.executed[0]
    assert "r.user_id = %s" in sql
    assert params == (RESUME_ID, USER_ID)


def test_get_resume_content_rejects_other_user():
    with _patch_db(_FakeCursor([None])), pytest.raises(ValueError, match="not found"):
        ResumeService().get_resume_content(OTHER_USER_ID, RESUME_ID)


def test_delete_resume_cascades_file_via_single_delete():
    cursor = _FakeCursor(rowcount=1)

    with _patch_db(cursor):
        ResumeService().delete_resume(USER_ID, RESUME_ID)

    sql, params = cursor.executed[0]
    assert sql.startswith("DELETE FROM resumes")
    assert params == (RESUME_ID, USER_ID)


def test_delete_resume_raises_for_other_user():
    with _patch_db(_FakeCursor(rowcount=0)), pytest.raises(ValueError, match="not found"):
        ResumeService().delete_resume(OTHER_USER_ID, RESUME_ID)
