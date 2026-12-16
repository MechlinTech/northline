"""Centralized AI client built on the Groq SDK.

The client is intentionally feature agnostic: resume parsing is the first
consumer, but the same primitives can be reused for future AI features such as
job matching, resume tailoring, and interview preparation.

Design notes:
    * The Groq SDK client is created lazily, so importing this module does not
      require an API key.
    * Retries are implemented at the application level. The SDK's own retries
      are disabled to keep retry behaviour predictable and testable.
    * Only provider-agnostic exceptions leave this module.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable, Sequence
from typing import Any, TypeVar

from groq import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    AuthenticationError,
    Groq,
    GroqError,
    RateLimitError,
)
from pydantic import BaseModel, ValidationError

from app.ai.exceptions import (
    AIConfigurationError,
    AIError,
    AIRequestError,
    AIResponseError,
    AIStructuredOutputError,
    AITimeoutError,
)
from app.core.config import settings

logger = logging.getLogger(__name__)

ResponseModelT = TypeVar("ResponseModelT", bound=BaseModel)

_FENCE_RE = re.compile(r"^```[a-zA-Z0-9_-]*\s*")
_CLOSING_FENCE_RE = re.compile(r"\s*```$")


class AIClient:
    """Reusable text and structured-output client for Groq models.

    Args:
        api_key: Override for ``GROQ_API_KEY``. Mainly useful in tests.
        model: Override for ``GROQ_MODEL``.
        timeout: Per-request timeout in seconds.
        max_retries: Number of retries after the initial failed attempt.
        retry_backoff: Base delay in seconds for exponential backoff.
        client: Pre-built Groq-compatible client. Skips lazy initialization.
        client_factory: Callable used to build the Groq client lazily.
    """

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        timeout: float | None = None,
        max_retries: int | None = None,
        retry_backoff: float | None = None,
        client: Any | None = None,
        client_factory: Callable[..., Any] | None = None,
    ) -> None:
        self._api_key = api_key
        self._model = model
        self._timeout = timeout
        self._max_retries = max_retries
        self._retry_backoff = retry_backoff
        self._client = client
        self._client_factory = client_factory

    # ------------------------------------------------------------------
    # Configuration resolution
    # ------------------------------------------------------------------

    def _resolve_api_key(self) -> str:
        api_key = self._api_key or settings.groq_api_key
        if not api_key:
            raise AIConfigurationError(
                "GROQ_API_KEY is not configured. Set it in the environment or .env file."
            )
        return api_key

    def _resolve_model(self) -> str:
        return self._model or settings.groq_model

    def _resolve_timeout(self) -> float:
        if self._timeout is not None:
            return self._timeout
        return settings.groq_timeout_seconds

    def _resolve_max_retries(self) -> int:
        if self._max_retries is not None:
            return max(0, self._max_retries)
        return max(0, settings.groq_max_retries)

    def _resolve_retry_backoff(self) -> float:
        if self._retry_backoff is not None:
            return max(0.0, self._retry_backoff)
        return max(0.0, settings.groq_retry_backoff_seconds)

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client

        factory = self._client_factory or Groq
        try:
            self._client = factory(
                api_key=self._resolve_api_key(),
                timeout=self._resolve_timeout(),
                max_retries=0,
            )
        except AIConfigurationError:
            raise
        except Exception as exc:
            raise AIConfigurationError("Failed to initialize the Groq client") from exc

        return self._client

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def chat(
        self,
        messages: Sequence[dict[str, str]],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> str:
        """Send a chat completion request and return the text response."""

        kwargs: dict[str, Any] = {
            "model": model or self._resolve_model(),
            "messages": list(messages),
            "temperature": temperature,
        }
        if max_tokens is not None:
            kwargs["max_tokens"] = max_tokens
        if response_format is not None:
            kwargs["response_format"] = response_format

        response = self._create_completion(**kwargs)
        return self._extract_content(response)

    def generate(
        self,
        prompt: str,
        *,
        system: str | None = None,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        response_format: dict[str, Any] | None = None,
    ) -> str:
        """Generate a text response for a single prompt."""

        return self.chat(
            self._build_messages(prompt, system),
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format=response_format,
        )

    def generate_json(
        self,
        prompt: str,
        *,
        system: str | None = None,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        """Generate a JSON object response for a single prompt."""

        content = self.generate(
            prompt,
            system=system,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
        )
        return self._parse_json(content)

    def generate_structured(
        self,
        prompt: str,
        response_model: type[ResponseModelT],
        *,
        system: str | None = None,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> ResponseModelT:
        """Generate and validate a response against a Pydantic model."""

        schema = json.dumps(response_model.model_json_schema(), indent=2, sort_keys=True)
        schema_instruction = (
            "Return only a single JSON object that conforms to the JSON Schema below. "
            "Do not include markdown fences, explanations, or any text outside the "
            "JSON object.\n\n"
            f"JSON Schema:\n{schema}"
        )
        structured_system = f"{system}\n\n{schema_instruction}" if system else schema_instruction

        payload = self.generate_json(
            prompt,
            system=structured_system,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
        )

        try:
            return response_model.model_validate(payload)
        except ValidationError as exc:
            raise AIStructuredOutputError(
                f"AI response did not match the expected schema for {response_model.__name__}"
            ) from exc

    # ------------------------------------------------------------------
    # Request execution and error handling
    # ------------------------------------------------------------------

    def _create_completion(self, **kwargs: Any) -> Any:
        attempts = self._resolve_max_retries() + 1
        last_error: AIError | None = None

        for attempt in range(1, attempts + 1):
            try:
                logger.debug(
                    "Sending AI request (model=%s, messages=%d, attempt=%d/%d)",
                    kwargs.get("model"),
                    len(kwargs.get("messages", [])),
                    attempt,
                    attempts,
                )
                return self._get_client().chat.completions.create(**kwargs)
            except GroqError as exc:
                last_error = self._translate_error(exc)
                if attempt >= attempts or not self._is_retryable(exc):
                    logger.error("AI request failed: %s", last_error)
                    raise last_error from exc

                delay = self._resolve_retry_backoff() * (2 ** (attempt - 1))
                logger.warning(
                    "AI request failed (attempt %d/%d): %s. Retrying in %.2fs.",
                    attempt,
                    attempts,
                    last_error,
                    delay,
                )
                if delay > 0:
                    time.sleep(delay)

        raise last_error or AIRequestError("AI request failed")

    @staticmethod
    def _translate_error(exc: GroqError) -> AIError:
        if isinstance(exc, AuthenticationError):
            return AIConfigurationError("Groq authentication failed. Check GROQ_API_KEY.")
        if isinstance(exc, APITimeoutError):
            return AITimeoutError("Groq request timed out")
        if isinstance(exc, APIConnectionError):
            return AIRequestError("Could not connect to Groq")
        if isinstance(exc, RateLimitError):
            return AIRequestError("Groq rate limit exceeded")
        if isinstance(exc, APIStatusError):
            return AIRequestError(f"Groq API returned status {exc.status_code}")
        return AIRequestError(f"Groq request failed: {exc}")

    @staticmethod
    def _is_retryable(exc: GroqError) -> bool:
        if isinstance(exc, AuthenticationError):
            return False
        if isinstance(exc, (APITimeoutError, APIConnectionError, RateLimitError)):
            return True
        if isinstance(exc, APIStatusError):
            return exc.status_code >= 500
        return False

    @staticmethod
    def _extract_content(response: Any) -> str:
        try:
            content = response.choices[0].message.content
        except (AttributeError, IndexError, TypeError) as exc:
            raise AIResponseError("AI provider returned a malformed response") from exc

        if not isinstance(content, str) or not content.strip():
            raise AIResponseError("AI provider returned an empty response")
        return content

    @staticmethod
    def _build_messages(prompt: str, system: str | None) -> list[dict[str, str]]:
        messages: list[dict[str, str]] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        return messages

    @staticmethod
    def _parse_json(content: str) -> dict[str, Any]:
        cleaned = _FENCE_RE.sub("", content.strip())
        cleaned = _CLOSING_FENCE_RE.sub("", cleaned).strip()

        payload = AIClient._loads(cleaned)
        if not isinstance(payload, dict):
            raise AIStructuredOutputError("AI response JSON must be an object")
        return payload

    @staticmethod
    def _loads(value: str) -> Any:
        try:
            return json.loads(value)
        except json.JSONDecodeError as exc:
            start = value.find("{")
            end = value.rfind("}")
            if start != -1 and end > start:
                try:
                    return json.loads(value[start : end + 1])
                except json.JSONDecodeError:
                    pass
            raise AIStructuredOutputError("AI response was not valid JSON") from exc


# Shared instance used by feature modules. The underlying Groq client is created
# lazily on the first request, so importing this module has no side effects.
ai_client = AIClient()
