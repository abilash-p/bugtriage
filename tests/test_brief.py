"""Tests for bugtriage.brief."""

from __future__ import annotations

from pathlib import Path

from bugtriage.brief import IssueBrief, parse_brief, parse_brief_file

FIXTURES = Path(__file__).parent / "fixtures"


def test_parse_brief_file_full() -> None:
    brief = parse_brief_file(FIXTURES / "sample_brief.md")

    assert brief.description is not None
    assert "PortBindingFailed" in brief.description
    assert "nova-compute" in brief.components
    assert "charm-ovn-central" in brief.components
    assert brief.logs is not None
    assert "PortBindingFailed" in brief.logs
    assert "ovsdb_idl" in brief.logs
    assert not brief.is_empty()


def test_parse_brief_components_bullet_list() -> None:
    text = """\
## Description
Disk fills up every few hours on the ceph-osd unit.

## Components
- charm-ceph-osd
- ceph
"""
    brief = parse_brief(text)

    assert brief.description is not None
    assert "Disk fills up" in brief.description
    assert brief.components == ["charm-ceph-osd", "ceph"]
    assert brief.logs is None
    assert not brief.is_empty()


def test_parse_brief_components_comma_separated() -> None:
    text = """\
## Description
Something broke.

## Components
charm-watcher, watcher, mysql
"""
    brief = parse_brief(text)

    assert brief.components == ["charm-watcher", "watcher", "mysql"]


def test_parse_brief_backward_compat_symptoms_and_projects() -> None:
    text = """\
## Symptoms
Old-style brief with symptoms heading.

## Projects
charm-nova-compute, nova
"""
    brief = parse_brief(text)

    assert brief.description is not None
    assert "Old-style" in brief.description
    assert "charm-nova-compute" in brief.components
    assert "nova" in brief.components


def test_parse_brief_backward_compat_components_heading() -> None:
    text = """\
## Description
Something broke.

## Components touched
charm-nova-compute, nova
"""
    brief = parse_brief(text)

    assert "charm-nova-compute" in brief.components
    assert "nova" in brief.components


def test_parse_brief_logs_merged_from_subsections() -> None:
    text = """\
## Description
Something failed.

## Logs and signals

### Application logs
```
sqlalchemy.exc.TimeoutError: QueuePool limit reached
```

### journalctl / syslog
```
ovn-controller: connection dropped
```
"""
    brief = parse_brief(text)

    assert brief.logs is not None
    assert "QueuePool" in brief.logs
    assert "connection dropped" in brief.logs


def test_parse_brief_tolerant_of_placeholder_sections() -> None:
    text = """\
## Description
Something is broken.

## Components
<Best guess at which subsystems are involved.>
"""
    brief = parse_brief(text)

    assert brief.description is not None
    assert brief.components == []
    assert not brief.is_empty()


def test_parse_brief_empty_text_is_empty() -> None:
    brief = parse_brief("")

    assert brief == IssueBrief()
    assert brief.is_empty()


def test_to_text_includes_filled_sections_only() -> None:
    brief = IssueBrief(description="Things are broken.", components=["nova"])

    text = brief.to_text()

    assert "Description:" in text
    assert "Things are broken." in text
    assert "Components:" in text
    assert "nova" in text
    assert "Logs:" not in text


def test_parse_brief_environment_and_what_changed() -> None:
    text = """\
## Description
Something broke after upgrade.

## Environment
Ubuntu 24.04, Juju 3.4, charm-watcher 24.10/stable, MAAS 3.5

## What changed
Upgraded charm-watcher from 24.03/stable to 24.10/stable yesterday morning.
"""
    brief = parse_brief(text)

    assert brief.environment is not None
    assert "Ubuntu 24.04" in brief.environment
    assert brief.what_changed is not None
    assert "charm-watcher" in brief.what_changed


def test_to_text_includes_environment_and_what_changed() -> None:
    brief = IssueBrief(
        description="Things are broken.",
        environment="Ubuntu 24.04, Juju 3.4",
        what_changed="Upgraded charm-watcher",
    )

    text = brief.to_text()

    assert "Environment:" in text
    assert "Ubuntu 24.04" in text
    assert "What changed:" in text
    assert "charm-watcher" in text
