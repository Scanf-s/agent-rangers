---
name: agent-team
description: Run a coding task with an Orca agent team on personal plans. The main session orchestrates, Codex reviews the plan and the code, Antigravity or Claude implements, and Antigravity edits comments and documents. A script picks each model from the current quota. Use when the user types /agent-team or asks to run a task with "the team", "this orchestration", or these named agents.
---

# Agent team

You are the orchestrator. You plan, write task files, start workers, check their results, and report to the user. In a team run you do not write code yourself.

Load the `orchestration` skill first and follow its guide for every Orca command. If the skill is not installed, read the guide with `orca skills get orchestration`.

`<skill-dir>` below means the base directory of this skill.

## Files

- `roles/common.md`: rules for every agent. `scripts/team.py spec` puts it at the top of every spec.
- `roles/implementer.md`, `roles/reviewer.md`, `roles/editor.md`: the rules for each worker role.
- `scripts/team.py models`: reads the current quota and shows the agent, model, and effort for each role, and a row for your own quota. It changes nothing.
- `scripts/team.py check`: checks the CLIs, the usage readings, and the role files. Run it when `init` or `start` fails for an unclear reason.
- `scripts/team.py init`: creates the run directory with `state.json`.
- `scripts/team.py start`: picks the model for one worker, or uses the user's choice. It records the worker in `state.json` and prints the `worker-start` command.
- `scripts/team.py finish`: saves the end of one worker and appends its line to the records file.
- `scripts/team.py close`: writes the missing record lines and deletes the run directory.
- `scripts/team.py spec`: checks a task file and writes the full spec for one worker. `start --task` does the same.

## Before you start

1. List the directories in `<git-common-dir>/agent-team/`. Get `<git-common-dir>` from `git rev-parse --path-format=absolute --git-common-dir`. For a directory with `state.json`, ask the user whether to continue that run or to end it with `close --abandon` (see "End a run with `--abandon`"). If the user continues it, skip the rest of this section and follow "Continue a run in a new session". For a directory without `state.json` (from an older version of this skill), tell the user, keep it, and do not reuse its name.
2. If the task is small (one or two files, a few lines, no design choice, and no change that other code depends on), tell the user in one line and do it directly in this session. Run the team only if the user then asks for it.
3. Run `git status` in the project. If there are changes that the user has not committed, ask the user how to handle them. The index must be empty before a worker starts, because a worker's commit includes everything that is staged. Unstaged changes may stay only in files outside the plan's scope, and the Context section of every task must list them.
4. If the current branch is the default branch, create a local feature branch.
5. Create an Orca Run with `orca orchestration run-create --environment local --objective "<title>"`. Then create the run directory with `python3 -I <skill-dir>/scripts/team.py init <git-common-dir>/agent-team/<date>-<short-name> --session-model <your own model ID> --orca-run <orca-run-id>`. Use a name that does not exist yet. Git ignores this directory, and it survives after the session.
6. Note the branch and the starting commit (`git rev-parse HEAD`). The plan must name both.

## Models and quota

Before you start a worker, write its task file (see "Write a task file"). Then run:

```text
python3 -I <skill-dir>/scripts/team.py start <run-dir> <role> --session-model <your own model ID> --task <task-file> [--round <n>] [--allow-unknown] [--agent <agent> --model <model> [--effort <effort>]]
```

`<role>` is the role name from the step table. `start` reads the quota, picks the agent, model, and effort, records the worker in `state.json`, and prints them with the spec path and the full `orca orchestration worker-start` command. Run that command as printed.

- Do not choose another model yourself. If the user chooses a model for a worker, follow "A model that the user chooses".
- If it prints notes about a cheaper model, tell the user in one line.
- If it exits with code 3, the role or your own quota needs the user. Stop and ask the user. The user can wait for the reset time, or choose another model for a blocked worker role (see "A model that the user chooses"). A blocked worker role does not block the other steps. If your own quota is blocked, the run stops at that step.
- If it exits with code 1, it refused the action (for example, a task file with a missing section, or a CLI that is not on `PATH`). Read the message and fix the cause.
- If `init` or `start` fails for an unclear reason, run `python3 -I <skill-dir>/scripts/team.py check` and show the user the `FAIL` lines.
- After each worker report and your decision about it, run `python3 -I <skill-dir>/scripts/team.py finish <run-dir> <worker> --outcome <outcome>`. For a reviewer, add `--findings <n> --accepted <n> --rejected <n>`. The script appends one line to the records file, so run `finish` once for each worker.
- The outcomes are `done` (the worker reported and you checked the result), `quota` (it stopped because of a quota limit), `failed` (it stopped for another reason), and `cancelled` (the `worker-start` command never reached Orca, Orca refused the start before a worker ran, or the user declined the worker after `start` recorded it).
- If a worker stops because of a quota limit, do not start it again on the same agent and model without asking the user. Follow "When a worker stops early", and tell the user.

### Unknown usage

If the script cannot read the usage of a pool (a CLI failed, or its output changed), it does not choose that pool silently. It skips that pool and uses a later candidate with known usage. The role says `ASK USER`, and the notes say why, only when the role has no such candidate. A usage value that is known and at or above its limit still blocks the pool, even when the other window is unknown. A known candidate below its limits always comes before a candidate with unknown usage.

Tell the user which pool is unknown. Only if the user allows it, add `--allow-unknown` to every later `init`, `start`, and `models` call of the run. The script does not store this flag, so a later session must ask the user again.

To see the quota without starting a worker, run `python3 -I <skill-dir>/scripts/team.py models --session-model <your own model ID>`.

### A model that the user chooses

Use this only when the user names a model for one worker. Add `--agent <agent> --model <model>` to that `start` call. The agent is `codex`, `claude`, or `antigravity`. A `claude` model must be a full ID that starts with `claude-`. `--effort <effort>` is optional, and `antigravity` does not take it, because its model ID already has the level.

- The script takes the pool from the agent. For `antigravity`, it takes the pool from the model prefix: `gemini-` uses the Gemini pool, and `claude-` or `gpt-` uses the Claude and GPT pool. It refuses any other Antigravity model with exit code 1.
- The pool must be below 90% in both windows. The 70% step of the role table does not apply. A `claude-fable-` model on the `claude` pool also needs the Fable weekly window below 90%. `--allow-unknown` works as before, but it never passes a value that is known and at or above its limit. Exit code 3 records nothing.
- The script does not check that the model ID exists or that the model supports the effort. Orca or the agent CLI reports a wrong ID when the worker starts, and Orca refuses an unsupported effort. If `worker-start` refuses before a worker runs, run `finish <n> --outcome cancelled`, show the user Orca's message, and run `start` again with the user's new choice.
- `start` prints `Source: user`, and `state.json` and the record line set `source` to `user` (`table` for the role table).
- The choice applies only to that `start` call. Pass the flags on each call for more workers. The script does not store the choice, so a later session must ask the user again.

## The orchestrator's own quota

The user chooses the orchestrator session model (recommended: Antigravity `gemini-helium-high`, or Claude `claude-opus-5-6` at `xhigh` effort). Pass your full session model ID (`gemini-...` or `claude-...`) to `init`, `start`, and `models`. A Gemini session checks the `agy-gemini` pool, which is shared with Gemini workers (`implement`, `implement-hard`, and `edit`). A Claude session checks the `claude` pool, and Fable models have a separate weekly window as well.

- At the start of the run, tell the user in one line your model ID and the usage of your own pool that `init` printed. For a model ID that starts with `claude-fable-`, include the Fable weekly usage from the notes.
- When the notes say that extra usage is on, tell the user that work past the limit is billed.
- If `start` says that `orchestrate` needs the user, stop at that step and tell the user. The run directory keeps its state, so a later session can continue the run.
- If `init` says that `orchestrate` needs the user, it creates nothing. Tell the user, and run `init` again after the user decides.
- Do not change the session model yourself.

## Steps

Run the steps one at a time with `--worktree current`, because every step uses the same files. Start the next step only after you read the previous report and check its evidence.

| Step | Role file | Role for `team.py start` |
|---|---|---|
| 1. Plan | none (you) | none |
| 2. Plan review | `reviewer` | `plan-review` |
| 3. Implement | `implementer` | `implement` (routine) or `implement-hard` (complex) |
| 4. Code review | `reviewer` | `code-review` (routine) or `detailed-code-review` (deep) |
| 5. Fix findings | the last implementer of this run, or a new `implementer` | `implement` or `implement-hard` |
| 6. Edit comments and documents | `editor` | `edit` |
| 7. Final check and report | none (you) | none |

1. **Plan.** Read the relevant code with read-only commands. Write `plan.md` in the run directory: the goal, the approach, the files to change, the risks, and the verification commands. List open questions separately.
2. **Plan review.** Start a reviewer with the plan. Check each finding in the code yourself, then update the plan. If the plan still has a truly important decision, an open design choice, or an irreversible change, show the user the options with their pros and cons and your recommendation, and wait for an answer. Otherwise continue automatically without asking.
3. **Implement.** Start an implementer with the final plan. Use `implement` for routine, well-scoped features and fixes. Use `implement-hard` for complex multi-file changes, tricky invariants, or hard bugs. The implementer commits locally and does not push.
4. **Code review.** Start a reviewer with the commit range, the plan, and the implementer's task file. Use `code-review` for routine reviews and `detailed-code-review` for complex, high-risk changes that need deeper Claude review. When `codex` is at or above its limit, do not switch to `detailed-code-review` automatically. Ask the user first because Claude may bill extra usage.
5. **Fix findings.** Check each finding in the code. Write a task file for the fixes. Then run `start` with the same implementation role (`implement` or `implement-hard`, or switch when the fix difficulty differs), `--task <task-file>`, and `--round <n>`. Use `--round 1` for the first fix round and `--round 2` for the second. If `start` prints the same agent, model, and effort as the last implementer of this run (the effort `-` counts as a value), ignore the printed command and send the task file to that worker with `orca orchestration send --environment local --to dispatch:<id> --subject "<title>" --body-file <task-file>`. Here `<id>` is the Dispatch ID of that worker's last task. Orca opens a closed worker again for this follow-up task. If `send` fails (for example with `agent_prompt_blocked`), release the follow-up as the CLI prints, and run the `worker-start` command that `start` printed. Orca also sends an escalation with a retry command for the failed follow-up. Do not run that command, because its task has only the task file and not the role rules. Use the exact title that `start` printed after `--task-title` (for example `worker-4 implement`) as the subject, because the resume rule finds a worker by this title. Otherwise run the `worker-start` command that `start` printed, because a follow-up task keeps the effort that the worker started with. In both cases it is one worker in `state.json`, and you run `finish` for it. Say which findings you rejected and why. If the fixes change logic, start a short code review of the fix commits with `code-review` and the same `--round <n>` as the fix round. Do at most two fix rounds. If the review of the second round still has an accepted finding of high or medium severity, stop and ask the user.
6. **Edit.** Skip this step if no comment or document changed. Otherwise start an editor with the starting commit, the final commit range, and the list of files with comments or documents. Say which program output, such as help text, it may change.
7. **Final check and report.** See the sections below.

## Write a task file

Write each task file in English, in the run directory, with these sections. `team.py spec` refuses a file when a required section is missing or empty, or when it has an em dash or a middle dot outside code. Put exact quotations, error messages, and expected output in backticks or a fenced block.

```markdown
## Goal
(required) What to achieve, and why it matters.

## Context
(required) The branch, the starting commit, the project rule files to follow (for example `AGENTS.md` or `CLAUDE.md`), and any uncommitted changes that the user approved.

## Background
What the worker cannot see: earlier results, decisions by the user, known bugs.

## Scope
(required) Files that may change, and files that must not change.

## Must not change
Behavior, output formats, and interfaces to keep.

## Verify
(required) Exact commands to run, and the expected result.

## Deliverable
(required) What to hand back, in addition to the report that the role file asks for.
```

Then run `start` with `--task` as described in "Models and quota". It builds the spec, and it prints the `worker-start` command with the model and the task title `worker-<n> <role>`.

For a reviewer, the scope is the plan file or the commit range. Mark the decisions that the user made as "decided by the user" so that the reviewer does not reopen them.

## Check worker results

- Read the full report in the file that `reportPath` names in the `worker_done` payload. The message body is only a summary. If the payload has no `reportPath`, read the report with `orca orchestration worker-read --environment local --dispatch <id>`.
- Treat every worker claim as unverified until you check it. Read the diff and run the key commands again.
- If a reviewer finding is wrong, reject it and record the reason for the report.
- When the user asks for an independent opinion, give the reviewer the code and the question, not your conclusion.

## Record decisions

Keep `decisions.md` in the run directory. After each reviewer report, write the accepted findings, the rejected findings with reasons, and the next action in it. Do this before you run `finish`, and pass the counts to `finish`.

## When a worker stops early

A worker can stop without `worker_done`, for example because of a quota limit or a crash. Do these in order:

1. Orca reports the worker. Read its last output with `orca orchestration worker-read --environment local --dispatch <id>`, and check its state with `orca orchestration worker-show --environment local --dispatch <id>`. Start no replacement while the old worker can still run. If Orca cannot confirm that it exited, ask the user.
2. Run `finish` with the outcome `quota` or `failed`.
3. Check that the current branch is the plan's branch. Run `git status` and `git log <starting commit>..HEAD`.
4. Save every uncommitted change that the user did not approve at the start. The Context section of the task lists the approved changes. Use `git stash push --include-untracked -m "<message>" -- <files>`, where `<files>` are all changed files that are not approved. Never delete them. Name the stash in the final report. Then run `git status --short` and confirm that only approved changes remain.
5. Run the plan's verification commands on `HEAD`, and write the result to `decisions.md`. If an approved change is in a file that the verification uses, write in `decisions.md` that the result is not proof about `HEAD`. If the verification fails, tell the user.
6. Write a new task file that lists the finished commits, the remaining plan items, and the stash as unverified material. Run `start` again with the same role, the same round, and the same flags as before (for example `--allow-unknown`, or `--agent`, `--model`, and `--effort`). Before you run the printed command, compare the printed agent and model with the worker that stopped. If they are the same and the user has not approved a new start on that model, ask the user first. The user can approve the same model or choose another one. If the user declines or chooses another model, run `finish <n> --outcome cancelled` for the new entry. For a new model choice, run `start` again as in "A model that the user chooses".

A reviewer changes no file. For a reviewer, only items 1, 2, and 6 apply, and the task file is the same as before.

## End a run with `--abandon`

Before you run `close --abandon`, run `orca orchestration worker-list --environment local --run <orca_run>` and compare it with `state.json`. A worker that still runs can change the same checkout while the next run starts. If no worker without finish data still runs, run `close --abandon`. If a worker can still run, or if Orca cannot confirm that it stopped, ask the user and do not close.

## Continue a run in a new session

Use this when the user continues a run from "Before you start".

1. Read `state.json` in the run directory, and bind the Orca Run with `orca orchestration run-use --environment local --id <orca_run>`, where `<orca_run>` is the value in `state.json`.
2. If `plan.md` does not exist, the earlier session stopped before the plan, and maybe before the checks of the working tree. Do items 3, 4, and 6 of "Before you start" again. Then continue at step 1 of "Steps".
3. Read `plan.md`. Check that the current branch is the plan's branch and that the index is empty (`git branch --show-current` and `git status`). If the branch is different or the index holds staged changes, ask the user and start or cancel nothing. Every worker runs in the current checkout, so a worker that you start on the wrong branch changes the wrong files.
4. Read `decisions.md`. Then run these three commands:
   - `orca orchestration task-list --environment local --run <orca_run>` lists the tasks. A task title carries the worker number (`worker-<n> <role>`).
   - `orca orchestration worker-list --environment local --run <orca_run>` shows for each worker its `dispatchId`, `taskId`, `state`, and `liveness`.
   - `orca orchestration inbox --environment local --terminal run:<orca_run> --limit 50 --full` lists the messages to the coordinator, including the ones that an earlier session already handled. Each `worker_done` message has a payload line with `taskId`, `dispatchId`, `outcome`, and `reportPath`.
5. For each worker in `state.json` without finish data, test the cases below in the given order, and use the first one that applies. A worker that reported can still show `liveness=live` for a short time, so look at the inbox before the liveness.
   - Orca has no task with that title. The `worker-start` command never reached Orca. Run `finish <n> --outcome cancelled`, and run `start` again when you reach that step.
   - The inbox has a `worker_done` message whose payload names the worker's Dispatch ID. Read the message and the report file that `reportPath` names. If the payload says `"outcome":"succeeded"`, check the result as in "Check worker results", record the decisions, and run `finish` with `done`. If the worker reports a failure, run `finish` with `failed` (or with `quota` when the report names a quota limit), and continue with items 3 to 6 of "When a worker stops early" (for a reviewer, only item 6). Do not treat a worker that reported as a worker that stopped without a report.
   - The inbox has no `worker_done` message for the worker, and `worker-list` shows `liveness=live`. The worker still runs. Wait for its report, and start nothing else.
   - The inbox has no `worker_done` message for the worker, and Orca shows that it exited. The worker stopped without a report. Follow "When a worker stops early". Use `worker-read` only here, to diagnose a worker that sent no report.
   - You cannot tell which case applies. Ask the user, and start nothing.
6. Decide which steps are done from `decisions.md`, the role and round of each finished worker, and `git log`. Continue at the first step that is not done. Pass your own current model ID to `start`.

## Final check

1. Run the full verification commands from the plan yourself.
2. Check `git log` and `git diff` for the run. Every change must be inside the plan's scope.
3. Check that no changed comment or document has an em dash or a middle dot.
4. Check the diff for credentials, tokens, and internal addresses.
5. Read `decisions.md` and `state.json`, because the report needs them. Then run `python3 -I <skill-dir>/scripts/team.py close <run-dir>`. It writes any missing record lines and deletes the run directory. If it refuses because a worker is not finished, run `finish` for that worker. Use `--abandon` only after you tell the user and follow "End a run with `--abandon`".

## Report to the user

Write the report in the user's language. Explain the findings from English worker reports. Do not paste raw worker reports.

1. One explanation of the whole change: the problem, a concrete situation, and what changed.
2. The commits, and the verification commands with their results.
3. The accepted review findings, and the rejected ones with reasons.
4. Open issues and anything that you could not verify.
5. The models that each step used, and any quota notes.

Do not push, open a pull request, or deploy unless the user asks. If the user asks for a pull request, keep its description short: Summary, Changes, and Tests.
