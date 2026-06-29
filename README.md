# bugtriage — Bug Triage Assistant

`bugtriage` searches Launchpad, GitHub, and Gerrit for existing bug reports before you file a new one. Describe your issue in a short markdown brief; the tool searches your configured trackers, ranks candidates using an LLM, and presents the top matches with confidence and reasoning. If nothing matches, it drafts a structured bug report ready to paste.

---

## Configuration

Copy the example files and fill them in:

```bash
cp sources.yaml.example sources.yaml
cp llm.yaml.example llm.yaml
cp .env.example .env
```

**`sources.yaml`** — list the bug tracker URLs you want to search. The hostname determines the tracker type automatically:

```yaml
# Launchpad projects
- https://bugs.launchpad.net/charm-ovn-central
- https://bugs.launchpad.net/watcher

# GitHub repos
- https://github.com/canonical/loki-k8s-operator

# Gerrit
- https://review.opendev.org/openstack/nova
```

**`llm.yaml`** — which OpenRouter model to use:

```yaml
base_url: "https://openrouter.ai/api/v1"
model: "anthropic/claude-3-5-haiku-20241022"
temperature: 0.2
request_timeout_s: 60
```

Pick any model ID from [openrouter.ai/models](https://openrouter.ai/models).

**`.env`** — credentials:

```bash
OPENROUTER_API_KEY=sk-or-xxxxxxxxxxxxxxxxxxxx

# Optional — GitHub PAT (Issues: Read-only). Required for GitHub search.
# GITHUB_TOKEN=ghp_xxxxxxxxxxxxxxxxxxxx
```

---

## Installation

Requires Python 3.11+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone <repo-url> bugtriage && cd bugtriage
uv venv && source .venv/bin/activate
uv pip install -e .
```

Verify setup:

```bash
bugtriage config check   # validates config files
bugtriage llm-ping       # tests the OpenRouter connection
```

---

## Writing an issue brief

Create a markdown file using the template:

```bash
cp ISSUE_BRIEF_TEMPLATE.md my-issue.md
# edit it, then:
bugtriage search --issue my-issue.md
```

**Fields:**

- **`## Description`** — what's happening, in your own words
- **`## Components`** — project or repo names you suspect are involved (most important for search quality)
- **`## Environment`** — Ubuntu/Juju/charm versions, cloud type
- **`## What changed`** — recent upgrades, config changes, scale operations
- **`## Logs`** — paste error output and stack traces verbatim

The `## Components` field drives targeted search. `"ovn"` matches `charm-ovn-central` and `charm-ovn-chassis`; `"loki"` matches `canonical/loki-k8s-operator`. Components that don't match anything in `sources.yaml` are skipped with a warning.

**Example:**

```markdown
## Description
After rotating TLS certificates on ovn-central units, hypervisors can no longer
register their chassis with the OVN southbound database.

## Components
- charm-ovn-central
- charm-ovn-chassis

## Environment
Ubuntu 24.04, Juju 3.4.2, charm-ovn-central 24.09/stable

## What changed
Ran `juju run charm-ovn-central/leader renew-certs` as part of annual certificate rotation.

## Logs
ovsdb_idl|WARN|transaction error: {"details":"RBAC rules for client \"node4.maas\"
  role \"ovn-controller\" prohibit row insertion into table \"Chassis\".",
  "error":"permission error"}
```

**Input modes:**

```bash
bugtriage search --issue ./my-issue.md   # file
cat my-issue.md | bugtriage search       # stdin
bugtriage search                         # interactive prompts
```

---

## Commands

### `bugtriage search`

```
bugtriage search [--issue FILE] [--debug] [--json]
```

Returns a ranked table of up to 5 matching bug reports, each with a confidence level (high/medium/low) and one-sentence reasoning.

- `--debug` — shows per-phase fetch counts
- `--json` — emits results as JSON

### `bugtriage report`

```
bugtriage report [--issue FILE] [--target TRACKER] [--json]
```

Generates a copy-pasteable bug report title and body from the brief. Use when `search` finds no match. Missing information (environment, reproduction steps) is flagged explicitly rather than invented.

### `bugtriage config check`

Validates `sources.yaml`, `llm.yaml`, and `.env`. Run after editing config files.

### `bugtriage llm-ping`

Sends a test prompt to the configured endpoint. Use to confirm your API key and model are working.

---

## How it works

### Phase 1 — Targeted fetch (when `## Components` is set)

For each component, the tool token-matches it against everything in `sources.yaml` and fetches **all active bugs** from the matched projects — no keyword filter. This bypasses Launchpad's weak full-text search, which has index lag, fragile query parsing, and unreliable ranking for technical error strings.

- **Launchpad**: calls `searchTasks` filtered by status only, fetches up to 200 bugs per project
- **GitHub**: paginates the Issues REST API (`GET /repos/{org}/{repo}/issues`), up to 200 issues

All fetched bugs are BM25-scored locally against the full brief, the top 20 go to the LLM for ranking. If any result comes back medium or high confidence, the search stops there.

### Phase 2 — Keyword fallback

Runs if Phase 1 finds nothing confident, or if `## Components` is empty. Extracts a short search string from the brief (first sentence of description + first log line) and queries all configured trackers in parallel using their native search APIs.

### BM25 + LLM ranking

BM25 narrows the candidate pool from up to 200 bugs to 20 in milliseconds with no model call. The LLM then reads the full brief against those 20 candidates and returns up to 5 ranked results with one-sentence reasoning and a confidence level. The LLM ranks — the human decides.

---

## Troubleshooting

**`401 Unauthorized` from `llm-ping`** — check `OPENROUTER_API_KEY` in `.env`.

**`LP project not found`** — the slug in `## Components` is wrong. Verify at `https://bugs.launchpad.net/<slug>`.

**GitHub search returns HTTP 422** — the Phase 2 query is too long. Add the repo to `## Components` so Phase 1's Issues API handles it instead.

**No candidates found** — run `--debug` to see per-phase fetch counts. If Phase 1 fetches 0 bugs, the project name doesn't match `sources.yaml`.

**Tests and linting:**

```bash
uv run pytest tests/ -x -q
uv run ruff check --fix src/ tests/
```
