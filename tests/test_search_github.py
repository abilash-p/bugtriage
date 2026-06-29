"""Tests for bugtriage.search.github. HTTP is mocked via httpx.MockTransport."""

from __future__ import annotations

import httpx
import pytest

from bugtriage.config import GithubTrackerConfig
from bugtriage.search.github import GithubSearcher

GITHUB_RESPONSE = {
    "items": [
        {
            "number": 42,
            "title": "snapd: refresh fails on bonded interfaces",
            "html_url": "https://github.com/canonical/snapd/issues/42",
            "state": "open",
            "updated_at": "2026-06-01T00:00:00Z",
            "body": "some body",
        },
        {
            "number": 43,
            "title": "PR fixing #42",
            "html_url": "https://github.com/canonical/snapd/pull/43",
            "state": "open",
            "updated_at": "2026-06-02T00:00:00Z",
            "body": "",
            "pull_request": {"url": "https://api.github.com/..."},
        },
    ]
}


def _make_config(
    repos: list[str] | None = None,
    orgs: list[str] | None = None,
    include_closed: bool = True,
    include_prs: bool = False,
    max_results: int = 30,
) -> GithubTrackerConfig:
    return GithubTrackerConfig(
        type="github",
        name="github-canonical",
        enabled=True,
        auth={"env_var": "GITHUB_TOKEN"},
        scope={"orgs": orgs or [], "repos": repos or []},
        search={
            "include_closed": include_closed,
            "include_prs": include_prs,
            "max_results": max_results,
        },
    )


@pytest.fixture(autouse=True)
def _no_github_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)


def test_search_filters_out_prs_by_default() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "repo:canonical/snapd" in request.url.params["q"]
        return httpx.Response(200, json=GITHUB_RESPONSE)

    client = httpx.Client(base_url="https://api.github.com", transport=httpx.MockTransport(handler))
    searcher = GithubSearcher(_make_config(repos=["canonical/snapd"]), client=client)

    candidates = searcher.search(["refresh fails"])

    assert [c.id for c in candidates] == ["42"]


def test_search_includes_prs_when_configured() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=GITHUB_RESPONSE)

    client = httpx.Client(base_url="https://api.github.com", transport=httpx.MockTransport(handler))
    config = _make_config(repos=["canonical/snapd"], include_prs=True)
    searcher = GithubSearcher(config, client=client)

    candidates = searcher.search(["refresh fails"])

    assert {c.id for c in candidates} == {"42", "43"}


ISSUES_PAGE = [
    {
        "number": 101,
        "title": "prometheus-k8s: remote write stalls after network partition",
        "html_url": "https://github.com/canonical/prometheus-k8s-operator/issues/101",
        "state": "open",
        "updated_at": "2026-06-10T00:00:00Z",
        "body": "After a network blip the remote write queue fills up and never drains.",
    },
    {
        "number": 102,
        "title": "PR: fix remote write retry",
        "html_url": "https://github.com/canonical/prometheus-k8s-operator/pull/102",
        "state": "open",
        "updated_at": "2026-06-11T00:00:00Z",
        "body": "",
        "pull_request": {"url": "https://api.github.com/..."},
    },
]


def test_fetch_all_returns_issues_skips_prs() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "/repos/canonical/prometheus-k8s-operator/issues" in request.url.path
        return httpx.Response(200, json=ISSUES_PAGE)

    client = httpx.Client(base_url="https://api.github.com", transport=httpx.MockTransport(handler))
    searcher = GithubSearcher(  # noqa: E501
        _make_config(repos=["canonical/prometheus-k8s-operator"]), client=client
    )

    candidates = searcher.fetch_all("canonical/prometheus-k8s-operator")

    assert len(candidates) == 1
    assert candidates[0].id == "101"
    assert "remote write" in candidates[0].title
    assert candidates[0].tracker == "github-canonical"


def test_fetch_all_paginates_until_empty() -> None:
    call_count = 0

    def _make_issue(n: int) -> dict:
        return {
            "number": n,
            "title": f"Issue {n}",
            "html_url": f"https://github.com/canonical/snapd/issues/{n}",
            "state": "open",
            "updated_at": "2026-06-10T00:00:00Z",
            "body": "",
        }

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        page = int(request.url.params.get("page", 1))
        if page == 1:
            return httpx.Response(200, json=[_make_issue(i) for i in range(1, 101)])
        return httpx.Response(200, json=[])

    client = httpx.Client(base_url="https://api.github.com", transport=httpx.MockTransport(handler))
    searcher = GithubSearcher(_make_config(repos=["canonical/snapd"]), client=client)

    candidates = searcher.fetch_all("canonical/snapd")

    assert call_count == 2
    assert len(candidates) == 100
