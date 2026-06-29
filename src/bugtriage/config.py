"""Config loading: sources.yaml (URL list) + llm.yaml + .env."""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlparse

_logger = logging.getLogger(__name__)

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator


class ConfigError(Exception):
    """Raised when config files fail to load or validate."""


class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True)


# ---------------------------------------------------------------------------
# Internal tracker config models — used by search adapters, not user-facing.
# ---------------------------------------------------------------------------

class LaunchpadAuth(FrozenModel):
    mode: Literal["anonymous", "authenticated"] = "anonymous"


class LaunchpadScope(FrozenModel):
    projects: list[str]


class LaunchpadSearch(FrozenModel):
    statuses: list[str] = [
        "New", "Confirmed", "Triaged", "In Progress", "Fix Committed", "Fix Released"
    ]
    max_results: int = 30


class LaunchpadTrackerConfig(FrozenModel):
    type: Literal["launchpad"] = "launchpad"
    name: str = "launchpad"
    enabled: bool = True
    auth: LaunchpadAuth = LaunchpadAuth()
    scope: LaunchpadScope
    search: LaunchpadSearch = LaunchpadSearch()


class GerritAuth(FrozenModel):
    mode: Literal["anonymous", "authenticated"] = "anonymous"
    user_env_var: str | None = None
    password_env_var: str | None = None

    @model_validator(mode="after")
    def _authenticated_needs_env_vars(self) -> GerritAuth:
        if self.mode == "authenticated" and not (self.user_env_var and self.password_env_var):
            raise ValueError(
                "auth.mode 'authenticated' requires both user_env_var and password_env_var"
            )
        return self


class GerritScope(FrozenModel):
    projects: list[str]


class GerritSearch(FrozenModel):
    statuses: list[str] = ["open", "merged"]
    max_results: int = 20


class GerritTrackerConfig(FrozenModel):
    type: Literal["gerrit"] = "gerrit"
    name: str
    enabled: bool = True
    base_url: str
    auth: GerritAuth = GerritAuth()
    scope: GerritScope
    search: GerritSearch = GerritSearch()


class GithubAuth(FrozenModel):
    env_var: str = "GITHUB_TOKEN"


class GithubScope(FrozenModel):
    orgs: list[str] = []
    repos: list[str] = []


class GithubSearch(FrozenModel):
    include_closed: bool = True
    include_prs: bool = False
    max_results: int = 30


class GithubTrackerConfig(FrozenModel):
    type: Literal["github"] = "github"
    name: str = "github"
    enabled: bool = True
    auth: GithubAuth = GithubAuth()
    scope: GithubScope = GithubScope()
    search: GithubSearch = GithubSearch()


TrackerConfig = Annotated[
    LaunchpadTrackerConfig | GerritTrackerConfig | GithubTrackerConfig,
    Field(discriminator="type"),
]


# ---------------------------------------------------------------------------
# LLM config (from llm.yaml)
# ---------------------------------------------------------------------------

class LLMConfig(FrozenModel):
    base_url: str
    api_key: str
    model: str
    temperature: float = 0.2
    request_timeout_s: int = 180


class _LLMYaml(BaseModel):
    base_url: str
    model: str
    temperature: float = 0.2
    request_timeout_s: int = 180


# ---------------------------------------------------------------------------
# Output config (hardcoded defaults — no user config needed)
# ---------------------------------------------------------------------------

class OutputConfig(FrozenModel):
    default_target_tracker: str = "launchpad"
    show_reasoning: bool = True
    show_confidence: bool = True
    truncate_title_chars: int = 80


# ---------------------------------------------------------------------------
# Top-level Config
# ---------------------------------------------------------------------------

class Config:
    """Assembled runtime configuration built from sources.yaml + llm.yaml."""

    def __init__(
        self,
        trackers: list[TrackerConfig],
        llm: LLMConfig,
        output: OutputConfig | None = None,
    ) -> None:
        self.trackers = trackers
        self.llm = llm
        self.output = output or OutputConfig(
            default_target_tracker=next(
                (t.name for t in trackers if isinstance(t, LaunchpadTrackerConfig)),
                trackers[0].name if trackers else "launchpad",
            )
        )

    @property
    def enabled_trackers(self) -> list[TrackerConfig]:
        return [t for t in self.trackers if t.enabled]


# ---------------------------------------------------------------------------
# URL parsing — converts a flat URL list into internal tracker configs
# ---------------------------------------------------------------------------

_LAUNCHPAD_HOSTS = {"bugs.launchpad.net"}
_GITHUB_HOSTS = {"github.com"}


def _parse_tracker_urls(urls: list[str]) -> list[TrackerConfig]:
    """Convert a flat list of tracker URLs into TrackerConfig objects.

    Groups all Launchpad URLs into one LaunchpadTrackerConfig, all GitHub URLs
    into one GithubTrackerConfig, and each unique Gerrit host into its own
    GerritTrackerConfig.
    """
    lp_projects: list[str] = []
    gh_repos: list[str] = []
    gh_orgs: list[str] = []
    gerrit_projects: dict[str, list[str]] = {}

    for raw in urls:
        url = raw.strip() if isinstance(raw, str) else ""
        if not url or url.startswith("#"):
            continue
        try:
            parsed = urlparse(url)
        except Exception as exc:
            raise ConfigError(f"Invalid URL in sources.yaml: {url!r}") from exc

        if parsed.scheme != "https":
            raise ConfigError(
                f"Cannot determine tracker type from URL: {url!r}\n"
                "Expected format: https://bugs.launchpad.net/<project>, "
                "https://github.com/<org>/<repo>, or https://<gerrit-host>/<project>"
            )

        netloc = parsed.netloc.lower()
        path = parsed.path.strip("/")

        if netloc in _LAUNCHPAD_HOSTS:
            if not path:
                raise ConfigError(f"Launchpad URL missing project name: {url!r}")
            lp_projects.append(path)
        elif netloc in _GITHUB_HOSTS:
            # Strip GitHub UI path suffixes (/issues, /pulls, /blob/…, etc.)
            _GH_UI_SUFFIXES = ("/issues", "/pulls", "/blob", "/tree", "/wiki")
            for suffix in _GH_UI_SUFFIXES:
                if path.endswith(suffix) or f"{suffix}/" in path:
                    path = path.split(suffix)[0]
                    break
            parts = path.split("/", 1)
            if len(parts) == 1:
                gh_orgs.append(parts[0])
            else:
                gh_repos.append(f"{parts[0]}/{parts[1]}")
        else:
            base = f"{parsed.scheme}://{parsed.netloc}"
            gerrit_projects.setdefault(base, []).append(path)

    trackers: list[TrackerConfig] = []

    if lp_projects:
        trackers.append(
            LaunchpadTrackerConfig(scope=LaunchpadScope(projects=lp_projects))
        )

    if gh_repos or gh_orgs:
        trackers.append(
            GithubTrackerConfig(scope=GithubScope(repos=gh_repos, orgs=gh_orgs))
        )

    for base_url, projects in gerrit_projects.items():
        slug = urlparse(base_url).netloc.replace(".", "-")
        trackers.append(
            GerritTrackerConfig(
                name=f"gerrit-{slug}",
                base_url=base_url,
                scope=GerritScope(projects=projects),
            )
        )

    return trackers


# ---------------------------------------------------------------------------
# File loading helpers
# ---------------------------------------------------------------------------

def _load_dotenv(env_path: Path) -> None:
    if not env_path.exists():
        return
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


def _load_llm(llm_path: Path) -> LLMConfig:
    if not llm_path.exists():
        raise ConfigError(
            f"{llm_path} not found — copy llm.yaml.example to {llm_path} "
            "and set base_url and model."
        )
    raw = yaml.safe_load(llm_path.read_text()) or {}
    try:
        m = _LLMYaml.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(f"Invalid {llm_path}: {exc}") from exc

    api_key = os.environ.get("OPENROUTER_API_KEY", "")
    if not api_key:
        raise ConfigError("OPENROUTER_API_KEY not set — add it to .env")

    return LLMConfig(
        base_url=m.base_url,
        model=m.model,
        api_key=api_key,
        temperature=m.temperature,
        request_timeout_s=m.request_timeout_s,
    )


def _check_env_vars(trackers: list[TrackerConfig]) -> list[TrackerConfig]:
    """Return trackers with missing-token GitHub trackers removed (warned, not fatal)."""
    result = []
    for tracker in trackers:
        if isinstance(tracker, GithubTrackerConfig) and tracker.enabled:
            if not os.environ.get(tracker.auth.env_var):
                _logger.warning(
                    "GitHub tracker skipped: env var '%s' not set. "
                    "Add it to .env to enable GitHub search.",
                    tracker.auth.env_var,
                )
                continue
        result.append(tracker)
    return result


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def load_config(
    sources_path: Path = Path("sources.yaml"),
    llm_path: Path = Path("llm.yaml"),
    env_path: Path = Path(".env"),
) -> Config:
    """Load sources.yaml (URL list) + llm.yaml, returning a validated Config."""
    if not sources_path.exists():
        raise ConfigError(
            f"{sources_path} not found — copy sources.yaml.example to {sources_path} "
            "and list your tracker URLs."
        )

    _load_dotenv(env_path)

    raw = yaml.safe_load(sources_path.read_text())
    if not isinstance(raw, list):
        raise ConfigError(
            f"{sources_path} must be a YAML list of tracker URLs.\n"
            "Example:\n"
            "  - https://bugs.launchpad.net/watcher\n"
            "  - https://github.com/openstack/watcher\n"
            "(See sources.yaml.example)"
        )

    trackers = _parse_tracker_urls(raw)
    if not trackers:
        raise ConfigError(f"{sources_path} contains no valid tracker URLs.")

    trackers = _check_env_vars(trackers)
    llm = _load_llm(llm_path)

    return Config(trackers=trackers, llm=llm)


# Alias for any code that still imports SourcesConfig
SourcesConfig = Config
