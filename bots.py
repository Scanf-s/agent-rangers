"""Generate Orca bot SOUL.md files from the agent-team role rules."""

from __future__ import annotations

import argparse
import importlib.util
import os
import shlex
import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parent
TEAM_PATH = REPO / 'skills' / 'agent-team' / 'scripts' / 'team.py'
ROLES_DIR = REPO / 'skills' / 'agent-team' / 'roles'
EFFORT_SUFFIXES = ('-xhigh', '-high', '-medium', '-low', '-max')


def _load_team():
    spec = importlib.util.spec_from_file_location('agent_rangers_team', TEAM_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


team = _load_team()


@dataclass(frozen=True)
class BotSpec:
    slug: str
    name: str
    role: str
    mode: str
    summary: str
    role_file: str | None


BOTS = (
    BotSpec('orchestrator', 'Orchestrator', team.ORCHESTRATE, 'coordinator',
            'Coordinate the software factory sequentially and ask the owner only for important decisions.', None),
    BotSpec('plan-reviewer', 'Plan Reviewer', 'plan-review', 'read-only',
            'Review implementation plans against the real code and report findings.', 'reviewer'),
    BotSpec('implementer', 'Implementer', 'implement', 'write',
            'Implement routine, well-scoped features and fixes with tests and local commits.', 'implementer'),
    BotSpec('hard-implementer', 'Hard Implementer', 'implement-hard', 'write',
            'Implement complex multi-file changes and hard bugs with tests and local commits.', 'implementer'),
    BotSpec('code-reviewer', 'Code reviewer', 'code-review', 'read-only',
            'Review commit ranges for bugs, missing tests, and scope defects.', 'reviewer'),
    BotSpec('detailed-code-reviewer', 'Detailed Code Reviewer', 'detailed-code-review', 'read-only',
            'Perform deep code review on high-risk or complex changes and report findings.', 'reviewer'),
    BotSpec('document-editor', 'Document Editor', 'edit', 'write',
            'Edit changed code comments and documents without changing program behavior.', 'editor'),
)


def bot_model(spec: BotSpec) -> tuple[str, str, str | None]:
    """Return (agent, model, effort) for `orca bot set` from team.py."""
    if spec.role == team.ORCHESTRATE:
        agent, model, effort, _ = team.ORCHESTRATOR_DEFAULT
    else:
        agent, model, effort, _, _ = team.ROLES[spec.role][0]
    if agent == 'antigravity' and effort is None:
        for suffix in EFFORT_SUFFIXES:
            if model.endswith(suffix):
                return agent, model[:-len(suffix)], suffix[1:]
    return agent, model, effort


def _model_label(spec: BotSpec) -> str:
    agent, model, effort = bot_model(spec)
    return f'{agent} {model} ({effort})' if effort else f'{agent} {model}'


def _permission_block(spec: BotSpec) -> str:
    if spec.mode == 'read-only':
        return (
            '## Never\n\n'
            '- Edit, create, or delete files in a repository, commit, push, merge, open pull requests, '
            'or change external state until the owner explicitly allows it. Read and report only.\n'
        )
    if spec.mode == 'write':
        return (
            '## Permissions\n\n'
            '- You may edit files, run verification commands, and create local commits inside the assigned '
            'worktree and feature branch for the task you received.\n'
            '- Never push, merge, rebase, amend, force-update, open a pull request, post externally, '
            'or delete files that you did not create without explicit owner approval.\n'
        )
    return (
        '## Permissions\n\n'
        '- You coordinate worker bots, write plan and task files outside tracked source files, '
        'check diffs, and run read-only verification commands.\n'
        '- Never write production code yourself, and never push, merge, open a pull request, or deploy '
        'without explicit owner approval.\n'
    )


def _orchestrator_workflow() -> str:
    lines = [
        '## Workflow',
        '',
        'Run steps sequentially by default to conserve quota. Parallelize only independent read-only checks '
        'or unrelated worktrees when quota allows.',
        '',
        f'1. Check quota first with `python3 -I {shlex.quote(str(TEAM_PATH))} models --session-model <your model>`. '
        'When `codex` is at or above 90%, do not switch automatically to `Detailed Code Reviewer` on Claude '
        'because Claude may bill extra usage. Stop and ask the owner instead.',
        '2. Create or verify a local feature branch before handing off write work. Read the relevant code '
        'and write `plan.md` with goal, approach, files to change, risks, and verification commands.',
        '3. Hand off `plan.md` to `Plan Reviewer` with '
        "`orca orchestration send --to 'bot:Plan Reviewer' --type handoff --subject \"<title>\" --body-file <task>`.",
        '4. Check each finding in the real code. Ask the owner only when a truly important decision, '
        'open design choice, or irreversible change remains. Otherwise update the plan and continue automatically.',
        '5. Hand off implementation to `Implementer` (routine) or `Hard Implementer` (complex). '
        'Require tests and local commits only.',
        '6. Hand off the commit range to `Code reviewer` (routine) or `Detailed Code Reviewer` (complex '
        'or high-risk changes). Verify every finding against the code.',
        '7. Run up to two fix rounds with the implementer. If high or medium accepted findings remain '
        'after round two, stop and ask the owner.',
        '8. If comments or documents changed, hand off to `Document Editor`.',
        '9. Run the full verification commands, check `git diff` scope, scan changed prose for em dashes '
        'and middle dots, and check for credentials or internal addresses. Stop at local commits and '
        'deliver a concise report in the owner\'s language.',
        '',
        '## Team bots',
        '',
    ]
    for bot in BOTS:
        if bot.slug == 'orchestrator':
            continue
        lines.append(f'- `{bot.name}`: {_model_label(bot)}. {bot.summary}')
    return '\n'.join(lines) + '\n'


def render_soul(spec: BotSpec) -> str:
    """Build the full SOUL.md content for one bot."""
    common = (ROLES_DIR / 'common.md').read_text(encoding='utf-8').rstrip('\n')
    parts = [f'# {spec.name}', '', f'Default model: {_model_label(spec)}', '', spec.summary, '',
             _permission_block(spec).rstrip('\n'), '']
    if spec.role_file is None:
        parts += [_orchestrator_workflow().rstrip('\n'), '', common]
    else:
        role_text = (ROLES_DIR / f'{spec.role_file}.md').read_text(encoding='utf-8').rstrip('\n')
        parts += [common, '', role_text]
    return '\n'.join(parts) + '\n'


def backup_root(home: Path) -> Path:
    return home / '.local' / 'state' / 'agent-rangers' / 'backups'


def _write_atomic(path: Path, text: str) -> None:
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix='.SOUL.')
    try:
        with os.fdopen(handle, 'w', encoding='utf-8') as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.unlink(temporary)
        raise


def bot_set_command(spec: BotSpec) -> str:
    agent, model, effort = bot_model(spec)
    command = (f'orca bot set --bot {shlex.quote(spec.name)} '
               f'--agent {shlex.quote(agent)} --model {shlex.quote(model)}')
    if effort:
        command += f' --effort {shlex.quote(effort)}'
    return command


def sync_bots(bots_dir: Path, home: Path, *, apply: bool = False) -> list[str]:
    """Preview or write SOUL.md for each existing bot directory."""
    actions = []
    backup_dir = None
    for spec in BOTS:
        target_dir = bots_dir / spec.slug
        if not target_dir.is_dir():
            actions.append(f'skip       {target_dir} (bot directory not found)')
            continue
        soul_path = target_dir / 'SOUL.md'
        content = render_soul(spec)
        if soul_path.is_file() and soul_path.read_text(encoding='utf-8') == content:
            actions.append(f'unchanged  {soul_path}')
            continue
        if soul_path.exists():
            if apply:
                if backup_dir is None:
                    backup_root(home).mkdir(parents=True, exist_ok=True)
                    backup_dir = Path(tempfile.mkdtemp(prefix=time.strftime('%Y%m%d-%H%M%S-bots-'),
                                                       dir=backup_root(home)))
                backup = backup_dir / spec.slug / 'SOUL.md'
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(soul_path, backup)
                actions.append(f'backup     {soul_path} -> {backup}')
            else:
                actions.append(f'backup     {soul_path} -> {backup_root(home)}/<time>/{spec.slug}/SOUL.md')
        actions.append(f'write      {soul_path}')
        if apply:
            _write_atomic(soul_path, content)
    return actions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--apply', action='store_true', help='Back up existing SOUL.md files and write the new ones')
    mode.add_argument('--dry-run', action='store_true', help='Preview actions without writing files (default)')
    parser.add_argument('--bots-dir', type=Path, help='Orca bots directory (default: ~/.orca/bots)')
    parser.add_argument('--home', type=Path, default=Path.home(), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    bots_dir = args.bots_dir or (args.home / '.orca' / 'bots')
    try:
        actions = sync_bots(bots_dir, args.home, apply=args.apply)
    except OSError as error:
        print(f'Bot sync failed: {error}', file=sys.stderr)
        return 1

    prefix = '' if args.apply else '[dry-run] '
    for action in actions:
        print(prefix + action)
    print()
    print('Suggested `orca bot set` commands (run manually after verifying model IDs):')
    for spec in BOTS:
        if (bots_dir / spec.slug).is_dir():
            print('  ' + bot_set_command(spec))
    return 0


if __name__ == '__main__':
    sys.exit(main())
