"""IssueBrief model and parsers for file / stdin / interactive input."""

from __future__ import annotations

import re
import sys
from pathlib import Path

from pydantic import BaseModel, Field
from rich.console import Console

_H2_RE = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)
_H3_RE = re.compile(r"^###\s+(.+?)\s*$", re.MULTILINE)
_PLACEHOLDER_RE = re.compile(r"^<.*>$", re.DOTALL)
_FENCE_RE = re.compile(r"^```[^\n]*\n(.*?)\n?```$", re.DOTALL)

# Heading keyword → field name. First match wins.
_FIELD_MATCHERS: list[tuple[str, str]] = [
    ("description", "description"),
    ("symptom", "description"),
    ("component", "components"),
    ("project", "components"),
    ("environment", "environment"),
    ("env", "environment"),
    ("what changed", "what_changed"),
    ("changed", "what_changed"),
    ("log", "logs"),
]


class IssueBrief(BaseModel):
    description: str | None = None
    components: list[str] = Field(default_factory=list)
    environment: str | None = None
    what_changed: str | None = None
    logs: str | None = None

    def to_text(self) -> str:
        parts: list[str] = []
        if self.description:
            parts.append(f"Description:\n{self.description}")
        if self.components:
            parts.append("Components:\n" + "\n".join(f"- {p}" for p in self.components))
        if self.environment:
            parts.append(f"Environment:\n{self.environment}")
        if self.what_changed:
            parts.append(f"What changed:\n{self.what_changed}")
        if self.logs:
            parts.append(f"Logs:\n{self.logs}")
        return "\n\n".join(parts)

    def is_empty(self) -> bool:
        return not self.to_text().strip()


def _split_sections(text: str, heading_re: re.Pattern[str]) -> dict[str, str]:
    matches = list(heading_re.finditer(text))
    sections: dict[str, str] = {}
    for i, m in enumerate(matches):
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(text)
        sections[m.group(1).strip()] = text[start:end].strip()
    return sections


def _clean_body(body: str) -> str | None:
    body = body.strip()
    if not body or _PLACEHOLDER_RE.match(body):
        return None
    return body


def _match_field(heading: str) -> str | None:
    lowered = heading.lower()
    for needle, field in _FIELD_MATCHERS:
        if needle in lowered:
            return field
    return None


def _strip_code_fence(text: str) -> str:
    m = _FENCE_RE.match(text.strip())
    return m.group(1) if m else text


def _parse_components(body: str) -> list[str]:
    """Parse a bullet list or comma-separated line into a list of component names."""
    components: list[str] = []
    for line in body.splitlines():
        line = line.strip().lstrip("-").strip()
        for p in line.split(","):
            p = p.strip()
            if p and not _PLACEHOLDER_RE.match(p):
                components.append(p)
    return components


def _parse_logs_section(body: str) -> str | None:
    """Merge all log sub-sections into a single flat string."""
    sub = _split_sections(body, _H3_RE)
    if sub:
        parts = []
        for sub_body in sub.values():
            cleaned = _clean_body(_strip_code_fence(sub_body))
            if cleaned:
                parts.append(cleaned)
        text = "\n\n".join(parts)
    else:
        text = _strip_code_fence(body)
    return _clean_body(text)


def parse_brief(text: str) -> IssueBrief:
    fields: dict[str, str | list[str]] = {}
    for heading, body in _split_sections(text, _H2_RE).items():
        field = _match_field(heading)
        if field is None:
            continue
        if field == "components":
            components = _parse_components(body)
            if components:
                fields["components"] = components
        elif field == "logs":
            logs = _parse_logs_section(body)
            if logs:
                fields["logs"] = logs
        else:
            cleaned = _clean_body(body)
            if cleaned:
                fields[field] = cleaned
    return IssueBrief(**fields)


def parse_brief_file(path: Path) -> IssueBrief:
    return parse_brief(path.read_text())


def parse_brief_stdin() -> IssueBrief:
    return parse_brief(sys.stdin.read())


def _prompt_multiline(console: Console, label: str) -> str | None:
    console.print(f"\n[bold]{label}[/bold] [dim](end with a line containing just '.')[/dim]")
    lines: list[str] = []
    while True:
        try:
            line = input("> ")
        except EOFError:
            break
        if line.strip() == ".":
            break
        lines.append(line)
    text = "\n".join(lines).strip()
    return text or None


def parse_brief_interactive(console: Console) -> IssueBrief:
    console.print(
        "[bold]Issue brief[/bold] — every section is optional, press Enter to skip.\n"
        "Multi-line answers end with a line containing just '.'"
    )
    fields: dict[str, str | list[str]] = {}

    desc = _prompt_multiline(console, "Description (what's happening)")
    if desc:
        fields["description"] = desc

    components_raw = _prompt_multiline(
        console,
        "Components (LP project slugs or GitHub org/repo paths, comma-separated or one per line)",
    )
    if components_raw:
        components = _parse_components(components_raw)
        if components:
            fields["components"] = components

    env = _prompt_multiline(console, "Environment (Ubuntu/Juju/charm versions, cloud type)")
    if env:
        fields["environment"] = env

    changed = _prompt_multiline(
        console, "What changed (recent upgrades, config changes, scale ops)"
    )
    if changed:
        fields["what_changed"] = changed

    logs = _prompt_multiline(console, "Logs (paste error output, stack traces, etc.)")
    if logs:
        fields["logs"] = logs

    return IssueBrief(**fields)


def load_brief(issue: Path | None, console: Console) -> IssueBrief:
    if issue is not None:
        return parse_brief_file(issue)
    if not sys.stdin.isatty():
        return parse_brief_stdin()
    return parse_brief_interactive(console)
