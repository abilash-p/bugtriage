"""Tests for bugtriage.llm. The openai client is mocked — no real network calls."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from openai import APIConnectionError
from pydantic import BaseModel

from bugtriage.config import LLMConfig
from bugtriage.llm import MAX_ATTEMPTS, LLMClient, LLMError, _extract_json


@pytest.fixture
def llm_config() -> LLMConfig:
    return LLMConfig(
        base_url="https://openrouter.ai/api/v1",
        api_key="sk-or-test",
        model="anthropic/claude-3-5-haiku-20241022",
        temperature=0.2,
        request_timeout_s=60,
    )


def _mock_response(content: str) -> MagicMock:
    response = MagicMock()
    response.choices = [MagicMock(message=MagicMock(content=content))]
    return response


def test_complete_returns_content(llm_config: LLMConfig) -> None:
    client = LLMClient(llm_config)
    client._client = MagicMock()
    client._client.chat.completions.create.return_value = _mock_response("pong")

    result = client.complete([{"role": "user", "content": "ping"}])

    assert result == "pong"
    client._client.chat.completions.create.assert_called_once()
    _, kwargs = client._client.chat.completions.create.call_args
    assert kwargs["model"] == "anthropic/claude-3-5-haiku-20241022"
    assert kwargs["temperature"] == 0.2


def test_complete_retries_then_raises_llm_error(llm_config: LLMConfig, monkeypatch) -> None:
    monkeypatch.setattr("bugtriage.llm.time.sleep", lambda _: None)

    client = LLMClient(llm_config)
    client._client = MagicMock()
    client._client.chat.completions.create.side_effect = APIConnectionError(request=MagicMock())

    with pytest.raises(LLMError, match="failed after"):
        client.complete([{"role": "user", "content": "ping"}])

    assert client._client.chat.completions.create.call_count == MAX_ATTEMPTS


class _Plan(BaseModel):
    components: list[str]


def test_complete_json_valid(llm_config: LLMConfig) -> None:
    client = LLMClient(llm_config)
    client._client = MagicMock()
    client._client.chat.completions.create.return_value = _mock_response(
        '{"components": ["nova", "neutron"]}'
    )

    result = client.complete_json([{"role": "user", "content": "decompose"}], _Plan)

    assert result.components == ["nova", "neutron"]


def test_complete_json_strips_markdown_fence(llm_config: LLMConfig) -> None:
    client = LLMClient(llm_config)
    client._client = MagicMock()
    client._client.chat.completions.create.return_value = _mock_response(
        '```json\n{"components": ["nova"]}\n```'
    )

    result = client.complete_json([{"role": "user", "content": "decompose"}], _Plan)

    assert result.components == ["nova"]


def test_complete_json_retries_once_on_invalid_json(llm_config: LLMConfig) -> None:
    client = LLMClient(llm_config)
    client._client = MagicMock()
    client._client.chat.completions.create.side_effect = [
        _mock_response("not json"),
        _mock_response('{"components": ["nova"]}'),
    ]

    result = client.complete_json([{"role": "user", "content": "decompose"}], _Plan)

    assert result.components == ["nova"]
    assert client._client.chat.completions.create.call_count == 2


def test_complete_json_gives_up_after_retry(llm_config: LLMConfig) -> None:
    client = LLMClient(llm_config)
    client._client = MagicMock()
    client._client.chat.completions.create.return_value = _mock_response("still not json")

    with pytest.raises(LLMError, match="did not return valid JSON"):
        client.complete_json([{"role": "user", "content": "decompose"}], _Plan)

    assert client._client.chat.completions.create.call_count == 2


def test_extract_json_plain() -> None:
    assert _extract_json('{"a": 1}') == {"a": 1}


def test_extract_json_fenced() -> None:
    assert _extract_json('```json\n{"a": 1}\n```') == {"a": 1}
