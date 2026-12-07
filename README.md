# Agent Rangers

An agent team for one developer on personal plans. The main Claude Code session plans the work and starts workers through [Orca](https://orca.dev). Codex reviews the plan and the code, Claude Sonnet implements, and Antigravity edits comments and documents. Every worker receives written rules for its role, so you do not need to repeat your preferences.

## Roles

| Role | Rule file | Agent and model |
|---|---|---|
| Orchestrator | [`SKILL.md`](skills/agent-team/SKILL.md) | The main Claude Code session |
| Plan reviewer | [`reviewer.md`](skills/agent-team/roles/reviewer.md) | Codex `gpt-6.2-astra` (high), or `gpt-6.2-sol` (high) when Codex quota is low |
| Implementer | [`implementer.md`](skills/agent-team/roles/implementer.md) | Claude `claude-sonnet-5-5` (high), or Antigravity `claude-sonnet-5-5-high` when Claude quota is low |
| Code reviewer | [`reviewer.md`](skills/agent-team/roles/reviewer.md) | Codex `gpt-6.2-sol` (high) |
| Editor | [`editor.md`](skills/agent-team/roles/editor.md) | Antigravity `gemini-4-neon-medium`, or `gemini-4-carbon-medium` when Gemini quota is low |

Every worker also receives [`common.md`](skills/agent-team/roles/common.md): language, comments, evidence, safety, Git, and scope rules.

## Quota

Personal plans have 5-hour and weekly limits. Before each worker starts, `scripts/team.py models` reads the current usage from `orca account list --json` and `agy usage --json`, and it picks the model for each role:

- At 70% weekly usage, a role moves to its cheaper choice. The implementer moves to Antigravity's separate Claude quota, so that the Claude quota stays available for the orchestrator.
- At 90% usage in either window, a pool is not used. If a role has no usable choice, the orchestrator stops and asks you.
- If usage cannot be read, the script uses the first choice and says so.

```sh
python3 -I skills/agent-team/scripts/team.py models
```

## Workflow

1. The orchestrator writes a plan, and a reviewer checks it.
2. If the plan has a design choice or an open question, the orchestrator asks you. Otherwise it continues.
3. The implementer writes the code, adds tests, and commits locally.
4. A reviewer checks the commits. The orchestrator checks each finding in the code and sends the accepted ones back to the implementer.
5. The editor edits the changed comments and documents.
6. The orchestrator runs the final checks and reports. Nothing is pushed unless you ask.

Small tasks skip the team: the main session does them directly.

## Install

Requirements: Python 3.9 or later, Orca, Claude Code, the Codex CLI, and the Antigravity CLI (`agy`), each signed in.

```sh
python3 install.py --dry-run
python3 install.py
```

The installer creates two links:

- `~/.claude/skills/agent-team` points to `skills/agent-team`, so Claude Code loads the skill.
- `~/.gemini/config/plugins/agent-rangers` points to `agy-plugin`, so Antigravity loads `common.md` in every project, also outside a team run.

It moves an existing entry at either path to `~/.local/state/agent-rangers/backups/`. Claude Code and Codex already load the same language and comment rules from `~/.claude/CLAUDE.md` and `~/.codex/AGENTS.md`, so the installer does not change those files.

To remove the links, run `python3 install.py --uninstall`.

## Use

In Claude Code, type `/agent-team` and describe the task, or ask to run a task with the team.

## Test

```sh
python3 -m unittest discover -s tests
```
