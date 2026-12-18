import json
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
from groq import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    RateLimitError,
)
from pydantic import BaseModel

from app.ai.client import AIClient
from app.ai.exceptions import (
    AIConfigurationError,
    AIRequestError,
    AIResponseError,
    AIStructuredOutputError,
    AITimeoutError,
)
from app.core.config import settings


def _response(content):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content))])


def _request():
    return httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")


def _http_response(status_code=500):
    return httpx.Response(status_code, request=_request())


class FakeCompletions:
    def __init__(self, outcomes):
        self._outcomes = list(outcomes)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class FakeGroqClient:
    def __init__(self, outcomes):
        self.completions = FakeCompletions(outcomes)
        self.chat = SimpleNamespace(completions=self.completions)


class Person(BaseModel):
    name: str
    age: int | None = None


def _client(outcomes, **kwargs):
    fake = FakeGroqClient(outcomes)
    client = AIClient(client=fake, model="test-model", **kwargs)
    return client, fake


def test_generate_returns_text_response():
    client, fake = _client([_response("hello")])

    result = client.generate("Say hello", system="You are helpful")

    assert result == "hello"
    kwargs = fake.completions.calls[0]
    assert kwargs["model"] == "test-model"
    assert kwargs["temperature"] == 0.0
    assert kwargs["messages"] == [
        {"role": "system", "content": "You are helpful"},
        {"role": "user", "content": "Say hello"},
    ]


def test_generate_json_parses_fenced_json():
    client, _ = _client([_response('```json\n{"name": "Jane Doe"}\n```')])

    result = client.generate_json("Extract")

    assert result == {"name": "Jane Doe"}


def test_generate_json_parses_json_with_surrounding_text():
    client, _ = _client([_response('Here you go: {"name": "Jane Doe"} thanks')])

    result = client.generate_json("Extract")

    assert result == {"name": "Jane Doe"}


def test_generate_json_rejects_malformed_json():
    client, _ = _client([_response("not json at all")])

    with pytest.raises(AIStructuredOutputError, match="not valid JSON"):
        client.generate_json("Extract")


def test_generate_json_rejects_non_object_json():
    client, _ = _client([_response("[1, 2, 3]")])

    with pytest.raises(AIStructuredOutputError, match="must be an object"):
        client.generate_json("Extract")


def test_generate_structured_returns_validated_model():
    client, fake = _client([_response(json.dumps({"name": "Jane", "age": 30}))])

    result = client.generate_structured("Extract", Person)

    assert isinstance(result, Person)
    assert result.name == "Jane"
    assert result.age == 30

    system_prompt = fake.completions.calls[0]["messages"][0]["content"]
    assert "JSON Schema" in system_prompt
    assert '"name"' in system_prompt


def test_generate_structured_combines_caller_system_prompt():
    client, fake = _client([_response('{"name": "Jane"}')])

    client.generate_structured("Extract", Person, system="Be precise")

    system_prompt = fake.completions.calls[0]["messages"][0]["content"]
    assert system_prompt.startswith("Be precise")
    assert "JSON Schema" in system_prompt


def test_generate_structured_rejects_schema_mismatch():
    client, _ = _client([_response('{"age": 30}')])

    with pytest.raises(AIStructuredOutputError, match="expected schema"):
        client.generate_structured("Extract", Person)


def test_empty_response_raises_response_error():
    client, _ = _client([_response("   ")])

    with pytest.raises(AIResponseError, match="empty response"):
        client.generate("Say hello")


def test_malformed_provider_response_raises_response_error():
    client, _ = _client([SimpleNamespace(choices=[])])

    with pytest.raises(AIResponseError, match="malformed response"):
        client.generate("Say hello")


def test_connection_failure_raises_request_error():
    client, fake = _client([APIConnectionError(request=_request())], max_retries=0)

    with pytest.raises(AIRequestError, match="Could not connect"):
        client.generate("Say hello")

    assert len(fake.completions.calls) == 1


def test_timeout_raises_timeout_error():
    client, fake = _client([APITimeoutError(request=_request())], max_retries=0)

    with pytest.raises(AITimeoutError, match="timed out"):
        client.generate("Say hello")

    assert len(fake.completions.calls) == 1


def test_authentication_failure_is_not_retried():
    auth_error = AuthenticationError("invalid key", response=_http_response(401), body=None)
    client, fake = _client([auth_error], max_retries=3)

    with pytest.raises(AIConfigurationError, match="authentication failed"):
        client.generate("Say hello")

    assert len(fake.completions.calls) == 1


def test_payload_too_large_is_not_retried_and_mentions_size():
    error = APIStatusError("too large", response=_http_response(413), body=None)
    client, fake = _client([error], max_retries=3)

    with pytest.raises(AIRequestError, match="HTTP 413"):
        client.generate("Say hello")

    assert len(fake.completions.calls) == 1


def test_rate_limit_is_retried_then_succeeds():
    client, fake = _client(
        [
            RateLimitError("slow down", response=_http_response(429), body=None),
            _response("ok"),
        ],
        max_retries=1,
        retry_backoff=0,
    )

    assert client.generate("Say hello") == "ok"
    assert len(fake.completions.calls) == 2


def test_transient_failures_retry_with_exponential_backoff():
    client, fake = _client(
        [
            APITimeoutError(request=_request()),
            APIConnectionError(request=_request()),
            _response("ok"),
        ],
        max_retries=2,
        retry_backoff=0.5,
    )

    with patch("app.ai.client.time.sleep") as sleep:
        assert client.generate("Say hello") == "ok"

    assert len(fake.completions.calls) == 3
    assert [call.args[0] for call in sleep.call_args_list] == [0.5, 1.0]


def test_retries_are_exhausted_and_last_error_is_raised():
    client, fake = _client(
        [
            APITimeoutError(request=_request()),
            APITimeoutError(request=_request()),
        ],
        max_retries=1,
        retry_backoff=0,
    )

    with pytest.raises(AITimeoutError, match="timed out"):
        client.generate("Say hello")

    assert len(fake.completions.calls) == 2


def test_missing_api_key_raises_configuration_error(monkeypatch):
    monkeypatch.setattr(settings, "groq_api_key", None)
    client = AIClient()

    with pytest.raises(AIConfigurationError, match="GROQ_API_KEY"):
        client.generate("Say hello")
