"""Tests for bugtriage.prefilter (BM25 over title+snippet, no LLM)."""

from __future__ import annotations

from bugtriage.brief import IssueBrief
from bugtriage.prefilter import prefilter_candidates
from bugtriage.search import BugCandidate


def _candidate(id_: str, title: str, snippet: str = "") -> BugCandidate:
    return BugCandidate(
        id=id_,
        url=f"https://example/{id_}",
        tracker="launchpad-charms",
        title=title,
        snippet=snippet,
        status="New",
        updated_at="2026-01-01T00:00:00+00:00",
    )


def test_prefilter_returns_input_unchanged_when_under_top_n() -> None:
    brief = IssueBrief(description="nova-compute fails with PortBindingFailed")
    candidates = [_candidate("1", "unrelated bug"), _candidate("2", "another unrelated bug")]

    result = prefilter_candidates(brief, candidates, top_n=10)

    assert result == candidates


def test_prefilter_ranks_matching_candidate_first() -> None:
    brief = IssueBrief(
        description=(
            "nova-compute fails to spawn instances with PortBindingFailed "
            "errors after OVN upgrade"
        )
    )
    candidates = [_candidate(str(i), f"unrelated bug {i}") for i in range(10)]
    candidates.append(
        _candidate(
            "match",
            "nova-compute PortBindingFailed OVN upgrade",
            snippet="Instance failed to spawn: PortBindingFailed",
        )
    )

    result = prefilter_candidates(brief, candidates, top_n=5)

    assert len(result) == 5
    assert result[0].id == "match"
