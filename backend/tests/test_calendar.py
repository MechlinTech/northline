"""Tests for Google Calendar: OAuth service, event sync, ownership and routes."""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.google_oauth import (
    GoogleAuthorizationRevokedError,
    GoogleNotConfiguredError,
    GoogleOAuthError,
)
from app.core.middleware import require_auth
from app.main import app
from app.modules.calendar.events import (
    ApplicationNotOwnedError,
    CalendarEventNotFoundError,
    CalendarEventService,
)
from app.modules.calendar.google_calendar import CalendarApiError, _CalendarClient, event_body
from app.modules.calendar.routes import _get_event_service, _get_service
from app.modules.calendar.schemas import CalendarEventCreate, CalendarEventKind, CalendarEventUpdate
from app.modules.calendar.service import (
    STATE_PURPOSE,
    CalendarAuthorizationRevokedError,
    CalendarNotConnectedError,
    CalendarOAuthError,
    CalendarOAuthService,
    calendar_redirect_uri,
)

USER_ID = "11111111-1111-1111-1111-111111111111"
APP_ID = "44444444-4444-4444-4444-444444444444"
EVENT_ID = "55555555-5555-5555-5555-555555555555"
GOOGLE_ID = "gcal-123"
NOW = datetime(2026, 1, 5, 10, tzinfo=UTC)

ROW = (EVENT_ID, APP_ID, "INTERVIEW", "Interview", NOW, 60, None, None, GOOGLE_ID, NOW, NOW)


class _Response:
    def __init__(self, payload, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class _FakeCursor:
    def __init__(self, rows=None) -> None:
        self.rows = list(rows or [])
        self.executed: list[tuple[str, tuple]] = []
        self.rowcount = 0

    def execute(self, sql, params=None):
        self.executed.append((sql, params or ()))
        if "DELETE FROM calendar_events" in sql:
            self.rowcount = 1

    def fetchone(self):
        return self.rows.pop(0) if self.rows else None

    def fetchall(self):
        rows, self.rows = self.rows, []
        return rows

    def __enter__(self):
        return self

    def __exit__(self, *args) -> bool:
        return False


class _FakeConn:
    def __init__(self, cursor) -> None:
        self.cursor_obj = cursor

    def cursor(self):
        return self.cursor_obj

    def commit(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args) -> bool:
        return False


def _patch_db(cursor):
    return patch(
        "app.modules.calendar.events.get_db_connection",
        MagicMock(return_value=_FakeConn(cursor)),
    )


@pytest.fixture(autouse=True)
def calendar_settings(monkeypatch):
    monkeypatch.setattr(settings, "gmail_client_id", "cid")
    monkeypatch.setattr(settings, "gmail_client_secret", "secret")
    monkeypatch.setattr(
        settings, "gmail_redirect_uri", "http://localhost:8000/api/v1/gmail/callback"
    )
    monkeypatch.setattr(settings, "token_encryption_key", "k")


# --- OAuth -------------------------------------------------------------------


def test_authorization_url_requests_calendar_events_scope():
    url = CalendarOAuthService().build_authorization_url(USER_ID)

    assert "calendar.events" in url
    assert "access_type=offline" in url
    assert "include_granted_scopes=true" in url
    assert "prompt=consent" in url
    assert "%2Fapi%2Fv1%2Fcalendar%2Fcallback" in url


def test_calendar_redirect_uri_includes_api_prefix_once(monkeypatch):
    monkeypatch.setattr(
        settings, "gmail_redirect_uri", "https://northline-prcx.onrender.com/api/v1/gmail/callback"
    )

    assert calendar_redirect_uri() == "https://northline-prcx.onrender.com/api/v1/calendar/callback"


def test_authorization_url_never_includes_refresh_token():
    from urllib.parse import parse_qs, urlsplit

    url = CalendarOAuthService().build_authorization_url(USER_ID)
    query = parse_qs(urlsplit(url).query)

    assert "refresh_token" not in query
    assert query["access_type"] == ["offline"]
    assert query["prompt"] == ["consent"]
    assert query["include_granted_scopes"] == ["true"]


def test_complete_connection_encrypts_and_stores_refresh_token():
    cursor = _FakeCursor([("calendar-scope", NOW)])
    service = CalendarOAuthService()
    service._oauth = MagicMock()
    service._oauth.decode_state.return_value = USER_ID
    service._oauth.exchange_code.return_value = {
        "refresh_token": "calendar-refresh",
        "scope": "https://www.googleapis.com/auth/calendar.events",
    }

    with (
        patch(
            "app.modules.calendar.service.get_db_connection",
            return_value=_FakeConn(cursor),
        ),
        patch("app.modules.calendar.service.encrypt_token", return_value="encrypted") as encrypt,
    ):
        result = service.complete_connection(state="s", code="c")

    encrypt.assert_called_once_with("calendar-refresh")
    assert cursor.executed[0][1] == (
        USER_ID,
        "encrypted",
        "https://www.googleapis.com/auth/calendar.events",
    )
    assert result["connected"] is True


def test_complete_connection_requires_refresh_token():
    service = CalendarOAuthService()
    service._oauth = MagicMock()
    service._oauth.decode_state.return_value = USER_ID
    service._oauth.exchange_code.return_value = {
        "scope": "https://www.googleapis.com/auth/calendar.events",
    }

    with pytest.raises(CalendarOAuthError, match="refresh token"):
        service.complete_connection(state="s", code="c")


def test_complete_connection_rejects_missing_calendar_scope():
    service = CalendarOAuthService()
    service._oauth = MagicMock()
    service._oauth.decode_state.return_value = USER_ID
    service._oauth.exchange_code.return_value = {
        "refresh_token": "r",
        "scope": "https://www.googleapis.com/auth/gmail.readonly",
    }

    with pytest.raises(CalendarOAuthError, match="not granted"):
        service.complete_connection(state="s", code="c")


def test_state_is_bound_to_calendar_purpose():
    oauth = CalendarOAuthService()._oauth
    state = oauth.create_state(USER_ID, STATE_PURPOSE)

    assert oauth.decode_state(state, STATE_PURPOSE) == USER_ID
    with pytest.raises(GoogleOAuthError):
        oauth.decode_state(state, "google_calendar_other")


def test_authorization_url_requires_config(monkeypatch):
    monkeypatch.setattr(settings, "gmail_client_id", None)

    with pytest.raises(GoogleNotConfiguredError):
        CalendarOAuthService().build_authorization_url(USER_ID)


def test_get_access_token_marks_revoked_on_invalid_grant():
    cursor = _FakeCursor([("cipher", None)])
    revoked = _FakeCursor()
    service = CalendarOAuthService()
    service._oauth = MagicMock()
    service._oauth.refresh_access_token.side_effect = GoogleAuthorizationRevokedError("revoked")

    with (
        patch(
            "app.modules.calendar.service.get_db_connection",
            side_effect=[_FakeConn(cursor), _FakeConn(revoked)],
        ),
        patch("app.modules.calendar.service.decrypt_token", return_value="refresh"),
        pytest.raises(CalendarAuthorizationRevokedError),
    ):
        service.get_access_token(USER_ID)

    assert "SET revoked_at" in revoked.executed[0][0]


def test_get_access_token_requires_connection():
    with (
        patch(
            "app.modules.calendar.service.get_db_connection",
            return_value=_FakeConn(_FakeCursor([None])),
        ),
        pytest.raises(CalendarNotConnectedError),
    ):
        CalendarOAuthService().get_access_token(USER_ID)


# --- Google API client -------------------------------------------------------


def test_event_body_uses_utc_times_and_optional_fields():
    body = event_body(title="T", starts_at=NOW, duration_minutes=30, location=None, notes="hi")

    assert body["start"]["dateTime"] == NOW.isoformat()
    assert body["end"]["dateTime"].startswith("2026-01-05T10:30")
    assert "location" not in body
    assert body["description"] == "hi"


def test_calendar_client_create_returns_event_id():
    client = MagicMock()
    client.request.return_value = _Response({"id": GOOGLE_ID})

    assert _CalendarClient(client=client).create("token", {"summary": "x"}) == GOOGLE_ID


def test_calendar_client_maps_failures():
    client = MagicMock()
    client.request.return_value = _Response({}, status_code=500)

    with pytest.raises(CalendarApiError):
        _CalendarClient(client=client).create("token", {})

    client.request.side_effect = httpx.ConnectError("down")
    with pytest.raises(CalendarApiError):
        _CalendarClient(client=client).delete("token", GOOGLE_ID)


def test_calendar_client_delete_is_idempotent_on_404():
    client = MagicMock()
    client.request.return_value = _Response({}, status_code=404)

    _CalendarClient(client=client).delete("token", GOOGLE_ID)


# --- events service ----------------------------------------------------------


def test_create_pushes_to_google_before_storing():
    cursor = _FakeCursor([("Backend Engineer", "Acme"), ROW])
    google = MagicMock()
    google.create_event.return_value = GOOGLE_ID

    with _patch_db(cursor):
        result = CalendarEventService(service=google).create(
            USER_ID,
            APP_ID,
            CalendarEventCreate(kind=CalendarEventKind.INTERVIEW, starts_at=NOW),
        )

    assert result["synced_to_google"] is True
    sent = google.create_event.call_args.args[1]
    assert sent["title"] == "Interview — Backend Engineer at Acme"
    assert cursor.executed[0][1] == (APP_ID, USER_ID)


def test_create_rejects_another_users_application():
    cursor = _FakeCursor([None])

    with _patch_db(cursor), pytest.raises(ApplicationNotOwnedError):
        CalendarEventService(service=MagicMock()).create(
            USER_ID,
            APP_ID,
            CalendarEventCreate(kind=CalendarEventKind.REMINDER, starts_at=NOW),
        )


def test_update_and_delete_only_touch_owned_events_and_google():
    google = MagicMock()
    service = CalendarEventService(service=google)

    with _patch_db(_FakeCursor([None])), pytest.raises(CalendarEventNotFoundError):
        service.update(USER_ID, EVENT_ID, CalendarEventUpdate(notes="x"))

    with _patch_db(_FakeCursor([ROW, ROW])):
        service.update(USER_ID, EVENT_ID, CalendarEventUpdate(notes="Rescheduled"))
    google.update_event.assert_called_once()

    with _patch_db(_FakeCursor([ROW])):
        service.delete(USER_ID, EVENT_ID)
    google.delete_event.assert_called_once_with(USER_ID, GOOGLE_ID)


def test_list_upcoming_scopes_to_user():
    cursor = _FakeCursor([ROW])

    with _patch_db(cursor):
        result = CalendarEventService().list_upcoming(USER_ID)

    assert result["items"][0]["id"] == EVENT_ID
    assert "e.user_id = %s" in cursor.executed[0][0]


# --- routes ------------------------------------------------------------------


@pytest.fixture(autouse=True)
def override_auth():
    app.dependency_overrides[require_auth] = lambda: USER_ID
    yield
    app.dependency_overrides.pop(require_auth, None)


@pytest.fixture
def oauth_service():
    fake = MagicMock()
    fake.get_status.return_value = {"connected": True}
    app.dependency_overrides[_get_service] = lambda: fake
    yield fake
    app.dependency_overrides.pop(_get_service, None)


@pytest.fixture
def event_service():
    fake = MagicMock()
    app.dependency_overrides[_get_event_service] = lambda: fake
    yield fake
    app.dependency_overrides.pop(_get_event_service, None)


def _client() -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


def test_status_requires_authentication(oauth_service):
    app.dependency_overrides.pop(require_auth, None)

    assert _client().get("/api/v1/calendar/status").status_code in (401, 403)


def test_status_reports_connection(oauth_service):
    oauth_service.get_status.return_value = {"connected": False}

    response = _client().get("/api/v1/calendar/status")

    assert response.status_code == 200
    assert response.json()["connected"] is False
    oauth_service.get_status.assert_called_once_with(USER_ID)


def test_create_event_requires_connected_calendar(oauth_service, event_service):
    event_service.create.side_effect = CalendarNotConnectedError("not connected")

    response = _client().post(
        f"/api/v1/calendar/events/application/{APP_ID}",
        json={"kind": "INTERVIEW", "starts_at": NOW.isoformat()},
    )

    assert response.status_code == 409


def test_create_event_returns_201(oauth_service, event_service):
    event_service.create.return_value = {
        "id": EVENT_ID,
        "application_id": APP_ID,
        "kind": "INTERVIEW",
        "title": "Interview",
        "starts_at": NOW,
        "duration_minutes": 60,
        "location": None,
        "notes": None,
        "synced_to_google": True,
        "created_at": NOW,
        "updated_at": NOW,
    }

    response = _client().post(
        f"/api/v1/calendar/events/application/{APP_ID}",
        json={"kind": "INTERVIEW", "starts_at": NOW.isoformat()},
    )

    assert response.status_code == 201
    assert response.json()["synced_to_google"] is True


def test_delete_event_404_for_other_users_event(oauth_service, event_service):
    event_service.delete.side_effect = CalendarEventNotFoundError("not found")

    assert _client().delete(f"/api/v1/calendar/events/{EVENT_ID}").status_code == 404


def test_application_events_404_when_not_owned(event_service):
    event_service.list_for_application.side_effect = ApplicationNotOwnedError("nope")

    assert _client().get(f"/api/v1/calendar/events/application/{APP_ID}").status_code == 404
