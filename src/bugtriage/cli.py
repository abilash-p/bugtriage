"""Typer entrypoint for the bugtriage CLI."""

from __future__ import annotations

import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from pathlib import Path

import typer
from rich.console import Console
from rich.rule import Rule
from rich.status import Status
from rich.table import Table
from rich.text import Text

from bugtriage import __version__
from bugtriage.brief import IssueBrief, load_brief
from bugtriage.config import (
    ConfigError,
    GerritTrackerConfig,
    GithubTrackerConfig,
    LaunchpadTrackerConfig,
    TrackerConfig,
    load_config,
)
from bugtriage.llm import LLMClient, LLMError
from bugtriage.prefilter import prefilter_candidates
from bugtriage.rank import RankedCandidate, rank_candidates
from bugtriage.report import draft_report
from bugtriage.search import BugCandidate, build_searchers
from bugtriage.search.base import significant_tokens
from bugtriage.search.github import GithubSearcher
from bugtriage.search.launchpad import LaunchpadSearcher

_log_level = os.environ.get("BUGTRIAGE_LOG_LEVEL", "WARNING").upper()
logging.basicConfig(
    level=getattr(logging, _log_level, logging.WARNING),
    format="%(name)s %(levelname)s %(message)s",
)

logger = logging.getLogger(__name__)

app = typer.Typer(
    help="Bug Triage Assistant — find existing bug reports before filing a new one.",
    no_args_is_help=True,
)
config_app = typer.Typer(help="Inspect and validate sources.yaml / .env.")
app.add_typer(config_app, name="config")

console = Console()

ISSUE_OPTION_HELP = (
    "Path to an issue brief markdown file (see ISSUE_BRIEF_TEMPLATE.md). "
    "If omitted: reads from stdin when piped, or prompts interactively."
)


def _extract_search_text(brief: IssueBrief) -> str:
    """Build a single search string from the brief without any LLM call."""
    parts: list[str] = []
    if brief.description:
        first_sentence = brief.description.split(".")[0].strip()
        parts.append(first_sentence[:120])
    if brief.logs:
        for line in brief.logs.splitlines():
            line = line.strip()
            if len(line) > 15:
                parts.append(line[:150])
                break
    return " ".join(parts)


def _phase1_fetch(
    components: list[str],
    lp_searcher: LaunchpadSearcher | None,
    gh_searcher: GithubSearcher | None,
    debug: bool,
    status: Status | None = None,
) -> list[BugCandidate]:
    """Fetch bugs/issues for each specified component in parallel.

    Each component is token-matched against configured projects/repos in
    sources.yaml. A single component can match both a Launchpad project and a
    GitHub repo — both get fetched. Unmatched components are skipped with a warning.
    Fetches all active bugs without a keyword filter — BM25 + LLM ranking happens locally.
    """
    seen: set[tuple[str, str]] = set()
    jobs: list[tuple[str, str]] = []

    def _add(project: str, kind: str) -> None:
        key = (project.lower(), kind)
        if key not in seen:
            seen.add(key)
            jobs.append((project, kind))

    for comp in components:
        comp_tokens = significant_tokens(comp)
        matched = False

        if gh_searcher and comp_tokens:
            for repo in gh_searcher._config.scope.repos:
                if significant_tokens(repo) & comp_tokens:
                    _add(repo, "github")
                    matched = True

        if lp_searcher and comp_tokens:
            for project in lp_searcher._config.scope.projects:
                if significant_tokens(project) & comp_tokens:
                    _add(project, "launchpad")
                    matched = True

        if not matched:
            console.print(
                f"[yellow]Component {comp!r} did not match any project in sources.yaml"
                " — skipping. Add it to sources.yaml to include it in the search.[/yellow]"
            )

    candidates: dict[tuple[str, str], BugCandidate] = {}
    timings: dict[tuple[str, str], float] = {}

    def _fetch(comp: str, kind: str) -> list[BugCandidate]:
        if status:
            status.update(f"[bold]Fetching:[/bold] {comp} ({kind})...")
        t0 = time.monotonic()
        if kind == "github" and gh_searcher:
            results = gh_searcher.fetch_all(comp)
        elif kind == "launchpad" and lp_searcher:
            results = lp_searcher.fetch_all(comp)
        else:
            results = []
        timings[(comp, kind)] = time.monotonic() - t0
        return results

    with ThreadPoolExecutor(max_workers=4) as ex:
        future_map = {ex.submit(_fetch, c, k): (c, k) for c, k in jobs}
        for fut in as_completed(future_map):
            comp, kind = future_map[fut]
            try:
                results = fut.result()
            except Exception as exc:
                logger.warning("fetch_all failed for %s (%s): %s", comp, kind, exc)
                results = []
                timings[(comp, kind)] = 0.0
            if debug:
                console.print(f"[dim]Phase 1: {comp} ({kind}) → {len(results)} bugs fetched[/dim]")
            for c in results:
                candidates[(c.tracker, c.id)] = c

    if timings:
        for (comp, kind), elapsed in sorted(timings.items(), key=lambda x: -x[1]):
            console.print(f"  [dim]{comp} ({kind}): {elapsed:.1f}s[/dim]")

    return list(candidates.values())


@app.command()
def search(
    issue: Path | None = typer.Option(None, "--issue", help=ISSUE_OPTION_HELP),
    debug: bool = typer.Option(False, "--debug", help="Show phase counts and fetch details."),
    json_output: bool = typer.Option(False, "--json", help="Emit raw JSON instead of a table."),
) -> None:
    """Search configured trackers for bug reports matching an issue brief."""
    try:
        config = load_config()
    except ConfigError as exc:
        console.print(f"[red]Config error:[/red]\n{exc}")
        raise typer.Exit(code=1) from exc

    brief = load_brief(issue, console)
    if brief.is_empty():
        console.print("[red]Issue brief is empty — nothing to search for.[/red]")
        raise typer.Exit(code=1)

    llm_client = LLMClient(config.llm)

    with console.status("[bold]Connecting to trackers...[/bold]") as status:
        searchers = build_searchers(config)

        lp_searcher = next((s for s in searchers.values() if isinstance(s, LaunchpadSearcher)), None)
        gh_searcher = next((s for s in searchers.values() if isinstance(s, GithubSearcher)), None)

        # Phase 1 — targeted fetch for explicitly specified components
        if brief.components and (lp_searcher or gh_searcher):
            phase1 = _phase1_fetch(brief.components, lp_searcher, gh_searcher, debug, status)
            if phase1:
                status.update(
                    f"[bold]Filtering:[/bold] {len(phase1)} bugs with BM25..."
                )
                prefiltered = prefilter_candidates(brief, phase1)
                status.update(
                    f"[bold]Ranking:[/bold] {len(prefiltered)} candidates with LLM..."
                )
                try:
                    ranked = rank_candidates(brief, prefiltered, llm_client)
                except LLMError as exc:
                    console.print(f"[red]LLM error during ranking:[/red] {exc}")
                    ranked = []

                if any(r.confidence in ("medium", "high") for r in ranked):
                    _display_ranked(ranked, config, json_output, source="targeted component search")
                    return

                if debug and ranked:
                    console.print(
                        "[dim]Phase 1: all results low-confidence — running broad search.[/dim]"
                    )

        # Phase 2 — broad keyword search across all configured trackers
        search_text = _extract_search_text(brief)
        if debug:
            console.print(f"[dim]Phase 2: search text: {search_text!r}[/dim]")

        status.update("[bold]Phase 2:[/bold] searching all trackers for keywords...")
        all_candidates: dict[tuple[str, str], BugCandidate] = {}
        with ThreadPoolExecutor(max_workers=8) as executor:
            future_map = {
                executor.submit(searcher.search, [search_text]): name
                for name, searcher in searchers.items()
            }
            for fut in as_completed(future_map):
                name = future_map[fut]
                status.update(f"[bold]Searching:[/bold] {name}...")
                try:
                    results = fut.result()
                except Exception as exc:
                    logger.warning("Search failed for %s: %s", name, exc)
                    results = []
                if debug:
                    console.print(f"[dim]Phase 2: {name} → {len(results)} candidate(s)[/dim]")
                for c in results:
                    all_candidates[(c.tracker, c.id)] = c

        candidates = list(all_candidates.values())

        if not candidates:
            if json_output:
                console.print_json(data=[])
                return
            console.print("\n[yellow]No candidates found across configured trackers.[/yellow]")
            console.print("Run [bold]bugtriage report --issue FILE[/bold] to draft a new bug report.")
            return

        status.update(f"[bold]Filtering:[/bold] {len(candidates)} candidates with BM25...")
        prefiltered = prefilter_candidates(brief, candidates)
        status.update(f"[bold]Ranking:[/bold] {len(prefiltered)} candidates with LLM...")
        try:
            ranked = rank_candidates(brief, prefiltered, llm_client)
        except LLMError as exc:
            console.print(f"[red]LLM error during ranking:[/red] {exc}")
            raise typer.Exit(code=1) from exc

    if not ranked:
        if json_output:
            console.print_json(data=[])
            return
        console.print("\n[yellow]No candidates ranked as plausible matches.[/yellow]")
        console.print("Run [bold]bugtriage report --issue FILE[/bold] to draft a new bug report.")
        return

    _display_ranked(ranked, config, json_output, source="broad search")


@app.command()
def report(
    issue: Path | None = typer.Option(None, "--issue", help=ISSUE_OPTION_HELP),
    target: str | None = typer.Option(
        None, "--target", help="Tracker to format the report for (key from sources.yaml)."
    ),
    json_output: bool = typer.Option(False, "--json", help="Emit raw JSON."),
) -> None:
    """Generate a copy-pasteable bug report when no existing bug matches."""
    try:
        config = load_config()
    except ConfigError as exc:
        console.print(f"[red]Config error:[/red]\n{exc}")
        raise typer.Exit(code=1) from exc

    brief = load_brief(issue, console)
    if brief.is_empty():
        console.print("[red]Issue brief is empty — nothing to draft from.[/red]")
        raise typer.Exit(code=1)

    llm_client = LLMClient(config.llm)
    try:
        draft = draft_report(brief, llm_client)
    except LLMError as exc:
        console.print(f"[red]LLM error:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    if json_output:
        console.print_json(data=draft.model_dump())
        return

    console.print()
    console.print(Rule("[bold]Bug Report Draft[/bold]"))
    console.print()
    console.print(Text("TITLE", style="bold dim"))
    console.print(draft.title)
    console.print()
    console.print(Rule())
    console.print()
    console.print(Text("BODY", style="bold dim"))
    console.print(draft.body)
    console.print()
    console.print(Rule())

    if draft.missing_info:
        console.print()
        console.print(Text("MISSING INFORMATION", style="bold yellow"))
        for item in draft.missing_info:
            console.print(f"  • {item}")
    console.print()



def _display_ranked(
    ranked: list[RankedCandidate],
    config: object,
    json_output: bool,
    source: str = "",
) -> None:
    if json_output:
        console.print_json(
            data=[
                {**asdict(r.candidate), "reasoning": r.reasoning, "confidence": r.confidence}
                for r in ranked
            ]
        )
        return

    title = f"Ranked candidates (top {len(ranked)})"
    if source:
        title += f" — {source}"
    table = Table(title=title)
    table.add_column("#")
    table.add_column("title")
    if config.output.show_confidence:  # type: ignore[attr-defined]
        table.add_column("conf")
    table.add_column("url")
    if config.output.show_reasoning:  # type: ignore[attr-defined]
        table.add_column("reasoning")

    truncate = config.output.truncate_title_chars  # type: ignore[attr-defined]
    for i, r in enumerate(ranked, start=1):
        row = [str(i), r.candidate.title[:truncate]]
        if config.output.show_confidence:  # type: ignore[attr-defined]
            row.append(_confidence_text(r.confidence))
        row.append(r.candidate.url)
        if config.output.show_reasoning:  # type: ignore[attr-defined]
            row.append(r.reasoning)
        table.add_row(*row)
    console.print(table)


_CONFIDENCE_COLORS = {"high": "green", "medium": "yellow", "low": "red"}


def _confidence_text(confidence: str) -> str:
    color = _CONFIDENCE_COLORS.get(confidence, "white")
    return f"[{color}]{confidence}[/{color}]"


def _scope_summary(tracker: TrackerConfig) -> str:
    if isinstance(tracker, (LaunchpadTrackerConfig, GerritTrackerConfig)):
        n = len(tracker.scope.projects)
        return f"{n} project{'s' if n != 1 else ''}"
    if isinstance(tracker, GithubTrackerConfig):
        parts = []
        if tracker.scope.orgs:
            parts.append(f"{len(tracker.scope.orgs)} org(s)")
        if tracker.scope.repos:
            parts.append(f"{len(tracker.scope.repos)} repo(s)")
        return ", ".join(parts) if parts else "(empty scope)"
    return "-"


@config_app.command("check")
def config_check() -> None:
    """Validate sources.yaml + .env and print what would be searched."""
    try:
        config = load_config()
    except ConfigError as exc:
        console.print(f"[red]Config error:[/red]\n{exc}")
        raise typer.Exit(code=1) from exc

    table = Table(title="Trackers")
    table.add_column("name")
    table.add_column("type")
    table.add_column("enabled")
    table.add_column("scope")

    for tracker in config.trackers:
        enabled = "[green]yes[/green]" if tracker.enabled else "[dim]no[/dim]"
        table.add_row(tracker.name, tracker.type, enabled, _scope_summary(tracker))

    console.print(table)
    console.print(f"\n[bold]LLM[/bold]: {config.llm.model} @ {config.llm.base_url}")
    console.print(f"[bold]Default report target[/bold]: {config.output.default_target_tracker}")
    n_enabled = len(config.enabled_trackers)
    console.print(f"\n[green]OK[/green] — {n_enabled} tracker(s) enabled and ready to search.")


@app.command(name="llm-ping")
def llm_ping() -> None:
    """Send a tiny prompt to the configured LLM endpoint and print the response."""
    try:
        config = load_config()
    except ConfigError as exc:
        console.print(f"[red]Config error:[/red]\n{exc}")
        raise typer.Exit(code=1) from exc

    client = LLMClient(config.llm)
    console.print(f"[bold]Endpoint:[/bold] {config.llm.base_url}")
    console.print(f"[bold]Model:[/bold] {config.llm.model}")

    try:
        response = client.complete(
            [{"role": "user", "content": "Reply with exactly one word: pong"}]
        )
    except LLMError as exc:
        console.print(f"[red]LLM error:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    console.print(f"[bold]Response:[/bold] {response.strip()}")


@app.command()
def version() -> None:
    """Print the bugtriage version."""
    console.print(__version__)


if __name__ == "__main__":
    app()
