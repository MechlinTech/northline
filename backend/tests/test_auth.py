from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.modules.auth.schemas import UserResponse
from app.modules.auth.service import auth_service


def make_test_client():
    """Create a TestClient without triggering lifespan (so DB is not required)."""
    return TestClient(app, raise_server_exceptions=False)


def test_register_success():
    client = make_test_client()
    payload = {"name": "Test User", "email": "test@example.com", "password": "password123"}
    mock_user = UserResponse(
        id="123",
        name="Test User",
        email="test@example.com",
        created_at="2026-01-01T00:00:00Z",
    )
    with (
        patch.object(auth_service, "register_user", return_value=mock_user),
        patch.object(auth_service, "create_access_token", return_value="fake.jwt.token") as mock_token,
    ):
        response = client.post("/api/v1/auth/register", json=payload)
        assert response.status_code == 201
        assert response.json() == {"access_token": "fake.jwt.token", "token_type": "bearer"}
        mock_token.assert_called_once_with("123")


def test_register_duplicate_email():
    client = make_test_client()
    payload = {"name": "Test User", "email": "test@example.com", "password": "password123"}
    with patch.object(
        auth_service, "register_user", side_effect=ValueError("Email already registered")
    ):
        response = client.post("/api/v1/auth/register", json=payload)
        assert response.status_code == 409
        assert response.json()["detail"] == "Email already registered"


def test_login_success():
    client = make_test_client()
    payload = {"email": "test@example.com", "password": "password123"}
    mock_token = "fake.jwt.token"
    with patch.object(auth_service, "authenticate", return_value=mock_token):
        response = client.post("/api/v1/auth/login", json=payload)
        assert response.status_code == 200
        data = response.json()
        assert data["access_token"] == mock_token
        assert data["token_type"] == "bearer"


def test_login_invalid_credentials():
    client = make_test_client()
    payload = {"email": "test@example.com", "password": "wrongpassword"}
    with patch.object(auth_service, "authenticate", side_effect=ValueError("Invalid credentials")):
        response = client.post("/api/v1/auth/login", json=payload)
        assert response.status_code == 401
        assert response.json()["detail"] == "Invalid credentials"


def test_me_with_valid_token():
    client = make_test_client()
    mock_user = UserResponse(
        id="123",
        name="Test User",
        email="test@example.com",
        created_at="2026-01-01T00:00:00Z",
    )
    from app.core.middleware import require_auth

    app.dependency_overrides[require_auth] = lambda: "123"
    try:
        with patch.object(auth_service, "get_user_by_id", return_value=mock_user):
            response = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer fake.token"},
            )
            assert response.status_code == 200
            assert response.json()["user"]["id"] == "123"
    finally:
        app.dependency_overrides.clear()


def test_me_without_auth():
    client = make_test_client()
    response = client.get("/api/v1/auth/me")
    assert response.status_code in (401, 403)
