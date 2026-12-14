from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.middleware import require_auth
from app.main import app

TEST_USER_ID = "user-1"
OTHER_USER_ID = "user-2"


def make_test_client():
    """Return a TestClient without triggering lifespan (so DB is not required)."""
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def override_auth():
    """Override require_auth to return TEST_USER_ID."""
    app.dependency_overrides[require_auth] = lambda: TEST_USER_ID
    yield
    app.dependency_overrides.clear()


def _make_resume_data(**overrides):
    data = {
        "id": "resume-uuid-1",
        "user_id": TEST_USER_ID,
        "file_name": "resume.pdf",
        "file_type": "application/pdf",
        "file_size": 1024,
        "description": None,
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:00:00Z",
    }
    data.update(overrides)
    return data


def _pdf_file():
    content = b"%PDF-1.4\n" + b"x" * 100
    return ("resume.pdf", content, "application/pdf")


# 16. Download streams the exact stored bytes for the owner
def test_download_returns_stored_bytes(client):
    mock = MagicMock()
    mock.get_resume.return_value = _make_resume_data()
    mock.get_resume_content.return_value = _pdf_file()[1]
    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.get("/api/v1/resumes/resume-uuid-1/download")
    assert response.status_code == 200
    assert response.content == _pdf_file()[1]
    assert response.headers["content-type"].startswith("application/pdf")
    mock.get_resume_content.assert_called_once_with(TEST_USER_ID, "resume-uuid-1")


# 17. Download of another user's resume -> 404 and no bytes read
def test_download_other_user_resume_not_found(client):
    mock = MagicMock()
    mock.get_resume_content.side_effect = ValueError("Resume file not found")
    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.get("/api/v1/resumes/resume-uuid-1/download")
    assert response.status_code == 404


# 18. Successful resume upload
def test_upload_success(client):
    mock = MagicMock()
    mock.upload_resume.return_value = _make_resume_data(
        file_name="resume.pdf", description="Backend Developer roles"
    )
    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.post(
            "/api/v1/resumes",
            files={"file": _pdf_file()},
            data={"description": "Backend Developer roles"},
        )
    assert response.status_code == 201
    data = response.json()
    assert data["id"] == "resume-uuid-1"
    assert data["user_id"] == TEST_USER_ID
    assert data["file_name"] == "resume.pdf"
    assert data["description"] == "Backend Developer roles"
    assert data["file_type"] == "application/pdf"
    assert data["file_size"] == 1024


# 2. Upload without a description
def test_upload_without_description(client):
    mock = MagicMock()
    mock.upload_resume.return_value = _make_resume_data(description=None)
    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.post("/api/v1/resumes", files={"file": _pdf_file()})
    assert response.status_code == 201
    data = response.json()
    assert data["description"] is None


# 3. Upload with a description
def test_upload_with_description(client):
    mock = MagicMock()
    mock.upload_resume.return_value = _make_resume_data(description="General-purpose resume")
    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.post(
            "/api/v1/resumes",
            files={"file": _pdf_file()},
            data={"description": "General-purpose resume"},
        )
    assert response.status_code == 201
    data = response.json()
    assert data["description"] == "General-purpose resume"


# 4. Invalid file type -> upload_resume raises ValueError
def test_upload_invalid_file_type(client):
    mock = MagicMock()
    mock.upload_resume.side_effect = ValueError(
        "Unsupported file type: text/plain. Only PDF is accepted."
    )
    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.post(
            "/api/v1/resumes",
            files={"file": ("notes.txt", b"hello", "text/plain")},
        )
    assert response.status_code == 400
    assert "Unsupported file type" in response.json()["detail"]


# 5. File exceeding the size limit
def test_upload_file_too_large(client):
    big = b"%PDF-1.4\n" + b"x" * (10 * 1024 * 1024 + 1)
    mock = MagicMock()
    mock.upload_resume.side_effect = ValueError(
        "File size 10485761 bytes exceeds limit of 10485760 bytes"
    )
    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.post(
            "/api/v1/resumes",
            files={"file": ("big.pdf", big, "application/pdf")},
        )
    assert response.status_code == 400
    assert "exceeds limit" in response.json()["detail"]


# 6. Listing authenticated user's resumes
def test_list_resumes(client):
    mock = MagicMock()
    mock.list_resumes.return_value = [_make_resume_data()]
    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.get("/api/v1/resumes")
    assert response.status_code == 200
    data = response.json()
    assert len(data["resumes"]) == 1
    assert data["resumes"][0]["id"] == "resume-uuid-1"


# 7. Listing empty resumes
def test_list_resumes_empty(client):
    mock = MagicMock()
    mock.list_resumes.return_value = []
    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.get("/api/v1/resumes")
    assert response.status_code == 200
    assert response.json()["resumes"] == []


# 8. Retrieving resume metadata
def test_get_resume(client):
    mock = MagicMock()
    mock.get_resume.return_value = _make_resume_data(description="Backend Developer roles")
    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.get("/api/v1/resumes/resume-uuid-1")
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == "resume-uuid-1"
    assert data["description"] == "Backend Developer roles"


# 9. Preventing access to another user's resume (not found)
def test_get_resume_other_user(client):
    mock = MagicMock()
    mock.get_resume.side_effect = ValueError("Resume not found or access denied")
    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.get("/api/v1/resumes/resume-uuid-1")
    assert response.status_code == 404


# 10. Updating a resume description
def test_update_description(client):
    updated = _make_resume_data(description="Updated description")
    mock = MagicMock()
    mock.update_description.return_value = updated
    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.patch(
            "/api/v1/resumes/resume-uuid-1", json={"description": "Updated description"}
        )
    assert response.status_code == 200
    data = response.json()
    assert data["description"] == "Updated description"


# 11. Setting description to NULL
def test_update_description_none(client):
    updated = _make_resume_data(description=None)
    mock = MagicMock()
    mock.update_description.return_value = updated
    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.patch("/api/v1/resumes/resume-uuid-1", json={"description": None})
    assert response.status_code == 200
    data = response.json()
    assert data["description"] is None


# 12. Deleting a resume
def test_delete_resume(client):
    mock = MagicMock()
    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.delete("/api/v1/resumes/resume-uuid-1")
    assert response.status_code == 204


# 13. Preventing deletion of another user's resume
def test_delete_resume_other_user(client):
    mock = MagicMock()
    mock.delete_resume.side_effect = ValueError("Resume not found or access denied")
    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.delete("/api/v1/resumes/resume-uuid-1")
    assert response.status_code == 404


# 14. Storage upload failure
def test_upload_storage_failure(client):
    mock = MagicMock()
    mock.upload_resume.side_effect = RuntimeError("Failed to upload to storage")
    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.post("/api/v1/resumes", files={"file": _pdf_file()})
    assert response.status_code == 502
    assert "Failed to upload to storage" in response.json()["detail"]


# 15. Storage deletion failure
def test_delete_storage_failure(client):
    mock = MagicMock()
    mock.delete_resume.side_effect = RuntimeError("Failed to delete file from storage")
    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.delete("/api/v1/resumes/resume-uuid-1")
    assert response.status_code == 502
    assert "Failed to delete file from storage" in response.json()["detail"]


# 16. Missing resume for GET -> 404
def test_get_resume_not_found(client):
    mock = MagicMock()
    mock.get_resume.side_effect = ValueError("Resume not found or access denied")
    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.get("/api/v1/resumes/resume-nonexistent")
    assert response.status_code == 404


# 17. Missing resume for DELETE -> 404
def test_delete_resume_not_found(client):
    mock = MagicMock()
    mock.delete_resume.side_effect = ValueError("Resume not found or access denied")
    with patch("app.modules.resumes.routes._resume_service", mock):
        response = client.delete("/api/v1/resumes/resume-nonexistent")
    assert response.status_code == 404


# 18. Auth dependency ensures authentication required
def test_upload_without_auth(client):
    # Remove auth override temporarily
    from app.core.middleware import require_auth

    app.dependency_overrides.pop(require_auth, None)
    try:
        response = client.post("/api/v1/resumes", files={"file": _pdf_file()})
        assert response.status_code in (401, 403)
    finally:
        app.dependency_overrides[require_auth] = lambda: TEST_USER_ID


# 19. No auth on other endpoints
def test_list_no_auth(client):
    from app.core.middleware import require_auth

    app.dependency_overrides.pop(require_auth, None)
    try:
        response = client.get("/api/v1/resumes")
        assert response.status_code in (401, 403)
    finally:
        app.dependency_overrides[require_auth] = lambda: TEST_USER_ID
