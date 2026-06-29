"""Shared types for tracker search adapters."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Protocol

__all__ = ["BugCandidate", "Searcher", "significant_tokens"]


@dataclass(frozen=True)
class BugCandidate:
    """A single search result from a tracker, normalized for ranking/display."""

    id: str
    url: str
    tracker: str
    title: str
    snippet: str
    status: str
    updated_at: str
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)


class Searcher(Protocol):
    """Implemented by one module per tracker type (launchpad, gerrit, github)."""

    def search(self, queries: list[str]) -> list[BugCandidate]:
        """Return deduplicated candidates for the given queries."""
        ...


_TOKEN_RE = re.compile(r"[a-z0-9]+")

_GENERIC_TOKENS = {"launchpad", "gerrit", "github", "charm", "openstack"}
_MIN_TOKEN_LEN = 3


def significant_tokens(text: str) -> set[str]:
    """Lowercase, split on non-alphanumeric runs, and drop generic/short tokens."""
    tokens = _TOKEN_RE.findall(text.lower())
    return {t for t in tokens if t not in _GENERIC_TOKENS and len(t) >= _MIN_TOKEN_LEN}
