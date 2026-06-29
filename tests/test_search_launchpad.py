"""Tests for bugtriage.search.launchpad. launchpadlib is fully mocked — no network calls."""

from __future__ import annotations

from unittest.mock import MagicMock

from bugtriage.config import LaunchpadTrackerConfig
from bugtriage.search.launchpad import LaunchpadSearcher


def _make_config(projects: list[str], max_results: int = 30) -> LaunchpadTrackerConfig:
    return LaunchpadTrackerConfig(
        type="launchpad",
        name="launchpad-charms",
        enabled=True,
        scope={"projects": projects},
        search={"statuses": ["New", "Confirmed"], "max_results": max_results},
    )


def _make_task(bug_id: int, title: str, description: str = "", status: str = "New") -> MagicMock:
    bug = MagicMock()
    bug.id = bug_id
    bug.title = title
    bug.description = description
    bug.date_last_updated = "2026-01-01T00:00:00+00:00"
    task = MagicMock()
    task.bug = bug
    task.status = status
    return task


def test_search_returns_candidate_from_configured_project() -> None:
    project = MagicMock()
    project.searchTasks.return_value = [_make_task(123, "OVN database connection timed out")]

    lp = MagicMock()
    lp.projects = {"charm-ovn-central": project}

    searcher = LaunchpadSearcher(_make_config(["charm-ovn-central"]), launchpad=lp)
    candidates = searcher.search(["OVN database connection timed out"])

    assert len(candidates) == 1
    candidate = candidates[0]
    assert candidate.id == "123"
    assert candidate.tracker == "launchpad-charms"
    assert candidate.url == "https://bugs.launchpad.net/bugs/123"
    assert "OVN" in candidate.title
    project.searchTasks.assert_called_once_with(
        search_text="OVN database connection timed out",
        status=["New", "Confirmed"],
        omit_duplicates=True,
    )


def test_search_skips_unknown_project_and_dedups() -> None:
    """Results from the same bug ID returned by multiple projects are deduplicated."""
    project = MagicMock()
    project.searchTasks.return_value = [_make_task(1, "Bug one"), _make_task(2, "Bug two")]

    lp = MagicMock()
    lp.projects = {"charm-nova-compute": project}  # "charm-missing" raises KeyError

    config = _make_config(["charm-missing", "charm-nova-compute"])
    searcher = LaunchpadSearcher(config, launchpad=lp)

    candidates = searcher.search(["QueuePool TimeoutError"])

    assert {c.id for c in candidates} == {"1", "2"}


def test_fetch_all_returns_all_bugs_without_keyword_filter() -> None:
    """fetch_all() fetches all bugs without search_text — BM25/LLM rank locally."""
    project = MagicMock()
    project.searchTasks.return_value = [
        _make_task(101, "Watcher audit stuck in pending"),
        _make_task(102, "QueuePool exhausted under load"),
    ]

    lp = MagicMock()
    lp.projects = {"charm-watcher": project}

    searcher = LaunchpadSearcher(_make_config(["charm-watcher"]), launchpad=lp)
    candidates = searcher.fetch_all("charm-watcher")

    assert len(candidates) == 2
    assert {c.id for c in candidates} == {"101", "102"}
    call_kwargs = project.searchTasks.call_args.kwargs
    assert "search_text" not in call_kwargs
    assert call_kwargs["omit_duplicates"] is True


def test_fetch_all_returns_empty_for_unknown_project() -> None:
    projects_mock = MagicMock()
    projects_mock.__getitem__ = MagicMock(side_effect=KeyError("charm-missing"))

    lp = MagicMock()
    lp.projects = projects_mock

    searcher = LaunchpadSearcher(_make_config(["charm-missing"]), launchpad=lp)
    candidates = searcher.fetch_all("charm-missing")

    assert candidates == []


def test_search_uses_only_first_query_per_project() -> None:
    """Only the first query is used per project to keep API calls bounded."""
    project = MagicMock()
    project.searchTasks.return_value = [_make_task(1, "Bug one")]

    lp = MagicMock()
    lp.projects = {"charm-nova-compute": project}

    config = _make_config(["charm-nova-compute"])
    searcher = LaunchpadSearcher(config, launchpad=lp)

    searcher.search(["QueuePool TimeoutError", "QueuePool limit", "apscheduler eventlet"])

    project.searchTasks.assert_called_once_with(
        search_text="QueuePool TimeoutError",
        status=["New", "Confirmed"],
        omit_duplicates=True,
    )
