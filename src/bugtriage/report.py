"""LLM-backed bug report draft generator."""

from __future__ import annotations

import logging

from pydantic import BaseModel, Field

from bugtriage.brief import IssueBrief
from bugtriage.llm import LLMClient
from bugtriage.prompts import load_prompt

logger = logging.getLogger(__name__)


class BugReportDraft(BaseModel):
    title: str
    body: str
    missing_info: list[str] = Field(default_factory=list)


def draft_report(brief: IssueBrief, client: LLMClient) -> BugReportDraft:
    """Ask the LLM to draft a bug report title and body from the brief."""
    return client.complete_json(
        [{"role": "user", "content": f"Issue brief:\n\n{brief.to_text()}"}],
        BugReportDraft,
        system=load_prompt("report"),
    )
