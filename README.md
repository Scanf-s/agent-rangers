# Agent Rangers

![Agent Rangers workflow diagram showing the 5 steps from Orchestrate through Plan Review, Implement with Claude fallback, Code Review with up to 2 fix rounds, and Edit and Verify](assets/agent-rangers-banner.jpg)

An agent team for one developer on personal plans. You choose the main session that orchestrates (recommended: Claude `claude-opus-5-6` with `xhigh` effort or Antigravity `gemini-4-neon-xhigh`). It plans the work and starts workers through [Orca](https://orca.dev). Codex reviews the plan and the code, Antigravity Gemini implements by task difficulty (with Claude kept as fallback candidates), and Antigravity edits comments and documents. Every worker receives written rules for its role, so you do not need to repeat your preferences.

## Roles

| Role | Rule file | Agent and model |
|---|---|---|
| Orchestrator | [`SKILL.md`](skills/agent-team/SKILL.md) | Chosen by you (recommended: Claude `claude-opus-5-6` at `xhigh` effort, or Antigravity `gemini-4-neon-xhigh`) |
| Plan reviewer | [`reviewer.md`](skills/agent-team/roles/reviewer.md) | Codex `gpt-6.3-astra` (high), or `gpt-6.2-sol` (high) when Codex quota is low |
| Implementer (`implement`) | [`implementer.md`](skills/agent-team/roles/implementer.md) | Antigravity `gemini-helium-high`, then Antigravity `claude-sonnet-5-5-high`, then Claude `claude-sonnet-5-5` (high), then Antigravity `gemini-helium-high` up to 90% |
| Hard implementer (`implement-hard`) | [`implementer.md`](skills/agent-team/roles/implementer.md) | Antigravity `gemini-4-neon-high`, then Claude `claude-opus-5-6` (high), then Antigravity `gemini-4-neon-high` up to 90% |
| Code reviewer | [`reviewer.md`](skills/agent-team/roles/reviewer.md) | Codex `gpt-6.2-sol` (high) |
| Editor | [`editor.md`](skills/agent-team/roles/editor.md) | Antigravity `gemini-4-neon-medium`, or `gemini-4-carbon-medium` when Gemini quota is low |

Every worker also receives [`common.md`](skills/agent-team/roles/common.md): language, comments, evidence, safety, Git, and scope rules.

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

In any AI agent that has the `agent-team` skill installed, type `/agent-team` and describe the task, or ask to run a task with the team.

## Quota

Personal plans have 5-hour and weekly limits. `scripts/team.py init` runs once at the start of a run, `scripts/team.py start` runs before each worker, and `scripts/team.py models` shows the table without changing anything. Each command reads the current usage from `orca account list --json` and `agy usage --json` and applies these rules:

- At 70% weekly usage, a role moves to its next choice. `implement` tries Antigravity's separate Claude pool and then Claude Code, `implement-hard` tries Claude Code, and both continue on Gemini up to 90% when Claude is unavailable or exhausted.
- At 90% usage in either window, a pool is not used. If a role has no usable choice, the orchestrator stops and asks you.
- If the usage of a pool cannot be read, or a value is not a valid number, the script skips that pool and uses a later candidate with known usage. The role shows `ASK USER` only when it has no such candidate, and then the orchestrator asks you. A known value at or above its limit still blocks the pool, even when the other window is unknown. If you allow unknown usage, the orchestrator adds `--allow-unknown`, and the script chooses the first candidate with unknown usage when no known candidate fits.

The orchestrator is the main session that you choose (recommended: Claude `claude-opus-5-6` at `xhigh` effort, or Antigravity `gemini-4-neon-xhigh`), so it uses the pool that matches its model. The `orchestrate` row of `models` checks the `agy-gemini` pool for a `gemini-` session model, or the `claude` pool for a `claude-` session model (or when `--session-model` is omitted), each with the 90% limit. When the session is a Fable model (an ID that starts with `claude-fable-`), it also checks the separate Fable weekly window. If the row says `ASK USER`, the run stops until you decide. When the Claude account has extra usage turned on, the notes say that work past the limit is billed.

```sh
python3 -I skills/agent-team/scripts/team.py models --session-model <your full model ID>
```

`--session-model` takes a full Claude or Gemini model ID, such as `claude-opus-5-6` or `gemini-4-neon-xhigh`. A short alias is refused.

You can choose the model for one worker. Tell the orchestrator the agent and the model, and it passes `--agent` and `--model` to `start`. You can also name an effort, and the orchestrator passes `--effort`, except for Antigravity, whose model ID carries the level. The model's pool must still be below 90% in both windows (and the Fable weekly window for `claude-fable-` models on Claude). The choice applies to that worker only.

## Check the setup

If something is unclear, run `check`. It prints one line per check, `ok` or `FAIL` with the reason, and it exits with 0 only when every check passes. It checks that the Orca, `agy`, `claude`, and `codex` commands are on `PATH`, that each of the four usage pools can be read, and that the four role files exist. It does not test whether a model ID is still valid.

```sh
python3 -I skills/agent-team/scripts/team.py check
```

## Workflow

1. The orchestrator writes a plan, and a reviewer checks it.
2. If the plan has a design choice or an open question, the orchestrator asks you. Otherwise it continues.
3. The implementer writes the code, adds tests, and commits locally. Use `implement` for routine features and fixes, and `implement-hard` for complex changes.
4. A reviewer checks the commits. The orchestrator checks each finding in the code and sends the accepted ones back to the implementer.
5. The editor edits the changed comments and documents.
6. The orchestrator runs the final checks and reports. Nothing is pushed unless you ask.

The fix step runs at most two rounds. If the review of the second round still has an accepted finding of high or medium severity, the orchestrator asks you.

Small tasks skip the team: the main session does them directly.

## Records

Each run has a directory under `<git-common-dir>/agent-team/` with `state.json`, the plan, the decisions, and the task files. Git ignores it. When a worker finishes, `scripts/team.py finish` appends one line to `~/.local/state/agent-rangers/runs.jsonl`. The final check deletes the run directory, and the records file stays.

A line holds labels and numbers only: the run ID, the worker number, the role, the fix round, the agent, the model, the effort, the pool and its plan name, the model source (`table` for the role table, `user` for your choice), the session model, the start and end times (UTC), the outcome (`done`, `quota`, `failed`, `cancelled`, or `abandoned`), the finding counts, and the usage of every pool before and after the worker. It holds no path and no task text.

The usage difference between `before` and `after` is only approximate:

- The orchestrator's pool (`agy-gemini` for a `gemini-` session model, or `claude` for a `claude-` session model) is shared with the orchestrator, so the difference in that pool includes the orchestrator's own use.
- Orca reports whole percent values.
- A window can reset while a worker runs.
- A difference in a shared pool cannot be added up as the use of one worker.

## When a worker stops

If a worker stops without a report, for example because of a quota limit, the orchestrator reads its last output and starts no replacement while the old worker can still run. It records the stop.

For a worker that changes files (an implementer or an editor), the orchestrator then uses `git stash` to save every uncommitted change that you did not approve, and never deletes it. It runs the plan's checks on `HEAD`, and it starts a new worker with a task file that lists the finished commits and the remaining items. For a reviewer, the orchestrator starts a new reviewer with the same task. If the script selects the same agent and model that just stopped, the orchestrator asks you first.

In a new session, `/agent-team` finds an unfinished run and asks you whether to continue it or to end it. Before it acts, it compares each unfinished worker with Orca, because a worker may have reported or may still run.

## Test

```sh
python3 -m unittest discover -s tests
```
