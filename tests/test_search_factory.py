"""Tests for bugtriage.search.build_searchers."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from bugtriage.config import (
    Config,
    GerritScope,
    GerritTrackerConfig,
    GithubScope,
    GithubTrackerConfig,
    LaunchpadScope,
    LaunchpadTrackerConfig,
    LLMConfig,
)
from bugtriage.search import build_searchers
from bugtriage.search.gerrit import GerritSearcher
from bugtriage.search.github import GithubSearcher
from bugtriage.search.launchpad import LaunchpadSearcher

_LLM = LLMConfig(base_url="https://openrouter.ai/api/v1", model="test-model", api_key="fake-key")


def _make_config(*trackers) -> Config:
    return Config(trackers=list(trackers), llm=_LLM)


@pytest.fixture(autouse=True)
def _mock_launchpad_login(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "bugtriage.search.launchpad.Launchpad.login_anonymously",
        staticmethod(lambda *args, **kwargs: MagicMock()),
    )


def test_build_searchers_only_includes_enabled_trackers() -> None:
    config = _make_config(
        LaunchpadTrackerConfig(scope=LaunchpadScope(projects=["charm-nova-compute"])),
        GerritTrackerConfig(
            name="gerrit-opendev",
            base_url="https://review.opendev.org",
            scope=GerritScope(projects=["openstack/nova"]),
        ),
        GithubTrackerConfig(name="github", enabled=False, scope=GithubScope()),
    )

    searchers = build_searchers(config)

    assert set(searchers) == {"launchpad", "gerrit-opendev"}
    assert isinstance(searchers["launchpad"], LaunchpadSearcher)
    assert isinstance(searchers["gerrit-opendev"], GerritSearcher)


def test_build_searchers_includes_github_when_enabled() -> None:
    config = _make_config(
        GithubTrackerConfig(name="github", scope=GithubScope(repos=["openstack/nova"])),
    )

    searchers = build_searchers(config)

    assert isinstance(searchers["github"], GithubSearcher)
