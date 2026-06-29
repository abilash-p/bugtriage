"""Gerrit search adapter (REST API, anonymous or HTTP basic auth)."""

from __future__ import annotations

import json
import logging
import os
import re

import httpx

from bugtriage.config import GerritTrackerConfig
from bugtriage.search.base import BugCandidate

logger = logging.getLogger(__name__)

# Gerrit prefixes JSON responses with this to defend against JSON hijacking.
_MAGIC_PREFIX = ")]}'"

# Characters that break Gerrit's query parser inside a `message:"..."` value
# (quotes end the value early, braces/brackets aren't useful for substring
# matching anyway). Queries built from raw log lines (e.g. JSON-ish error
# payloads) commonly contain these.
_UNSAFE_QUERY_CHARS_RE = re.compile(r'[^\w\s./-]')
_WHITESPACE_RE = re.compile(r"\s+")

# Keep generated query strings (and therefore URLs) short — long OR'd
# message clauses from raw log lines have caused read timeouts.
_MAX_QUERY_TEXT_LEN = 100
_MAX_SEARCH_PROJECTS = 8


def _sanitize_query_text(query: str) -> str:
    """Strip characters that break `message:"..."` and cap the length."""
    text = _UNSAFE_QUERY_CHARS_RE.sub(" ", query)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    return text[:_MAX_QUERY_TEXT_LEN]


class GerritSearcher:
    """Searches one or more Gerrit projects via the `/changes/` REST endpoint."""

    def __init__(self, config: GerritTrackerConfig, client: httpx.Client | None = None) -> None:
        self._config = config
        self._client = client or httpx.Client(
            base_url=config.base_url, timeout=60, auth=_build_auth(config)
        )

    def search(self, queries: list[str]) -> list[BugCandidate]:
        max_results = self._config.search.max_results
        projects = self._config.scope.projects[:_MAX_SEARCH_PROJECTS]
        candidates: dict[str, BugCandidate] = {}

        status_clause = " OR ".join(f"status:{s}" for s in self._config.search.statuses)
        sanitized_queries = [t for q in queries[:1] if (t := _sanitize_query_text(q))]
        message_clause = " OR ".join(f'message:"{q}"' for q in sanitized_queries)

        if not message_clause:
            return []

        for project_name in projects:
            if len(candidates) >= max_results:
                break

            query = f"project:{project_name} ({status_clause}) ({message_clause})"
            response = self._client.get(
                "/changes/", params={"q": query, "n": max_results}
            )
            response.raise_for_status()
            changes = _parse_response(response.text)

            for change in changes:
                key = str(change["_number"])
                if key in candidates:
                    continue
                candidates[key] = BugCandidate(
                    id=key,
                    url=f"{self._config.base_url}/c/{change['project']}/+/{change['_number']}",
                    tracker=self._config.name,
                    title=change.get("subject", ""),
                    snippet="",
                    status=change.get("status", ""),
                    updated_at=change.get("updated", ""),
                    raw=change,
                )
                if len(candidates) >= max_results:
                    break

        return list(candidates.values())


def _build_auth(config: GerritTrackerConfig) -> tuple[str, str] | None:
    if config.auth.mode != "authenticated":
        return None
    assert config.auth.user_env_var is not None
    assert config.auth.password_env_var is not None
    return (os.environ[config.auth.user_env_var], os.environ[config.auth.password_env_var])


def _parse_response(text: str) -> list[dict]:
    body = text
    if body.startswith(_MAGIC_PREFIX):
        body = body[len(_MAGIC_PREFIX) :]
    return json.loads(body)
