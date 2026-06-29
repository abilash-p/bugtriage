"""Launchpad search adapter (anonymous launchpadlib)."""

from __future__ import annotations

import logging
import re
import threading
from typing import Any

from launchpadlib.launchpad import Launchpad

from bugtriage.config import LaunchpadTrackerConfig
from bugtriage.search.base import BugCandidate

logger = logging.getLogger(__name__)

APP_NAME = "bugtriage"
_MAX_SEARCH_PROJECTS = 8

# Launchpad's searchTasks full-text search breaks on long queries, special
# characters, and common stop words. Strip punctuation, drop stop words,
# and cap at 5 significant words — empirically the sweet spot for LP search.
_PUNCT_RE = re.compile(r"[^\w\s]")
_LP_STOP_WORDS = frozenset(
    "of the in at from to and or with is are was were be been a an"
    " this that it its for on by exc".split()
)


def _lp_query(text: str, max_words: int = 5) -> str:
    clean = _PUNCT_RE.sub(" ", text)
    words = [
        w for w in clean.split()
        if len(w) >= 3 and w.lower() not in _LP_STOP_WORDS
    ]
    return " ".join(words[:max_words])


class LaunchpadSearcher:
    """Searches one or more Launchpad projects via `searchTasks`."""

    def __init__(self, config: LaunchpadTrackerConfig, launchpad: Any | None = None) -> None:
        self._config = config
        self._lp = launchpad or Launchpad.login_anonymously(
            APP_NAME, "production", version="devel"
        )
        # httplib2 (used by launchpadlib) is not thread-safe; the CLI calls
        # search() from multiple threads so serialize all LP calls with a lock.
        self._lock = threading.Lock()

    def search(self, queries: list[str]) -> list[BugCandidate]:
        max_results = self._config.search.max_results
        projects = self._config.scope.projects[:_MAX_SEARCH_PROJECTS]
        candidates: dict[str, BugCandidate] = {}

        with self._lock:
            for project_name in projects:
                if len(candidates) >= max_results:
                    break
                try:
                    project = self._lp.projects[project_name]
                except KeyError:
                    logger.debug("Launchpad project %r not found, skipping", project_name)
                    continue

                for query in queries[:1]:
                    if len(candidates) >= max_results:
                        break
                    clean_query = _lp_query(query)
                    logger.debug(
                        "LP searchTasks: project=%r query=%r statuses=%r",
                        project_name,
                        clean_query,
                        self._config.search.statuses,
                    )
                    tasks = project.searchTasks(
                        search_text=clean_query,
                        status=self._config.search.statuses,
                        omit_duplicates=True,
                    )
                    hits = list(tasks[:max_results])
                    logger.debug(
                        "LP searchTasks: project=%r query=%r → %d result(s)",
                        project_name, clean_query, len(hits),
                    )
                    for task in hits:
                        bug = task.bug
                        bug_id = str(bug.id)
                        if bug_id in candidates:
                            continue
                        candidates[bug_id] = BugCandidate(
                            id=bug_id,
                            url=f"https://bugs.launchpad.net/bugs/{bug_id}",
                            tracker=self._config.name,
                            title=bug.title,
                            snippet=(bug.description or ""),
                            status=task.status,
                            updated_at=str(bug.date_last_updated),
                            raw={"project": project_name, "query": query},
                        )
                        if len(candidates) >= max_results:
                            break

        return list(candidates.values())

    def fetch_all(self, project_slug: str) -> list[BugCandidate]:
        """Fetch all active bugs from an LP project without a keyword filter.

        Bypasses LP's weak full-text search — callers apply BM25 and LLM
        ranking locally. Capped at 200 bugs per project.
        """
        _MAX = 200
        candidates: list[BugCandidate] = []
        seen: set[str] = set()
        with self._lock:
            try:
                project = self._lp.projects[project_slug]
            except KeyError:
                logger.warning("LP project %r not found — skipping fetch_all", project_slug)
                return []
            logger.debug(
                "LP fetch_all: project=%r statuses=%r", project_slug, self._config.search.statuses
            )
            tasks = project.searchTasks(
                status=self._config.search.statuses,
                omit_duplicates=True,
            )
            for task in tasks:
                if len(candidates) >= _MAX:
                    break
                bug = task.bug
                bug_id = str(bug.id)
                if bug_id in seen:
                    continue
                seen.add(bug_id)
                candidates.append(BugCandidate(
                    id=bug_id,
                    url=f"https://bugs.launchpad.net/bugs/{bug_id}",
                    tracker=self._config.name,
                    title=bug.title,
                    snippet=(bug.description or ""),
                    status=task.status,
                    updated_at=str(bug.date_last_updated),
                    raw={"project": project_slug},
                ))
        logger.debug("LP fetch_all: project=%r → %d bug(s)", project_slug, len(candidates))
        return candidates
