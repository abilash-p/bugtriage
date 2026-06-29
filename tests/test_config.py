"""Tests for bugtriage.config."""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from bugtriage.config import (
    ConfigError,
    GerritTrackerConfig,
    GithubTrackerConfig,
    LaunchpadTrackerConfig,
    load_config,
)

VALID_SOURCES = [
    "https://bugs.launchpad.net/nova",
    "https://bugs.launchpad.net/charm-nova-compute",
    "https://review.opendev.org/openstack/nova",
]

VALID_LLM = {
    "base_url": "https://openrouter.ai/api/v1",
    "model": "anthropic/claude-3-5-haiku-20241022",
}


def _write(path: Path, content: object) -> Path:
    path.write_text(yaml.safe_dump(content))
    return path


def test_load_config_valid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    sources = _write(tmp_path / "sources.yaml", VALID_SOURCES)
    llm = _write(tmp_path / "llm.yaml", VALID_LLM)

    config = load_config(sources_path=sources, llm_path=llm, env_path=tmp_path / ".env")

    lp = next(t for t in config.trackers if isinstance(t, LaunchpadTrackerConfig))
    assert "nova" in lp.scope.projects
    assert "charm-nova-compute" in lp.scope.projects
    gerrit = next(t for t in config.trackers if isinstance(t, GerritTrackerConfig))
    assert "openstack/nova" in gerrit.scope.projects
    assert config.llm.model == "anthropic/claude-3-5-haiku-20241022"


def test_load_config_fix_released_included_by_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    sources = _write(tmp_path / "sources.yaml", ["https://bugs.launchpad.net/watcher"])
    llm = _write(tmp_path / "llm.yaml", VALID_LLM)

    config = load_config(sources_path=sources, llm_path=llm, env_path=tmp_path / ".env")

    lp = next(t for t in config.trackers if isinstance(t, LaunchpadTrackerConfig))
    assert "Fix Released" in lp.search.statuses


def test_load_config_missing_sources(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        load_config(
            sources_path=tmp_path / "missing.yaml",
            llm_path=_write(tmp_path / "llm.yaml", VALID_LLM),
            env_path=tmp_path / ".env",
        )


def test_load_config_missing_llm(tmp_path: Path) -> None:
    sources = _write(tmp_path / "sources.yaml", VALID_SOURCES)

    with pytest.raises(ConfigError, match="not found"):
        load_config(
            sources_path=sources,
            llm_path=tmp_path / "missing.yaml",
            env_path=tmp_path / ".env",
        )


def test_load_config_sources_not_a_list(tmp_path: Path) -> None:
    sources = tmp_path / "sources.yaml"
    sources.write_text("trackers:\n  - name: old-style\n")
    llm = _write(tmp_path / "llm.yaml", VALID_LLM)

    with pytest.raises(ConfigError, match="YAML list"):
        load_config(sources_path=sources, llm_path=llm, env_path=tmp_path / ".env")


def test_load_config_unknown_url_scheme(tmp_path: Path) -> None:
    sources = _write(tmp_path / "sources.yaml", ["jira://my-instance/project/FOO"])
    llm = _write(tmp_path / "llm.yaml", VALID_LLM)

    with pytest.raises(ConfigError, match="Cannot determine tracker type"):
        load_config(sources_path=sources, llm_path=llm, env_path=tmp_path / ".env")


def test_load_config_github_missing_token_drops_tracker(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    # Mix LP + GitHub so LP tracker still makes the config valid.
    sources = _write(
        tmp_path / "sources.yaml",
        ["https://bugs.launchpad.net/nova", "https://github.com/openstack/nova"],
    )
    llm = _write(tmp_path / "llm.yaml", VALID_LLM)

    config = load_config(sources_path=sources, llm_path=llm, env_path=tmp_path / ".env")

    # GitHub tracker should be silently dropped; LP tracker should remain.
    tracker_types = [type(t) for t in config.trackers]
    assert GithubTrackerConfig not in tracker_types
    assert LaunchpadTrackerConfig in tracker_types


def test_load_config_github_with_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setenv("GITHUB_TOKEN", "fake-token")
    sources = _write(tmp_path / "sources.yaml", ["https://github.com/openstack/nova"])
    llm = _write(tmp_path / "llm.yaml", VALID_LLM)

    config = load_config(sources_path=sources, llm_path=llm, env_path=tmp_path / ".env")

    gh = next(t for t in config.trackers if isinstance(t, GithubTrackerConfig))
    assert "openstack/nova" in gh.scope.repos
