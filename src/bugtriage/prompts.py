"""Load system prompts from .opencode/agents/ markdown files.

Checks .opencode/agents/<name>.md in the current working directory first,
which lets you edit prompts without reinstalling the package and also lets
opencode use the same files directly. Falls back to the bundled package copy.
"""

from __future__ import annotations

import re
from importlib.resources import files
from pathlib import Path

_FRONTMATTER_RE = re.compile(r"^---\s*\n.*?\n---\s*\n", re.DOTALL)


def load_prompt(name: str) -> str:
    """Return the system prompt body for `name`, stripping YAML frontmatter."""
    override = Path(".opencode") / "agents" / f"{name}.md"
    if override.exists():
        text = override.read_text(encoding="utf-8")
    else:
        text = (files("bugtriage") / "agents" / f"{name}.md").read_text(encoding="utf-8")
    return _FRONTMATTER_RE.sub("", text).strip()
