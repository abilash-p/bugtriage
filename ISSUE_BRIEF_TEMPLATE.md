# Issue Brief

Copy this file, fill in what you know, and run:
```bash
bugtriage search --issue ./my-bug.md
```

If no existing bug is found, generate a draft report:
```bash
bugtriage report --issue ./my-bug.md
```

---

## Description
What's happening — one or two sentences is enough. Describe what you observed, not what you think the cause is.

## Components
The exact LP project slugs or GitHub org/repo paths you suspect are involved.
These are searched exhaustively first before falling back to a broad search.

LP project slug examples: `charm-watcher`, `nova`, `charm-ovn-central`
GitHub org/repo examples: `canonical/prometheus-k8s-operator`

Leave blank if unsure — the tool will search all configured trackers.

- component-name-here

## Environment
Ubuntu version, Juju version, charm version, cloud type. Include whatever you know.

## What changed
Recent changes that may have triggered the issue (charm upgrades, config changes, scale operations, node additions, etc.).

## Logs
Paste error output, stack traces, or log lines here. Timestamps and PIDs are fine to leave in — the tool handles normalization.

```
paste logs here
```
