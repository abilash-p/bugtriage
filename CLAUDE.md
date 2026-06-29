# CLAUDE.md — Bug Triage Assistant

## What this project is
A CLI tool that helps field engineers find existing bug reports across GitHub, Launchpad, and Gerrit before filing a new one. When no match exists, it drafts a structured bug report — title and body only, copy-paste ready. It does **not** auto-file.

## Hard constraints
- **Runtime LLM**: OpenRouter API (`https://openrouter.ai/api/v1`). API key in `.env` as `OPENROUTER_API_KEY`; model and endpoint in `llm.yaml`. Config changes go in `llm.yaml` only — no code changes.
- **Language**: Python 3.11+
- **Platform**: Ubuntu 24.04+ (target 26.04 LTS)
- **Approved dependencies**: stdlib + `httpx`, `pyyaml`, `pydantic`, `launchpadlib`, `openai`, `typer`, `rich`, `rank_bm25`, `pytest`, `ruff`. Anything else: document the choice in a commit message and proceed.
- **Config-driven**: tracker scope and credentials live in `sources.yaml` and `.env`. Never hardcode repos, orgs, or tokens.
- **No auto-filing**: print title and body for the user to paste. Filing is out of scope.

## Input model: the Issue Brief
The CLI accepts a structured markdown brief with sections for Description, Components, Environment, What changed, and Logs. See `ISSUE_BRIEF_TEMPLATE.md`.

Input modes:
- `bugtriage search --issue ./incident.md` (file)
- `cat incident.md | bugtriage search` (stdin)
- `bugtriage search` (interactive — prompts for each section)

The brief is parsed into an `IssueBrief` pydantic model (5 fields: `description`, `components`, `environment`, `what_changed`, `logs`). All downstream modules operate on this object, never on raw strings.

## Architecture

### Search — two-phase strategy

**Phase 1 — targeted fetch-all** (runs when `brief.components` is non-empty): for each component, token-match it against configured projects/repos in `sources.yaml` using `significant_tokens()`. Matching is fuzzy — `"loki"` matches `canonical/loki-k8s-operator`; `"ovn"` matches both `charm-ovn-central` and `charm-ovn-chassis`. Unmatched components are skipped with a yellow warning. For matched projects, fetch ALL active bugs with no keyword filter:
- Launchpad: `searchTasks(status=[...], omit_duplicates=True)` — no `search_text`. Capped at 200 bugs per project.
- GitHub: Issues REST API (`GET /repos/{org}/{repo}/issues`), paginated, up to 200 issues.

Results go through BM25 prefilter → LLM rank. If any result is `medium` or `high` confidence, return immediately.

**Phase 2 — broad keyword fallback** (runs if Phase 1 found nothing confident, or `brief.components` is empty): extract plain text from the brief (first sentence of description + first log line), run keyword `search()` across all configured trackers in parallel. BM25 → LLM rank → display.

There is no LLM query generation step. Phase 1 bypasses LP's weak full-text search entirely; Phase 2 uses brief text directly through `_lp_query()`.

### Modules

- **`cli.py`** — Typer app. Subcommands: `search`, `report`, `config check`, `llm-ping`, `version`. `_phase1_fetch()` fans out `fetch_all()` calls in parallel threads, records per-component fetch timings, and prints them after completion. Rich spinner with live status messages shows which step is running.
- **`brief.py`** — `IssueBrief` model and all parsers (file, stdin, interactive). `parse_brief()` splits on `##` headings and fuzzy-maps them to fields.
- **`config.py`** — `load_config()` loads `.env`, parses and validates `sources.yaml` (pydantic models per tracker type), and reads `llm.yaml`. Reads `OPENROUTER_API_KEY` directly from env.
- **`llm.py`** — `LLMClient` wraps the `openai` SDK pointed at OpenRouter. `complete()` retries transient failures up to 3 times with exponential backoff. `complete_json()` validates against a pydantic schema, retrying once with the parse error fed back.
- **`prompts.py`** — loads system prompts from `.opencode/agents/<name>.md` (local override) or `src/bugtriage/agents/<name>.md` (bundled). Strips YAML frontmatter before returning.
- **`prefilter.py`** — BM25 narrows candidates to top 20 against the merged brief text. No model needed.
- **`rank.py`** — sends the full `IssueBrief` + up to 20 candidates to the LLM. Returns up to 5 `RankedCandidate` objects with `reasoning` and `confidence` (low/medium/high). **The model ranks — the human decides. Never declare a definitive match.**
- **`report.py`** — `draft_report(brief, client)` generates a structured title + body. Returns a `missing_info` list of what's absent from the brief.
- **`search/base.py`** — `BugCandidate` frozen dataclass (normalised across trackers) and `Searcher` protocol. `significant_tokens()` strips generic/short tokens; used for component-to-project matching.
- **`search/launchpad.py`** — anonymous `launchpadlib` connection. `fetch_all()` does the no-filter fetch-all; `search()` uses `searchTasks(search_text=...)` for Phase 2. All LP calls serialised with a threading lock (httplib2 is not thread-safe).
- **`search/github.py`** — `httpx` client with optional Bearer auth. `fetch_all()` paginates the Issues API; `search()` uses the GitHub search API.
- **`search/gerrit.py`** — `httpx` against Gerrit REST. Strips the `)]}'\n` anti-XSSI prefix from responses.
- **`search/__init__.py`** — `build_searchers()` instantiates one searcher per enabled tracker.

## Project layout
```
bugtriage/
├── CLAUDE.md, README.md
├── sources.yaml          (gitignored)
├── sources.yaml.example
├── llm.yaml              (safe to commit — no secrets)
├── llm.yaml.example
├── .env                  (gitignored)
├── .env.example
├── pyproject.toml
├── src/bugtriage/
│   ├── __init__.py
│   ├── cli.py
│   ├── config.py
│   ├── brief.py
│   ├── llm.py
│   ├── prompts.py
│   ├── prefilter.py
│   ├── rank.py
│   ├── report.py
│   ├── agents/
│   │   ├── rank.md
│   │   └── report.md
│   └── search/
│       ├── __init__.py
│       ├── base.py
│       ├── github.py
│       ├── launchpad.py
│       └── gerrit.py
└── tests/
    ├── fixtures/
    └── test_*.py
```

## Defaults — don't ask, just pick
- Stdlib vs third-party → stdlib unless awkward
- Sync vs async → sync; use `ThreadPoolExecutor` for parallel HTTP
- Config validation → pydantic models for every YAML structure
- Logging → `logging` module (never `print` in library code); INFO for progress, DEBUG for prompts/responses
- Error handling → bubble up with context; never silently swallow
- Type hints → required, strict
- Naming → snake_case, descriptive
- Tests → pytest, no real network calls, mock at the HTTP boundary
- Output → `rich` tables for human output, plain JSON when `--json` is passed

## Ask me ONLY when
- A decision changes scope (adding/removing a tracker, changing what "done" means)
- You need credentials or API access and cannot proceed even with mocks
- A genuine architectural tradeoff with meaningfully different cost/complexity profiles
- Something in this file contradicts another instruction

**Do NOT ask about**: file names, function names, library choices within the approved set, formatting, test structure, CLI flag names, log levels, error message wording.

## Resumption rules
- On session resume: read `CLAUDE.md` and run `git log --oneline -10` to understand current state.
- `git commit` after each meaningful milestone.
