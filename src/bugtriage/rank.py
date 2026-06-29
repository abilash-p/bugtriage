"""LLM ranking: orders prefiltered candidates by relevance with reasoning + confidence.

The model never autonomously declares "this is the bug" — it ranks candidates and
explains why, and the human chooses which (if any) is the actual match.
"""

from __future__ import annotations

import logging
from typing import Literal

from pydantic import BaseModel, Field

from bugtriage.brief import IssueBrief
from bugtriage.llm import LLMClient
from bugtriage.prompts import load_prompt
from bugtriage.search import BugCandidate

logger = logging.getLogger(__name__)

TOP_N = 5


class RankedItem(BaseModel):
    index: int
    reasoning: str
    confidence: Literal["low", "medium", "high"]


class RankResult(BaseModel):
    ranked: list[RankedItem] = Field(default_factory=list)


class RankedCandidate(BaseModel):
    """A candidate joined with the LLM's ranking for display/output."""

    candidate: BugCandidate
    reasoning: str
    confidence: Literal["low", "medium", "high"]

    model_config = {"arbitrary_types_allowed": True}


def _format_candidates(candidates: list[BugCandidate]) -> str:
    lines = []
    for i, c in enumerate(candidates, start=1):
        snippet = c.snippet[:300]
        lines.append(
            f"{i}. [{c.tracker}] {c.title}\n"
            f"   status: {c.status} | updated: {c.updated_at} | url: {c.url}\n"
            f"   snippet: {snippet}"
        )
    return "\n".join(lines)


def rank_candidates(
    brief: IssueBrief, candidates: list[BugCandidate], client: LLMClient
) -> list[RankedCandidate]:
    """Ask the LLM to rank `candidates` (already prefiltered) against `brief`.

    Returns up to `TOP_N` candidates paired with the model's reasoning and
    confidence, in the model's ranked order. Out-of-range or duplicate indices
    in the model's response are dropped.
    """
    if not candidates:
        return []

    user_content = (
        f"Issue brief:\n\n{brief.to_text()}\n\n"
        f"Candidate bug reports:\n\n{_format_candidates(candidates)}"
    )
    result = client.complete_json(
        [{"role": "user", "content": user_content}],
        RankResult,
        system=load_prompt("rank"),
    )

    ranked: list[RankedCandidate] = []
    seen_indices: set[int] = set()
    for item in result.ranked:
        if item.index < 1 or item.index > len(candidates):
            logger.warning("Rank result index %d out of range, dropping", item.index)
            continue
        if item.index in seen_indices:
            continue
        seen_indices.add(item.index)
        ranked.append(
            RankedCandidate(
                candidate=candidates[item.index - 1],
                reasoning=item.reasoning,
                confidence=item.confidence,
            )
        )
        if len(ranked) >= TOP_N:
            break

    return ranked
