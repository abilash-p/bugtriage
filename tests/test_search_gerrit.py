"""Tests for bugtriage.search.gerrit. HTTP is mocked via httpx.MockTransport."""

from __future__ import annotations

import httpx

from bugtriage.config import GerritTrackerConfig
from bugtriage.search.gerrit import GerritSearcher

GERRIT_RESPONSE = (
    ")]}'\n"
    '[{"_number": 12345, "project": "openstack/neutron", '
    '"subject": "Fix OVN db connection timeout", '
    '"status": "MERGED", "updated": "2026-06-01 10:00:00.000000000"}]'
)


def _make_config(projects: list[str], max_results: int = 20) -> GerritTrackerConfig:
    return GerritTrackerConfig(
        type="gerrit",
        name="gerrit-opendev",
        enabled=True,
        base_url="https://review.opendev.org",
        auth={"mode": "anonymous"},
        scope={"projects": projects},
        search={"statuses": ["open", "merged"], "max_results": max_results},
    )


def test_search_parses_response_and_strips_magic_prefix() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["q"].startswith("project:openstack/neutron")
        return httpx.Response(200, text=GERRIT_RESPONSE)

    client = httpx.Client(
        base_url="https://review.opendev.org", transport=httpx.MockTransport(handler)
    )
    searcher = GerritSearcher(_make_config(["openstack/neutron"]), client=client)

    candidates = searcher.search(["OVN db timeout"])

    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.id == "12345"
    assert candidate.title == "Fix OVN db connection timeout"
    assert candidate.url == "https://review.opendev.org/c/openstack/neutron/+/12345"
    assert candidate.tracker == "gerrit-opendev"


def test_search_dedups_across_projects() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=GERRIT_RESPONSE)

    client = httpx.Client(
        base_url="https://review.opendev.org", transport=httpx.MockTransport(handler)
    )
    config = _make_config(["openstack/neutron", "openstack/charm-ovn-central"])
    searcher = GerritSearcher(config, client=client)

    candidates = searcher.search(["q1"])

    assert len(candidates) == 1  # same change number 12345 returned for both projects


def test_search_sanitizes_quotes_and_braces_in_query() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["q"] = request.url.params["q"]
        return httpx.Response(200, text=GERRIT_RESPONSE)

    client = httpx.Client(
        base_url="https://review.opendev.org", transport=httpx.MockTransport(handler)
    )
    config = _make_config(["openstack/neutron"])
    searcher = GerritSearcher(config, client=client)

    raw_query = 'transaction error: {"details":"RBAC rules for client \\"node4.maas\\""}'
    candidates = searcher.search([raw_query])

    assert len(candidates) == 1
    # The sanitized message clause should contain neither raw quotes nor braces.
    message_part = captured["q"].split("message:", 1)[1]
    assert '\\"' not in message_part
    assert "{" not in message_part
    assert "}" not in message_part
