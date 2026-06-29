"""Phase 0.5 connectivity check for the charmed-openstack tracker scope.

Run with: .venv/bin/python scripts/smoke_test.py

Validates every Launchpad project listed in sources.yaml against the live,
anonymous API and prints a sample bug title for each. Also checks a handful
of opendev Gerrit projects. Anything that 404s or errors is reported so it
can be dropped from sources.yaml before Phase 1 builds the config layer
around it.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import yaml
from launchpadlib.launchpad import Launchpad
from rich.console import Console
from rich.table import Table

REPO_ROOT = Path(__file__).resolve().parent.parent
GERRIT_BASE = "https://review.opendev.org"

console = Console()


def load_sources() -> dict:
    path = REPO_ROOT / "sources.yaml"
    if not path.exists():
        path = REPO_ROOT / "sources.yaml.example"
    return yaml.safe_load(path.read_text())


def check_launchpad_projects(lp: Launchpad, projects: list[str], statuses: list[str]) -> Table:
    table = Table(title="Launchpad", show_lines=False)
    table.add_column("project")
    table.add_column("status")
    table.add_column("sample open bug")

    for name in projects:
        try:
            project = lp.projects[name]
        except KeyError:
            table.add_row(name, "[red]404 not found[/red]", "")
            continue
        try:
            tasks = project.searchTasks(status=statuses, omit_duplicates=True)
            sample = next(iter(tasks[:1]), None)
            title = sample.bug.title if sample else "(no open bugs matched)"
        except Exception as exc:  # noqa: BLE001 - smoke test: report and keep going
            table.add_row(name, "[red]error[/red]", str(exc)[:80])
            continue
        table.add_row(name, "[green]ok[/green]", title[:70])
    return table


def check_gerrit_projects(client: httpx.Client, projects: list[str]) -> Table:
    table = Table(title="opendev Gerrit", show_lines=False)
    table.add_column("project")
    table.add_column("status")
    table.add_column("sample change subject")

    for name in projects:
        resp = client.get("/changes/", params={"q": f"project:{name} status:open", "n": 1})
        if resp.status_code != 200:
            table.add_row(name, f"[red]HTTP {resp.status_code}[/red]", "")
            continue
        body = resp.text.lstrip(")]}'\n")
        changes = json.loads(body)
        subject = changes[0]["subject"] if changes else "(no open changes matched)"
        table.add_row(name, "[green]ok[/green]", subject[:70])
    return table


def main() -> int:
    config = load_sources()
    trackers = {t["name"]: t for t in config["trackers"]}

    lp = Launchpad.login_anonymously("bugtriage-smoke-test", "production", version="devel")

    for tracker_name in ("launchpad-charms", "launchpad-openstack-upstream"):
        tracker = trackers[tracker_name]
        console.print(check_launchpad_projects(
            lp, tracker["scope"]["projects"], tracker["search"]["statuses"]
        ))

    gerrit = trackers["gerrit-opendev"]
    with httpx.Client(base_url=GERRIT_BASE, timeout=30) as client:
        console.print(check_gerrit_projects(client, gerrit["scope"]["projects"]))

    return 0


if __name__ == "__main__":
    sys.exit(main())
