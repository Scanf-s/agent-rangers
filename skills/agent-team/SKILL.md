---
name: agent-team
description: Run a coding task with an Orca agent team on personal plans. The main session orchestrates. Codex reviews the plan and the code, Claude Sonnet implements, and Antigravity edits comments and documents. A script picks each model from the current quota. Use when the user types /agent-team or asks to run a task with "the team", "this orchestration", or these named agents.
---

# Agent team

You are the orchestrator. You plan, write task files, start workers, check their results, and report to the user. In a team run you do not write code yourself.

Load the `orchestration` skill first and follow its guide for every Orca command.

`<skill-dir>` below means the base directory of this skill.

## Files

- `roles/common.md`: rules for every agent. `scripts/team.py spec` puts it at the top of every spec.
- `roles/implementer.md`, `roles/reviewer.md`, `roles/editor.md`: the rules for each worker role.
- `scripts/team.py models`: reads the current quota and shows the agent, model, and effort for each role, and a row for your own quota. It changes nothing.
- `scripts/team.py check`: checks the CLIs, the usage readings, and the role files. Run it when `init` or `start` fails for an unclear reason.
- `scripts/team.py init`: creates the run directory with `state.json`.
- `scripts/team.py start`: picks the model for one worker, records it in `state.json`, and prints the `worker-start` command.
- `scripts/team.py finish`: saves the end of one worker and appends its line to the records file.
- `scripts/team.py close`: writes the missing record lines and deletes the run directory.
- `scripts/team.py spec`: checks a task file and writes the full spec for one worker. `start --task` does the same.

## Before you start

1. List the directories in `<git-common-dir>/agent-team/`. Get `<git-common-dir>` from `git rev-parse --path-format=absolute --git-common-dir`. For a directory with `state.json`, ask the user whether to continue that run or to end it with `close --abandon`. If the user continues it, skip the rest of this section and follow "Continue a run in a new session". For a directory without `state.json` (from an older version of this skill), tell the user, keep it, and do not reuse its name.
2. If the task is small (one or two files, a few lines, no design choice, and no change that other code depends on), tell the user in one line and do it directly in this session. Run the team only if the user then asks for it.
3. Run `git status` in the project. If there are changes that the user has not committed, ask the user how to handle them. The index must be empty before a worker starts, because a worker's commit includes everything that is staged. Unstaged changes may stay only in files outside the plan's scope, and the Context section of every task must list them.
4. If the current branch is the default branch, create a local feature branch.
5. Create an Orca Run with `orca orchestration run-create --environment local --objective "<title>"`. Then create the run directory with `python3 -I <skill-dir>/scripts/team.py init <git-common-dir>/agent-team/<date>-<short-name> --session-model <your own model ID> --orca-run <orca-run-id>`. Use a name that does not exist yet. Git ignores this directory, and it survives after the session.
6. Note the branch and the starting commit (`git rev-parse HEAD`). The plan must name both.

## Models and quota

Before you start a worker, write its task file (see "Write a task file"). Then run:

```text
python3 -I <skill-dir>/scripts/team.py start <run-dir> <role> --session-model <your own model ID> --task <task-file> [--round <n>] [--allow-unknown]
```

`<role>` is the role name from the step table. `start` reads the quota, picks the agent, model, and effort, records the worker in `state.json`, and prints them with the spec path and the full `orca orchestration worker-start` command. Run that command as printed.

- Do not choose another model without asking the user.
- If it prints notes about a cheaper model, tell the user in one line.
- If it exits with code 3, the role or your own quota needs the user. Stop and ask the user. The user can wait for the reset time or allow a model change. A blocked role does not block the other steps.
- If it exits with code 1, it refused the action (for example, a task file with a missing section, or a CLI that is not on `PATH`). Read the message and fix the cause.
- If `init` or `start` fails for an unclear reason, run `python3 -I <skill-dir>/scripts/team.py check` and show the user the `FAIL` lines.
- After each worker report and your decision about it, run `python3 -I <skill-dir>/scripts/team.py finish <run-dir> <worker> --outcome <done|quota|failed>`. For a reviewer, add `--findings <n> --accepted <n> --rejected <n>`. The script appends one line to the records file, so run `finish` once for each worker.
- If a worker stops because of a quota limit, do not retry it. Follow "When a worker stops early", and tell the user.

### Unknown usage

If the script cannot read the usage of a pool (a CLI failed, or its output changed), it does not choose that pool silently. The role says `ASK USER` and the notes say why. A usage value that is known and at or above its limit still blocks the pool, also when the other window is unknown. A known candidate below its limits always comes before a candidate with unknown usage.

Tell the user which pool is unknown. Only if the user allows it, add `--allow-unknown` to every later `init`, `start`, and `models` call of the run. The script does not store this flag, so a later session must ask the user again.

To see the quota without starting a worker, run `python3 -I <skill-dir>/scripts/team.py models --session-model <your own model ID>`.

## The orchestrator's own quota

You run on the Claude quota. The implementer also uses it until its usage is high. Fable models have a separate weekly window as well.

- At the start of the run, tell the user in one line your model ID and the Claude usage that `init` printed. For a model ID that starts with `claude-fable-`, include the Fable weekly usage from the notes.
- When the notes say that extra usage is on, tell the user that work past the limit is billed.
- If `init` or `start` says that `orchestrate` needs the user, stop at that step and tell the user. The run directory keeps its state, so a later session can continue the run.
- Do not change the session model yourself.

## Steps

Run the steps one at a time with `--worktree current`, because every step uses the same files. Start the next step only after you read the previous report and check its evidence.

| Step | Role file | Role for `team.py start` |
|---|---|---|
| 1. Plan | none (you) | none |
| 2. Plan review | `reviewer` | `plan-review` |
| 3. Implement | `implementer` | `implement` |
| 4. Code review | `reviewer` | `code-review` |
| 5. Fix findings | the step 3 worker, or a new `implementer` | `implement` |
| 6. Edit comments and documents | `editor` | `edit` |
| 7. Final check and report | none (you) | none |

1. **Plan.** Read the relevant code with read-only commands. Write `plan.md` in the run directory: the goal, the approach, the files to change, the risks, and the verification commands. List open questions separately.
2. **Plan review.** Start a reviewer with the plan. Check each finding in the code yourself, then update the plan. If the plan still has a design choice or an open question, show the user the options with their pros and cons and your recommendation, and wait for an answer. Otherwise continue without asking.
3. **Implement.** Start an implementer with the final plan. The implementer commits locally and does not push.
4. **Code review.** Start a reviewer with the commit range, the plan, and the implementer's task file.
5. **Fix findings.** Check each finding in the code. Write a task file for the fixes. Then run `start` with `implement`, `--task <task-file>`, and `--round <n>`. Use `--round 1` for the first fix round and `--round 2` for the second. If `start` prints the same agent and model as the worker of step 3, ignore the printed command and send the task file to that worker with `orca orchestration send --to dispatch:<id> --subject "<topic>" --body-file <task-file>`. Otherwise run the `worker-start` command that `start` printed. In both cases it is one worker in `state.json`, and you run `finish` for it. Say which findings you rejected and why. If the fixes change logic, start a short code review of the fix commits. Do at most two fix rounds. If the review of the second round still has an accepted finding of high or medium severity, stop and ask the user.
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

- Treat every worker claim as unverified until you check it. Read the diff and run the key commands again.
- If a reviewer finding is wrong, reject it and record the reason for the report.
- When the user asks for an independent opinion, give the reviewer the code and the question, not your conclusion.

## Record decisions

Keep `decisions.md` in the run directory. After each reviewer report, write there the accepted findings, the rejected findings with the reasons, and the next action. Do this before you run `finish`, and pass the counts to `finish`.

## When a worker stops early

A worker can stop without `worker_done`, for example because of a quota limit or a crash. Do these in order:

1. Orca reports the worker. Read its last output with `orca orchestration worker-read`, and check its state with `orca orchestration worker-show`. Start no replacement while the old worker can still run. If Orca cannot confirm that it exited, ask the user.
2. Run `finish` with the outcome `quota` or `failed`.
3. Check that the current branch is the plan's branch. Run `git status` and `git log <starting commit>..HEAD`.
4. Save uncommitted changes in the plan's files with `git stash push --include-untracked -m "<message>" -- <files>`. Never delete them. Name the stash in the final report.
5. Run the plan's verification commands on `HEAD`, and write the result to `decisions.md`. If they fail, tell the user.
6. Write a new task file that lists the finished commits, the remaining plan items, and the stash as unverified material. Run `start` again with the same role and round. If it selects the same agent and pool that just stopped, ask the user.

A reviewer changes no file. For a reviewer, only items 1, 2, and 6 apply, and the task file is the same as before.

## Continue a run in a new session

Use this when the user continues a run from "Before you start".

1. Read `state.json` in the run directory, and bind the Orca Run with `orca orchestration run-use --id <orca_run>`, where `<orca_run>` is the value in `state.json`.
2. Read `plan.md`, `decisions.md`, and `state.json`. Run `orca orchestration task-list --run <orca_run>`. The task titles carry the worker numbers.
3. Handle each worker that has no finish data as in "When a worker stops early".
4. Decide which steps are done from `decisions.md`, the role and round of each finished worker, and `git log`. Continue at the first step that is not done. Pass your own current model ID to `start`.

## Final check

1. Run the full verification commands from the plan yourself.
2. Check `git log` and `git diff` for the run. Every change must be inside the plan's scope.
3. Check that no changed comment or document has an em dash or a middle dot.
4. Check the diff for credentials, tokens, and internal addresses.
5. Read `decisions.md` and `state.json`, because the report needs them. Then run `python3 -I <skill-dir>/scripts/team.py close <run-dir>`. It writes the record lines that are missing and deletes the run directory. If it refuses because a worker is not finished, run `finish` for that worker, or use `--abandon` after you tell the user.

## Report to the user

Write the report in the user's language. Explain the findings from English worker reports. Do not paste raw worker reports.

1. One explanation of the whole change: the problem, a concrete situation, and what changed.
2. The commits, and the verification commands with their results.
3. The accepted review findings, and the rejected ones with reasons.
4. Open issues and anything that you could not verify.
5. The models that each step used, and any quota notes.

Do not push, open a pull request, or deploy unless the user asks. If the user asks for a pull request, keep its description short: Summary, Changes, and Tests.
