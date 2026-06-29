"""GitHub search adapter (REST `/search/issues`, optional PAT auth)."""

from __future__ import annotations

import logging
import os

import httpx

from bugtriage.config import GithubTrackerConfig
from bugtriage.search.base import BugCandidate

logger = logging.getLogger(__name__)

GITHUB_API_BASE_URL = "https://api.github.com"


class GithubSearcher:
    """Searches configured orgs/repos via the GitHub issue search API."""

    def __init__(self, config: GithubTrackerConfig, client: httpx.Client | None = None) -> None:
        self._config = config
        self._client = client or httpx.Client(
            base_url=GITHUB_API_BASE_URL, headers=_build_headers(config), timeout=30
        )

    def search(self, queries: list[str]) -> list[BugCandidate]:
        max_results = self._config.search.max_results
        qualifiers = _scope_qualifiers(self._config)
        candidates: dict[str, BugCandidate] = {}

        for query in queries:
            if len(candidates) >= max_results:
                break

            q_parts = [query, "is:issue", *qualifiers]
            if not self._config.search.include_closed:
                q_parts.append("state:open")

            response = self._client.get(
                "/search/issues", params={"q": " ".join(q_parts), "per_page": max_results}
            )
            response.raise_for_status()
            items = response.json().get("items", [])

            for item in items:
                if not self._config.search.include_prs and "pull_request" in item:
                    continue
                key = item["html_url"]
                if key in candidates:
                    continue
                candidates[key] = BugCandidate(
                    id=str(item["number"]),
                    url=item["html_url"],
                    tracker=self._config.name,
                    title=item["title"],
                    snippet=(item.get("body") or ""),
                    status=item["state"],
                    updated_at=item["updated_at"],
                    raw=item,
                )
                if len(candidates) >= max_results:
                    break

        return list(candidates.values())


    def fetch_all(self, repo: str) -> list[BugCandidate]:
        """Fetch ALL open issues from a GitHub repo via the Issues API.

        Used in Phase 1 (targeted component search) instead of the search API.
        Paginates up to 200 issues. Skips pull requests.
        """
        _MAX = 200
        candidates: dict[str, BugCandidate] = {}
        page = 1
        while len(candidates) < _MAX:
            response = self._client.get(
                f"/repos/{repo}/issues",
                params={"state": "open", "per_page": 100, "page": page},
            )
            response.raise_for_status()
            items = response.json()
            if not items:
                break
            for item in items:
                if "pull_request" in item:
                    continue
                key = str(item["number"])
                if key in candidates:
                    continue
                candidates[key] = BugCandidate(
                    id=key,
                    url=item["html_url"],
                    tracker=self._config.name,
                    title=item["title"],
                    snippet=(item.get("body") or ""),
                    status=item["state"],
                    updated_at=item["updated_at"],
                    raw=item,
                )
                if len(candidates) >= _MAX:
                    break
            if len(items) < 100:
                break
            page += 1
        logger.debug("GitHub fetch_all: repo=%r → %d issue(s)", repo, len(candidates))
        return list(candidates.values())


def _scope_qualifiers(config: GithubTrackerConfig) -> list[str]:
    return [f"repo:{repo}" for repo in config.scope.repos] + [
        f"org:{org}" for org in config.scope.orgs
    ]


def _build_headers(config: GithubTrackerConfig) -> dict[str, str]:
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get(config.auth.env_var)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers
