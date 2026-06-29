"""Search adapters — one module per tracker type, plus a config-driven factory."""

from __future__ import annotations

from bugtriage.config import (
    Config,
    GerritTrackerConfig,
    GithubTrackerConfig,
    LaunchpadTrackerConfig,
)
from bugtriage.search.base import BugCandidate, Searcher
from bugtriage.search.gerrit import GerritSearcher
from bugtriage.search.github import GithubSearcher
from bugtriage.search.launchpad import LaunchpadSearcher

__all__ = [
    "BugCandidate",
    "Searcher",
    "build_searchers",
]


def build_searchers(config: Config) -> dict[str, Searcher]:
    """Instantiate one Searcher per enabled tracker in `config`."""
    searchers: dict[str, Searcher] = {}
    for tracker in config.enabled_trackers:
        if isinstance(tracker, LaunchpadTrackerConfig):
            searchers[tracker.name] = LaunchpadSearcher(tracker)
        elif isinstance(tracker, GerritTrackerConfig):
            searchers[tracker.name] = GerritSearcher(tracker)
        elif isinstance(tracker, GithubTrackerConfig):
            searchers[tracker.name] = GithubSearcher(tracker)
    return searchers
