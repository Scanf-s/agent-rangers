# Agent Rangers instructions

This repository holds the `agent-team` skill, its role rules, and the Antigravity plugin that installs the shared rules.

## Conventions

- Write Python for Python 3.9 or later, with the standard library only. Use `from __future__ import annotations` for modern type hints.
- Keep model IDs and quota limits in `skills/agent-team/scripts/team.py` only. When they change, update the role table in `README.md`. A test checks that the README lists every model.
- Keep `agy-plugin/rules/AGENTS.md` as a link to `skills/agent-team/roles/common.md`, so that both use one text.
- Write the role files and the skill in plain English. Do not use em dashes or middle dots outside code. A test checks this.
- This is a personal repository. Do not write company names, customers, internal hosts, internal repositories, or colleagues' names in any file.

## Verify

```sh
python3 -m unittest discover -s tests
python3 install.py --dry-run
agy plugin validate agy-plugin --strict
```
