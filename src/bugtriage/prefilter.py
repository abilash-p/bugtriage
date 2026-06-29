"""BM25 prefilter: narrows search candidates before the LLM ranks them."""

from __future__ import annotations

import re

from rank_bm25 import BM25Okapi

from bugtriage.brief import IssueBrief
from bugtriage.search import BugCandidate

DEFAULT_TOP_N = 20

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def prefilter_candidates(
    brief: IssueBrief, candidates: list[BugCandidate], top_n: int = DEFAULT_TOP_N
) -> list[BugCandidate]:
    """Return the `top_n` candidates whose title+snippet best match the brief.

    Scored with BM25 against the merged text of all brief sections. If there are
    `top_n` or fewer candidates, or none of them have any text to score, returns
    the input unchanged (truncated to `top_n`).
    """
    if len(candidates) <= top_n:
        return candidates

    corpus = [_tokenize(f"{c.title}\n{c.snippet}") for c in candidates]
    if not any(corpus):
        return candidates[:top_n]

    bm25 = BM25Okapi(corpus)
    query = _tokenize(brief.to_text())
    return bm25.get_top_n(query, candidates, n=top_n)
