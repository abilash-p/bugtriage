"""Tests for bugtriage.search.base.significant_tokens."""

from __future__ import annotations

from bugtriage.search.base import significant_tokens


def test_significant_tokens_drops_short_tokens() -> None:
    assert "of" not in significant_tokens("loss of connectivity")
    assert "connectivity" in significant_tokens("loss of connectivity")


def test_significant_tokens_drops_generic_tracker_names() -> None:
    tokens = significant_tokens("launchpad: charm-ovn-central")
    assert "launchpad" not in tokens
    assert "charm" not in tokens
    assert "ovn" in tokens
    assert "central" in tokens


def test_significant_tokens_lowercases_input() -> None:
    assert significant_tokens("OVN") == significant_tokens("ovn")


def test_significant_tokens_empty_string() -> None:
    assert significant_tokens("") == set()
