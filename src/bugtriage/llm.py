"""Thin wrapper around the openai SDK pointed at the configured LLM endpoint."""

from __future__ import annotations

import json
import logging
import time
from typing import TypeVar

from openai import APIConnectionError, APIError, APIStatusError, APITimeoutError, OpenAI
from pydantic import BaseModel, ValidationError

from bugtriage.config import LLMConfig

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

MAX_ATTEMPTS = 3
RETRY_BACKOFF_S = 1.0
JSON_RETRY_ATTEMPTS = 2

RETRYABLE_ERRORS = (APIConnectionError, APITimeoutError, APIStatusError, APIError)


class LLMError(Exception):
    """Raised when the LLM endpoint cannot produce a usable completion."""


class LLMClient:
    """Wraps an OpenAI-compatible client pointed at the configured endpoint."""

    def __init__(self, config: LLMConfig) -> None:
        self._config = config
        self._client = OpenAI(
            base_url=config.base_url,
            api_key=config.api_key,
            timeout=config.request_timeout_s,
        )

    def complete(
        self,
        messages: list[dict[str, str]],
        *,
        system: str | None = None,
        temperature: float | None = None,
    ) -> str:
        """Send a chat completion request, retrying transient failures with backoff."""
        full_messages: list[dict[str, str]] = []
        if system is not None:
            full_messages.append({"role": "system", "content": system})
        full_messages.extend(messages)

        temp = self._config.temperature if temperature is None else temperature

        logger.debug(
            "LLM request: model=%s temperature=%s messages=%s",
            self._config.model,
            temp,
            full_messages,
        )

        last_exc: Exception | None = None
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                response = self._client.chat.completions.create(
                    model=self._config.model,
                    messages=full_messages,  # type: ignore[arg-type]
                    temperature=temp,
                )
                content = response.choices[0].message.content or ""
                logger.debug("LLM response: %s", content)
                return content
            except RETRYABLE_ERRORS as exc:
                last_exc = exc
                # 400 is a permanent client error (e.g. context size exceeded) — never retry.
                if isinstance(exc, APIStatusError) and exc.status_code == 400:
                    raise LLMError(
                        f"LLM rejected request (400): {exc}"
                    ) from exc
                if attempt < MAX_ATTEMPTS:
                    delay = RETRY_BACKOFF_S * (2 ** (attempt - 1))
                    logger.warning(
                        "LLM request failed (attempt %d/%d): %s; retrying in %.1fs",
                        attempt,
                        MAX_ATTEMPTS,
                        exc,
                        delay,
                    )
                    time.sleep(delay)

        raise LLMError(
            f"LLM request to {self._config.base_url} failed after {MAX_ATTEMPTS} attempts: "
            f"{last_exc}"
        ) from last_exc

    def complete_json(
        self,
        messages: list[dict[str, str]],
        schema: type[T],
        *,
        system: str | None = None,
        temperature: float | None = None,
    ) -> T:
        """Send a chat completion and validate the response as JSON against `schema`.

        On malformed JSON or schema mismatch, retries once with the parse error fed
        back to the model so it can correct itself.
        """
        current_messages = list(messages)
        last_error: Exception | None = None

        for attempt in range(1, JSON_RETRY_ATTEMPTS + 1):
            content = self.complete(current_messages, system=system, temperature=temperature)
            try:
                data = _extract_json(content)
                return schema.model_validate(data)
            except (json.JSONDecodeError, ValidationError) as exc:
                last_error = exc
                logger.warning(
                    "LLM response failed to validate as %s (attempt %d/%d): %s",
                    schema.__name__,
                    attempt,
                    JSON_RETRY_ATTEMPTS,
                    exc,
                )
                if attempt < JSON_RETRY_ATTEMPTS:
                    current_messages = [
                        *current_messages,
                        {"role": "assistant", "content": content},
                        {
                            "role": "user",
                            "content": (
                                "That response was not valid JSON matching the required "
                                f"schema. Error: {exc}. Respond with ONLY valid JSON "
                                "matching the schema, no extra text or markdown fences."
                            ),
                        },
                    ]

        raise LLMError(
            f"LLM did not return valid JSON matching {schema.__name__}: {last_error}"
        ) from last_error


def _extract_json(content: str) -> dict:
    """Extract a JSON object from a possibly markdown-fenced LLM response."""
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines)
    return json.loads(text)
