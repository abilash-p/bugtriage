"""Tests for bugtriage.rank. The LLM client is mocked — no real network calls."""

from __future__ import annotations

from unittest.mock import MagicMock

from bugtriage.brief import IssueBrief
from bugtriage.rank import RankedItem, RankResult, rank_candidates
from bugtriage.search import BugCandidate


def _candidate(id_: str, title: str) -> BugCandidate:
    return BugCandidate(
        id=id_,
        url=f"https://example/{id_}",
        tracker="launchpad-charms",
        title=title,
        snippet="",
        status="New",
        updated_at="2026-01-01T00:00:00+00:00",
    )


def test_rank_candidates_maps_indices_back_to_candidates() -> None:
    brief = IssueBrief(description="nova-compute PortBindingFailed")
    candidates = [
        _candidate("1", "bug one"),
        _candidate("2", "bug two"),
        _candidate("3", "bug three"),
    ]

    client = MagicMock()
    client.complete_json.return_value = RankResult(
        ranked=[
            RankedItem(index=2, reasoning="matches the symptom", confidence="high"),
            RankedItem(index=1, reasoning="weaker match", confidence="low"),
        ]
    )

    ranked = rank_candidates(brief, candidates, client)

    assert [r.candidate.id for r in ranked] == ["2", "1"]
    assert ranked[0].confidence == "high"
    assert ranked[0].reasoning == "matches the symptom"

    args, kwargs = client.complete_json.call_args
    messages, schema = args
    assert schema is RankResult
    assert "bug one" in messages[0]["content"]
    assert "system" in kwargs


def test_rank_candidates_drops_out_of_range_and_duplicate_indices() -> None:
    brief = IssueBrief(description="nova-compute PortBindingFailed")
    candidates = [_candidate("1", "bug one"), _candidate("2", "bug two")]

    client = MagicMock()
    client.complete_json.return_value = RankResult(
        ranked=[
            RankedItem(index=5, reasoning="out of range", confidence="low"),
            RankedItem(index=1, reasoning="ok", confidence="medium"),
            RankedItem(index=1, reasoning="duplicate", confidence="medium"),
        ]
    )

    ranked = rank_candidates(brief, candidates, client)

    assert [r.candidate.id for r in ranked] == ["1"]


def test_rank_candidates_returns_empty_for_no_candidates() -> None:
    brief = IssueBrief(description="nova-compute PortBindingFailed")
    client = MagicMock()

    ranked = rank_candidates(brief, [], client)

    assert ranked == []
    client.complete_json.assert_not_called()
