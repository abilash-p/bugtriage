"""Tests for bugtriage.report. LLM client is fully mocked."""

from __future__ import annotations

from unittest.mock import MagicMock

from bugtriage.brief import IssueBrief
from bugtriage.report import BugReportDraft, draft_report


def test_draft_report_calls_complete_json_with_brief_text() -> None:
    brief = IssueBrief(
        description="Watcher audits stuck in pending state, never transition to done.",
        components=["charm-watcher"],
        logs="sqlalchemy.exc.TimeoutError: QueuePool limit of size 5 overflow 50 reached",
    )
    expected = BugReportDraft(
        title="charm-watcher: audit jobs stuck in pending due to SQLAlchemy connection pool exhaustion",  # noqa: E501
        body="## Summary\nAudit jobs never transition...",
        missing_info=["Exact charm version", "Juju version"],
    )
    client = MagicMock()
    client.complete_json.return_value = expected

    result = draft_report(brief, client)

    assert result.title == expected.title
    args, kwargs = client.complete_json.call_args
    messages, schema = args
    assert schema is BugReportDraft
    assert "Watcher audits" in messages[0]["content"]
    assert "QueuePool" in messages[0]["content"]
    assert "system" in kwargs
    assert "JSON" in kwargs["system"]


def test_draft_report_returns_draft_with_missing_info() -> None:
    brief = IssueBrief(description="Something broke.", components=["charm-watcher"])
    client = MagicMock()
    client.complete_json.return_value = BugReportDraft(
        title="charm-watcher: something broke",
        body="## Summary\nbroke",
        missing_info=["Juju version", "charm channel"],
    )

    result = draft_report(brief, client)

    assert result.missing_info == ["Juju version", "charm channel"]
