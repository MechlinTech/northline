"""Tests for Gmail ingestion: adapter, classification, sync service, routes, task.

No live Gmail, AI, database, or Redis: the provider is a fake HTTP client, the
AI client and repository are fakes, and the service's database helpers are
patched where a real PostgreSQL is not needed.
"""

from __future__ import annotations

import base64
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient
from psycopg import OperationalError

from app.core.config import settings
from app.core.middleware import require_auth
from app.main import app
from app.modules.gmail.extraction import (
    EmailAnalysis,
    EmailCategory,
    ExtractedJob,
    analyze_email,
    looks_job_related,
    to_normalized_jobs,
)
from app.modules.gmail.routes import _get_sync_service
from app.modules.gmail.service import (
    GmailAuthorizationRevokedError,
    GmailNotConnectedError,
    GmailProviderError,
)
from app.modules.gmail.sync_service import (
    GmailSyncNotConnectedError,
    GmailSyncService,
)
from app.modules.jobs.providers.gmail import (
    GMAIL_API_BASE,
    GmailApiError,
    GmailAuthorizationError,
    GmailMessage,
    GmailProvider,
    build_search_query,
)
from app.modules.jobs.repository import JobStorageStats
from app.workers.tasks.gmail import GMAIL_SYNC_TASK, enqueue_gmail_sync, run_gmail_sync_task

USER_ID = "11111111-1111-1111-1111-111111111111"
RUN_ID = "22222222-2222-2222-2222-222222222222"
NOW = datetime(2026, 1, 1, tzinfo=UTC)
JOB_URL = "https://boards.example.com/jobs/42"


class _Response:
    def __init__(self, payload, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


class _FakeCursor:
    def __init__(self, rows=None, error: Exception | None = None) -> None:
        self._rows = list(rows or [])
        self._error = error
        self.executed: list[tuple[str, tuple]] = []

    def execute(self, sql, params=None):
        if self._error is not None:
            raise self._error
        self.executed.append((sql, params or ()))

    def fetchone(self):
        return self._rows.pop(0) if self._rows else None

    def fetchall(self):
        rows, self._rows = self._rows, []
        return rows

    def __enter__(self):
        return self

    def __exit__(self, *args) -> bool:
        return False


class _FakeConn:
    def __init__(self, rows=None, error: Exception | None = None) -> None:
        self.cursor_obj = _FakeCursor(rows, error)
        self.commits = 0

    def cursor(self):
        return self.cursor_obj

    def commit(self) -> None:
        self.commits += 1

    def __enter__(self):
        return self

    def __exit__(self, *args) -> bool:
        return False


def _encode(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def _email(
    body: str = "New jobs for you",
    links: tuple[str, ...] = (JOB_URL,),
    subject: str = "Job alert",
) -> GmailMessage:
    return GmailMessage(
        id="msg-1",
        thread_id="thread-1",
        subject=subject,
        sender="alerts@example.com",
        received_at=NOW,
        body=body,
        links=links,
    )


class _FakeAI:
    def __init__(self, analysis: EmailAnalysis) -> None:
        self.analysis = analysis
        self.calls = 0

    def generate_structured(self, *args, **kwargs):
        self.calls += 1
        return self.analysis


class _CapturingAI:
    def __init__(self, analysis: EmailAnalysis) -> None:
        self.analysis = analysis
        self.prompts: list[str] = []

    def generate_structured(self, prompt, *args, **kwargs):
        self.prompts.append(prompt)
        return self.analysis


class _FakeRepository:
    def __init__(self) -> None:
        self.calls: list[list] = []

    def store_jobs(self, jobs):
        batch = list(jobs)
        self.calls.append(batch)
        return JobStorageStats(inserted=len(batch))


class _FakeProvider:
    def __init__(self, pages, messages) -> None:
        self.pages = pages
        self.messages = messages
        self.list_calls: list[dict] = []
        self.get_calls: list[str] = []

    def list_message_ids(self, access_token, query, *, page_token=None, max_results=100):
        index = 0 if page_token is None else int(page_token)
        ids, next_token = self.pages[index]
        self.list_calls.append({"token": access_token, "query": query, "page_token": page_token})
        return list(ids), next_token

    def get_message(self, access_token, message_id):
        self.get_calls.append(message_id)
        return self.messages.get(message_id)


def _service(provider, *, ai=None, repository=None, **overrides) -> GmailSyncService:
    defaults = {
        "max_messages": 10,
        "max_pages": 3,
        "sync_days": 30,
        "oauth_service": MagicMock(),
    }
    defaults.update(overrides)
    return GmailSyncService(
        provider=provider,
        ai=ai or _FakeAI(EmailAnalysis(category=EmailCategory.OTHER)),
        repository=repository or _FakeRepository(),
        **defaults,
    )


# --- Gmail API adapter -------------------------------------------------------


def test_search_query_filters_keywords_and_window():
    after = datetime(2026, 1, 1, tzinfo=UTC)

    query = build_search_query(30, after=after)

    for keyword in ("jobs", "hiring", "recruitment", "vacancy", "careers", "job alert"):
        assert keyword in query
    assert "newer_than:30d" in query
    assert "-in:spam" in query
    assert f"after:{int(after.timestamp())}" in query


def test_list_message_ids_returns_ids_and_next_page():
    client = MagicMock()
    client.get.return_value = _Response(
        {"messages": [{"id": "a"}, {"id": "b"}, {"nope": 1}], "nextPageToken": "t2"}
    )
    provider = GmailProvider(client=client)

    ids, next_token = provider.list_message_ids("access", "query", page_token="t1", max_results=5)

    assert ids == ["a", "b"]
    assert next_token == "t2"
    call = client.get.call_args
    assert call.args[0] == f"{GMAIL_API_BASE}/messages"
    assert call.kwargs["params"]["pageToken"] == "t1"
    assert call.kwargs["params"]["maxResults"] == 5
    assert call.kwargs["headers"]["Authorization"] == "Bearer access"


@pytest.mark.parametrize("status_code", [401, 403])
def test_list_message_ids_maps_authorization_failure(status_code):
    client = MagicMock()
    client.get.return_value = _Response({}, status_code=status_code)

    with pytest.raises(GmailAuthorizationError):
        GmailProvider(client=client).list_message_ids("access", "query")


def test_list_message_ids_maps_server_failure():
    client = MagicMock()
    client.get.return_value = _Response({}, status_code=500)

    with pytest.raises(GmailApiError):
        GmailProvider(client=client).list_message_ids("access", "query")


def test_list_message_ids_maps_network_failure():
    client = MagicMock()
    client.get.side_effect = httpx.ConnectError("down")

    with pytest.raises(GmailApiError):
        GmailProvider(client=client).list_message_ids("access", "query")


def test_get_message_parses_multipart_body_links_and_headers():
    payload = {
        "id": "msg-9",
        "threadId": "thread-9",
        "internalDate": str(int(NOW.timestamp() * 1000)),
        "payload": {
            "mimeType": "multipart/alternative",
            "headers": [
                {"name": "Subject", "value": "Hiring: Engineer"},
                {"name": "From", "value": "recruiter@example.com"},
            ],
            "parts": [
                {
                    "mimeType": "text/plain",
                    "body": {"data": _encode("Apply today\nhttps://example.com/apply")},
                },
                {
                    "mimeType": "text/html",
                    "body": {"data": _encode('<a href="https://example.com/apply">Apply</a>')},
                },
            ],
        },
    }
    client = MagicMock()
    client.get.return_value = _Response(payload)

    message = GmailProvider(client=client).get_message("access", "msg-9")

    assert message is not None
    assert message.id == "msg-9"
    assert message.thread_id == "thread-9"
    assert message.subject == "Hiring: Engineer"
    assert message.sender == "recruiter@example.com"
    assert message.received_at == NOW
    assert "Apply today" in message.body
    assert message.links == ("https://example.com/apply",)


def test_get_message_returns_none_for_deleted_mail():
    client = MagicMock()
    client.get.return_value = _Response({}, status_code=404)

    assert GmailProvider(client=client).get_message("access", "gone") is None


def test_get_message_returns_none_for_malformed_payload():
    client = MagicMock()
    client.get.return_value = _Response({"id": "x"})

    assert GmailProvider(client=client).get_message("access", "x") is None


# --- classification and extraction ------------------------------------------


def test_looks_job_related_rejects_unrelated_mail():
    assert looks_job_related("Weekend sale", "Save on shoes") is False
    assert looks_job_related("New opening", "We are hiring engineers") is True


def test_analyze_email_drops_jobs_from_non_alert_categories():
    ai = _FakeAI(
        EmailAnalysis(
            category=EmailCategory.NEWSLETTER,
            jobs=[ExtractedJob(title="Engineer", application_url=JOB_URL)],
        )
    )

    analysis = analyze_email(_email(), ai)

    assert analysis.category is EmailCategory.NEWSLETTER
    assert analysis.jobs == []
    assert ai.calls == 1


def test_analyze_email_bounds_body_and_links_for_prompt_size():
    huge_link = "https://tracker.example/click?data=" + "a" * 50_000
    email = _email(body="job " + "x" * 40_000, links=(huge_link, JOB_URL))
    ai = _CapturingAI(EmailAnalysis(category=EmailCategory.OTHER))

    analyze_email(email, ai)

    prompt = ai.prompts[0]
    assert JOB_URL in prompt
    assert huge_link not in prompt
    assert "x" * 10_000 not in prompt
    assert len(prompt) < 10_000


def test_analyze_email_caps_total_link_payload():
    links = tuple(f"https://jobs.example.com/role-{i}?token=" + "t" * 400 for i in range(25))
    email = _email(links=links)
    ai = _CapturingAI(EmailAnalysis(category=EmailCategory.OTHER))

    analyze_email(email, ai)

    prompt = ai.prompts[0]
    included = [link for link in links if link in prompt]
    assert 0 < len(included) < len(links)
    assert sum(len(link) for link in included) <= 3_000


def test_dropped_overlong_link_cannot_be_returned_as_application_url():
    huge_link = "https://tracker.example/" + "a" * 1_000
    email = _email(links=(huge_link, JOB_URL))
    ai = _CapturingAI(
        EmailAnalysis(
            category=EmailCategory.JOB_ALERT,
            jobs=[
                ExtractedJob(title="Hidden Job", application_url=huge_link),
                ExtractedJob(title="Visible Job", application_url=JOB_URL),
            ],
        )
    )

    analysis = analyze_email(email, ai)

    jobs = to_normalized_jobs(email, analysis)
    assert huge_link not in ai.prompts[0]
    assert [job.title for job in jobs] == ["Visible Job"]


def test_to_normalized_jobs_keeps_only_verbatim_urls_and_titled_jobs():
    email = _email()
    analysis = EmailAnalysis(
        category=EmailCategory.JOB_ALERT,
        jobs=[
            ExtractedJob(
                title="Backend Engineer",
                company="Acme",
                location="Remote",
                description="Build APIs",
                employment_type="full-time",
                application_url=JOB_URL,
            ),
            ExtractedJob(title="Invented Role", application_url="https://fake.example/job"),
            ExtractedJob(title="", application_url=JOB_URL),
        ],
    )

    jobs = to_normalized_jobs(email, analysis)

    assert len(jobs) == 1
    job = jobs[0]
    assert job.provider == "gmail"
    assert job.external_id == "msg-1:0"
    assert job.title == "Backend Engineer"
    assert job.company == "Acme"
    assert job.description == "Build APIs"
    assert job.employment_type.value == "full_time"
    assert job.application_url == JOB_URL
    assert job.posted_at == NOW
    assert job.raw["message_id"] == "msg-1"


def test_to_normalized_jobs_handles_underscore_employment_type():
    email = _email()
    analysis = EmailAnalysis(
        category=EmailCategory.JOB_ALERT,
        jobs=[
            ExtractedJob(
                title="Backend Engineer",
                company="Acme",
                location="Remote",
                description="Build APIs",
                employment_type="full_time",
                application_url=JOB_URL,
            ),
        ],
    )

    jobs = to_normalized_jobs(email, analysis)

    assert len(jobs) == 1
    job = jobs[0]
    assert job.provider == "gmail"
    assert job.external_id == "msg-1:0"
    assert job.title == "Backend Engineer"
    assert job.company == "Acme"
    assert job.description == "Build APIs"
    assert job.employment_type.value == "full_time"
    assert job.application_url == JOB_URL
    assert job.posted_at == NOW
    assert job.raw["message_id"] == "msg-1"


def test_to_normalized_jobs_supports_multiple_jobs_and_dedupes():
    other_url = "https://boards.example.com/jobs/43"
    email = _email(links=(JOB_URL, other_url))
    analysis = EmailAnalysis(
        category=EmailCategory.JOB_ALERT,
        jobs=[
            ExtractedJob(title="Engineer", application_url=JOB_URL),
            ExtractedJob(title="Designer", application_url=other_url),
            ExtractedJob(title="Engineer", application_url=JOB_URL),
        ],
    )

    jobs = to_normalized_jobs(email, analysis)

    assert [job.external_id for job in jobs] == ["msg-1:0", "msg-1:1"]
    assert [job.title for job in jobs] == ["Engineer", "Designer"]


def test_to_normalized_jobs_ignores_non_alert_category():
    analysis = EmailAnalysis(
        category=EmailCategory.REJECTION,
        jobs=[ExtractedJob(title="Engineer", application_url=JOB_URL)],
    )

    assert to_normalized_jobs(_email(), analysis) == []


# --- sync service ------------------------------------------------------------


def test_ingest_pages_skips_processed_and_counts():
    provider = _FakeProvider(
        pages=[(["m1", "m2"], "1"), (["m3"], None)],
        messages={
            "m1": _email(body="New job opening", links=(JOB_URL,)),
            "m2": _email(body="Unsubscribe from this newsletter", links=()),
            "m3": _email(body="Another job", links=(JOB_URL,)),
        },
    )
    analysis = EmailAnalysis(
        category=EmailCategory.JOB_ALERT,
        jobs=[ExtractedJob(title="Engineer", application_url=JOB_URL)],
    )
    repository = _FakeRepository()
    service = _service(provider, ai=_FakeAI(analysis), repository=repository)

    with (
        patch.object(service, "_sync_lower_bound", return_value=NOW),
        patch.object(service, "_is_processed", side_effect=lambda _, mid: mid == "m2"),
        patch.object(service, "_mark_processed") as mark,
    ):
        counters = service._ingest(USER_ID, "access")

    assert counters.messages_found == 3
    assert counters.messages_processed == 2
    assert counters.jobs_extracted == 2
    assert counters.jobs_stored == 2
    assert provider.get_calls == ["m1", "m3"]
    assert len(provider.list_calls) == 2
    assert mark.call_args_list[0].args[1] == "m1"


def test_ingest_caps_messages_and_stops_at_page_limit():
    provider = _FakeProvider(
        pages=[(["m1", "m2"], "1"), (["m3", "m4"], "2"), (["m5"], None)],
        messages={mid: _email(body=f"job {mid}") for mid in ("m1", "m2", "m3", "m4", "m5")},
    )
    service = _service(provider, max_messages=3, max_pages=3)

    with (
        patch.object(service, "_sync_lower_bound", return_value=NOW),
        patch.object(service, "_is_processed", return_value=False),
        patch.object(service, "_mark_processed"),
    ):
        counters = service._ingest(USER_ID, "access")

    assert counters.messages_found == 3
    # m1/m2 plus m3 fill the cap; the second page is the last one fetched.
    assert provider.get_calls == ["m1", "m2", "m3"]
    assert len(provider.list_calls) == 2


def test_run_sync_completes_and_matches():
    service = _service(_FakeProvider([], {}))
    service._oauth = MagicMock()
    service._oauth.get_access_token.return_value = "access"

    with (
        patch.object(service, "_claim_run", return_value=(USER_ID, 1, NOW)),
        patch.object(
            service,
            "_ingest",
            return_value=MagicMock(messages_processed=2, jobs_stored=3),
        ),
        patch("app.modules.gmail.sync_service.match_jobs_for_user", return_value=4) as match,
        patch.object(service, "_mark_completed") as completed,
        patch.object(service, "_touch_last_synced") as touch,
    ):
        result = service.run_sync(RUN_ID)

    assert result == {
        "gmail_sync_run_id": RUN_ID,
        "status": "COMPLETED",
        "messages_processed": 2,
        "jobs_stored": 3,
        "matches_created": 4,
    }
    match.assert_called_once_with(USER_ID, since=NOW)
    completed.assert_called_once()
    touch.assert_called_once_with(USER_ID)


def test_run_sync_skips_unclaimable_run():
    service = _service(_FakeProvider([], {}))

    with (
        patch.object(service, "_claim_run", return_value=None),
        patch.object(service, "_ingest") as ingest,
    ):
        assert service.run_sync(RUN_ID) is None

    ingest.assert_not_called()


def test_run_sync_fails_permanently_when_authorization_revoked():
    service = _service(_FakeProvider([], {}))
    service._oauth = MagicMock()
    service._oauth.get_access_token.side_effect = GmailAuthorizationRevokedError("reconnect Gmail")

    with (
        patch.object(service, "_claim_run", return_value=(USER_ID, 1, NOW)),
        patch.object(service, "_mark_failed") as failed,
    ):
        assert service.run_sync(RUN_ID) is None

    failed.assert_called_once()
    assert "reconnect" in failed.call_args.args[1]


def test_run_sync_marks_connection_revoked_on_rejected_access_token():
    service = _service(_FakeProvider([], {}))
    service._oauth = MagicMock()
    service._oauth.get_access_token.return_value = "access"

    with (
        patch.object(service, "_claim_run", return_value=(USER_ID, 1, NOW)),
        patch.object(service, "_ingest", side_effect=GmailAuthorizationError("bad")),
        patch.object(service, "_mark_failed"),
    ):
        assert service.run_sync(RUN_ID) is None

    service._oauth.mark_revoked.assert_called_once_with(USER_ID)


def test_run_sync_retries_transient_failure_until_attempts_exhausted():
    service = _service(_FakeProvider([], {}), max_attempts=3)
    service._oauth = MagicMock()
    service._oauth.get_access_token.return_value = "access"

    with (
        patch.object(service, "_claim_run", return_value=(USER_ID, 1, NOW)),
        patch.object(service, "_ingest", side_effect=GmailApiError("down")),
        patch.object(service, "_reset_to_pending") as reset,
        patch.object(service, "_mark_failed"),
        pytest.raises(GmailApiError),
    ):
        service.run_sync(RUN_ID)

    reset.assert_called_once_with(RUN_ID)


def test_run_sync_stops_after_max_attempts():
    service = _service(_FakeProvider([], {}), max_attempts=3)
    service._oauth = MagicMock()
    service._oauth.get_access_token.return_value = "access"

    with (
        patch.object(service, "_claim_run", return_value=(USER_ID, 3, NOW)),
        patch.object(service, "_ingest", side_effect=OperationalError("db down")),
        patch.object(service, "_mark_failed") as failed,
        patch.object(service, "_reset_to_pending") as reset,
    ):
        assert service.run_sync(RUN_ID) is None

    reset.assert_not_called()
    failed.assert_called_once()


def test_run_sync_fails_when_not_connected():
    service = _service(_FakeProvider([], {}))
    service._oauth = MagicMock()
    service._oauth.get_access_token.side_effect = GmailNotConnectedError("none")

    with (
        patch.object(service, "_claim_run", return_value=(USER_ID, 1, NOW)),
        patch.object(service, "_mark_failed") as failed,
    ):
        assert service.run_sync(RUN_ID) is None

    failed.assert_called_once()


def test_oauth_provider_failure_is_transient():
    service = _service(_FakeProvider([], {}), max_attempts=1)
    service._oauth = MagicMock()
    service._oauth.get_access_token.side_effect = GmailProviderError("network")

    with (
        patch.object(service, "_claim_run", return_value=(USER_ID, 1, NOW)),
        patch.object(service, "_mark_failed") as failed,
    ):
        assert service.run_sync(RUN_ID) is None

    failed.assert_called_once()


def test_sync_lower_bound_uses_last_sync_minus_overlap():
    service = _service(_FakeProvider([], {}), sync_days=30)
    last_synced = datetime.now(UTC)
    conn = _FakeConn([(last_synced,)])

    with patch("app.modules.gmail.sync_service.get_db_connection", return_value=conn):
        lower = service._sync_lower_bound(USER_ID)

    assert lower < last_synced


# --- routes ------------------------------------------------------------------


@pytest.fixture(autouse=True)
def override_auth():
    app.dependency_overrides[require_auth] = lambda: USER_ID
    yield
    app.dependency_overrides.pop(require_auth, None)


@pytest.fixture
def sync_service():
    fake = MagicMock()
    app.dependency_overrides[_get_sync_service] = lambda: fake
    yield fake
    app.dependency_overrides.pop(_get_sync_service, None)


def _client() -> TestClient:
    return TestClient(app, raise_server_exceptions=False)


def test_sync_endpoint_returns_202_and_enqueues(sync_service):
    sync_service.request_sync.return_value = {
        "id": RUN_ID,
        "status": "PENDING",
        "created_at": NOW,
    }

    with patch("app.modules.gmail.routes.enqueue_gmail_sync") as enqueue:
        response = _client().post("/api/v1/gmail/sync")

    assert response.status_code == 202
    assert response.json()["id"] == RUN_ID
    enqueue.assert_called_once_with(RUN_ID)


def test_sync_endpoint_requires_authentication(sync_service):
    app.dependency_overrides.pop(require_auth, None)

    response = _client().post("/api/v1/gmail/sync")

    assert response.status_code in (401, 403)


def test_sync_endpoint_returns_409_when_not_connected(sync_service):
    sync_service.request_sync.side_effect = GmailSyncNotConnectedError("Gmail is not connected")

    response = _client().post("/api/v1/gmail/sync")

    assert response.status_code == 409


def test_sync_status_endpoint_returns_last_run(sync_service):
    sync_service.get_sync_status.return_value = {"last_run": None}

    response = _client().get("/api/v1/gmail/sync/status")

    assert response.status_code == 200
    assert response.json() == {"last_run": None}
    sync_service.get_sync_status.assert_called_once_with(USER_ID)


# --- Celery task -------------------------------------------------------------


def test_task_delegates_to_service():
    with patch(
        "app.modules.gmail.sync_service.gmail_sync_service.run_sync",
        return_value={"ok": 1},
    ) as run:
        result = run_gmail_sync_task(RUN_ID)

    assert result == {"ok": 1}
    run.assert_called_once_with(RUN_ID)
    assert run_gmail_sync_task.name == GMAIL_SYNC_TASK


def test_enqueue_returns_false_without_redis(monkeypatch):
    monkeypatch.setattr(settings, "redis_url", None)

    assert enqueue_gmail_sync(RUN_ID) is False


def test_enqueue_publishes_task(monkeypatch):
    monkeypatch.setattr(settings, "redis_url", "redis://localhost:6379/0")
    with patch("app.workers.tasks.gmail.run_gmail_sync_task.delay") as delay:
        assert enqueue_gmail_sync(RUN_ID) is True

    delay.assert_called_once_with(RUN_ID)
