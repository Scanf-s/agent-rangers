"""Pick worker models from the current quota, and build worker specs for the agent-team skill."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROLES_DIR = Path(__file__).resolve().parent.parent / 'roles'

# Percent of a quota window that is already used.
ECONOMY_AT = 70
STOP_AT = 90

# Each role uses its first candidate whose pool is below the candidate's weekly limit
# and below STOP_AT in the 5-hour window. A candidate is (agent, model, effort, pool, weekly limit).
ROLES = {
    'plan-review': [
        ('codex', 'gpt-6.2-astra', 'high', 'codex', ECONOMY_AT),
        ('codex', 'gpt-6.2-sol', 'high', 'codex', STOP_AT),
    ],
    'code-review': [
        ('codex', 'gpt-6.2-sol', 'high', 'codex', STOP_AT),
    ],
    # The orchestrator also runs on the Claude quota, so the implementer moves to
    # Antigravity's separate Claude quota before the Claude quota runs low.
    'implement': [
        ('claude', 'claude-sonnet-5-5', 'high', 'claude', ECONOMY_AT),
        ('antigravity', 'claude-sonnet-5-5-high', None, 'agy-claude', STOP_AT),
        ('claude', 'claude-sonnet-5-5', 'high', 'claude', STOP_AT),
    ],
    'edit': [
        ('antigravity', 'gemini-4-neon-medium', None, 'agy-gemini', ECONOMY_AT),
        ('antigravity', 'gemini-4-carbon-medium', None, 'agy-gemini', STOP_AT),
    ],
}

# The orchestrator is the main session. It is not a worker role, so it is not in ROLES.
ORCHESTRATE = 'orchestrate'
FABLE_PREFIX = 'claude-fable-'
SESSION_MODEL = re.compile(r'claude-\S+')

CLIS = ('agy', 'claude', 'codex')
POOL_NAMES = ('claude', 'codex', 'agy-gemini', 'agy-claude')
ROLE_FILES = ('common', 'implementer', 'reviewer', 'editor')

SPEC_ROLES = ('implementer', 'reviewer', 'editor')
REQUIRED_SECTIONS = ('## Goal', '## Context', '## Scope', '## Verify', '## Deliverable')
BANNED_CHARACTERS = {'\u2014': 'an em dash', '\u00b7': 'a middle dot'}
INLINE_CODE = re.compile(r'`[^`\n]*`')
# Markdown allows up to three spaces before a fence marker. With more, the line is code.
FENCE = re.compile(r'^ {0,3}(`{3,}|~{3,})(.*)$')


def _pool(session=None, weekly=None, plan=None, session_reset=None, weekly_reset=None, error=None, *,
          fable_weekly=None, fable_window=False, fable_weekly_reset=None, extra_usage=None,
          session_reset_at=None, weekly_reset_at=None) -> dict:
    # fable_window tells "the source has no separate Fable window" (False, also for a null entry) apart from
    # "the window exists but its usage is not a valid number" (True with fable_weekly None).
    return {'session': session, 'weekly': weekly, 'plan': plan,
            'session_reset': session_reset, 'weekly_reset': weekly_reset, 'error': error,
            'fable_weekly': fable_weekly, 'fable_window': fable_window,
            'fable_weekly_reset': fable_weekly_reset, 'extra_usage': extra_usage,
            'session_reset_at': session_reset_at, 'weekly_reset_at': weekly_reset_at}


def _dict(value) -> dict:
    return value if isinstance(value, dict) else {}


def _number(value) -> float | None:
    """Return a finite number, or None for a boolean, a string, NaN, or infinity."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def _percent(value) -> float | None:
    """Return a used percent. A value above 100 is valid because extra usage can pass the limit."""
    number = _number(value)
    return number if number is not None and number >= 0 else None


def _remaining_fraction(value) -> float | None:
    number = _number(value)
    return number if number is not None and number <= 1 else None


def _text(value) -> str | None:
    return value if isinstance(value, str) else None


def _utc_from_millis(value) -> str | None:
    number = _number(value)
    if number is None or number < 0:
        return None
    try:
        return datetime.fromtimestamp(number / 1000, tz=timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    except (OverflowError, OSError, ValueError):
        return None


def parse_orca(data) -> dict:
    """Read the Claude and Codex pools from `orca account list --json`."""
    limits = _dict(_dict(_dict(data).get('result')).get('rateLimits'))
    pools = {}
    for name in ('claude', 'codex'):
        entry = limits.get(name)
        if not isinstance(entry, dict) or entry.get('status') != 'ok':
            pools[name] = _pool(error=_dict(entry).get('error') or 'Orca reports no usage')
            continue
        session = _dict(entry.get('session'))
        weekly = _dict(entry.get('weekly'))
        fable = _dict(entry.get('fableWeekly'))
        enabled = _dict(entry.get('extraUsage')).get('enabled')
        pools[name] = _pool(
            _percent(session.get('usedPercent')), _percent(weekly.get('usedPercent')), _text(entry.get('planType')),
            _text(session.get('resetDescription')), _text(weekly.get('resetDescription')),
            fable_weekly=_percent(fable.get('usedPercent')), fable_window=entry.get('fableWeekly') is not None,
            fable_weekly_reset=_text(fable.get('resetDescription')),
            extra_usage=enabled if isinstance(enabled, bool) else None,
            session_reset_at=_utc_from_millis(session.get('resetsAt')),
            weekly_reset_at=_utc_from_millis(weekly.get('resetsAt')))
    return pools


def parse_agy(data) -> dict:
    """Read the Gemini and Claude pools from `agy usage --json`."""
    groups = _dict(_dict(_dict(data).get('command')).get('data')).get('groups')
    pools = {}
    for group in groups if isinstance(groups, list) else []:
        name = str(_dict(group).get('name', '')).lower()
        pool = 'agy-gemini' if name.startswith('gemini') else 'agy-claude' if 'claude' in name else None
        if pool is None:
            continue
        used = {}
        resets = {}
        buckets = _dict(group).get('buckets')
        for bucket in map(_dict, buckets if isinstance(buckets, list) else []):
            window = bucket.get('window')
            remaining = _remaining_fraction(bucket.get('remaining_fraction'))
            if window in ('5h', 'weekly') and remaining is not None:
                used[window] = (1 - remaining) * 100
                resets[window] = _text(bucket.get('reset_time'))
        pools[pool] = _pool(used.get('5h'), used.get('weekly'), None, resets.get('5h'), resets.get('weekly'),
                            session_reset_at=resets.get('5h'), weekly_reset_at=resets.get('weekly'))
    for pool in ('agy-gemini', 'agy-claude'):
        pools.setdefault(pool, _pool(error='agy usage has no group for this pool'))
    return pools


def _run_json(command: list[str]):
    result = subprocess.run(command, capture_output=True, text=True, timeout=60, check=True)
    return json.loads(result.stdout)


def read_pools() -> dict:
    pools = {}
    readers = (
        ([os.environ.get('ORCA_CLI_COMMAND') or 'orca', 'account', 'list', '--json'], parse_orca, ('claude', 'codex')),
        (['agy', 'usage', '--json'], parse_agy, ('agy-gemini', 'agy-claude')),
    )
    for command, parse, names in readers:
        try:
            pools.update(parse(_run_json(command)))
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            for name in names:
                pools[name] = _pool(error=f'`{" ".join(command)}` failed: {error}')
    return pools


def _show(value) -> str:
    return '?' if value is None else f'{round(value, 1):g}%'


def _is_known(pool: dict) -> bool:
    return not pool['error'] and pool['session'] is not None and pool['weekly'] is not None


def _missing_windows(pool: dict) -> str:
    return ' and '.join(label for label, key in (('5-hour', 'session'), ('weekly', 'weekly')) if pool[key] is None)


def _unknown_reason(pool: dict) -> str:
    if pool['error']:
        return f'usage is unknown ({pool["error"]})'
    return f'{_missing_windows(pool)} usage is unknown'


def _blocker(pool: dict, weekly_limit: int) -> str | None:
    """Return why a known usage value blocks a candidate, or None. An unknown value never blocks here."""
    if pool['session'] is not None and pool['session'] >= STOP_AT:
        return f"5-hour usage is {_show(pool['session'])} (resets {pool['session_reset'] or 'unknown'})"
    if pool['weekly'] is not None and pool['weekly'] >= weekly_limit:
        return (f"weekly usage is {_show(pool['weekly'])} "
                f"(limit {weekly_limit}%, resets {pool['weekly_reset'] or 'unknown'})")
    return None


def pool_notes(pools: dict) -> list[str]:
    notes = []
    for name in sorted(pools):
        pool = pools[name]
        if pool['error']:
            notes.append(f'{name}: usage unknown ({pool["error"]}).')
        elif not _is_known(pool):
            notes.append(f'{name}: {_missing_windows(pool)} usage unknown.')
        if pool['extra_usage']:
            notes.append(f'{name}: extra usage is on, so work past the limit is billed.')
    return notes


def choose(pools: dict, allow_unknown: bool = False) -> tuple[dict, list[str]]:
    """Return the selected candidate per worker role (None means ask the user) and notes."""
    selected = {}
    notes = pool_notes(pools)
    for role, candidates in ROLES.items():
        selected[role] = None
        skipped = []
        first_unknown = None
        for agent, model, effort, pool_name, weekly_limit in candidates:
            pool = pools.get(pool_name) or _pool(error='missing')
            choice = {'agent': agent, 'model': model, 'effort': effort, 'pool': pool_name}
            reason = _blocker(pool, weekly_limit)
            if reason is not None:
                skipped.append(f'{model} skipped because {pool_name} {reason}')
            elif not _is_known(pool):
                skipped.append(f'{model} skipped because {pool_name} {_unknown_reason(pool)}')
                first_unknown = first_unknown or choice
            else:
                selected[role] = choice
                break
        if selected[role] is None and allow_unknown and first_unknown:
            selected[role] = first_unknown
            outcome = f"use {first_unknown['model']} with unknown usage, which the user allowed"
        elif selected[role] is None:
            outcome = 'ask the user' + ('. The user may allow unknown usage with --allow-unknown' if first_unknown else '')
        else:
            outcome = f"use {selected[role]['model']}"
        if skipped:
            notes.append(f'{role}: {"; ".join(skipped)}. Next step: {outcome}.')
    return selected, notes


def parse_session_model(value: str) -> str:
    """Accept a full Claude model ID. An alias such as `fable` cannot be matched to a usage window."""
    if not SESSION_MODEL.fullmatch(value):
        raise argparse.ArgumentTypeError(
            f'{value!r} is not a full Claude model ID. Use the full ID that starts with "claude-", '
            f'for example {FABLE_PREFIX}5-2.')
    return value


def choose_orchestrator(pools: dict, session_model: str | None = None,
                        allow_unknown: bool = False) -> tuple[dict | None, list[str]]:
    """Check the Claude pool for the orchestrator. Return the row (None means ask the user) and notes."""
    pool = pools.get('claude') or _pool(error='missing')
    fable = bool(session_model) and session_model.startswith(FABLE_PREFIX)
    row = {'agent': 'claude', 'model': session_model or '(this session)', 'effort': None, 'pool': 'claude'}
    notes = []
    blockers = []
    reason = _blocker(pool, STOP_AT)
    if reason:
        blockers.append(reason)
    fable_value = pool['fable_weekly']
    if fable:
        note = (f"Fable weekly usage is {_show(fable_value)} "
                f"(limit {STOP_AT}%, resets {pool['fable_weekly_reset'] or 'unknown'})")
        if fable_value is not None and fable_value >= STOP_AT:
            blockers.append(note)
        elif fable_value is not None:
            notes.append(f'{ORCHESTRATE}: {note}.')
    unknown = []
    if not _is_known(pool):
        unknown.append(_unknown_reason(pool))
    if fable and pool['fable_window'] and fable_value is None and not pool['error']:
        unknown.append('Fable weekly usage is unknown')
    if blockers:
        notes.append(f'{ORCHESTRATE}: claude {"; ".join(blockers)}. Next step: ask the user.')
        return None, notes
    if unknown and allow_unknown:
        notes.append(f'{ORCHESTRATE}: claude {"; ".join(unknown)}. Next step: continue, which the user allowed.')
        return row, notes
    if unknown:
        notes.append(f'{ORCHESTRATE}: claude {"; ".join(unknown)}. '
                     'Next step: ask the user. The user may allow unknown usage with --allow-unknown.')
        return None, notes
    return row, notes


def choose_all(pools: dict, session_model: str | None = None, allow_unknown: bool = False) -> tuple[dict, list[str]]:
    """Return the worker roles followed by the orchestrator row, and all notes."""
    selected, notes = choose(pools, allow_unknown)
    orchestrator, orchestrator_notes = choose_orchestrator(pools, session_model, allow_unknown)
    return {**selected, ORCHESTRATE: orchestrator}, notes + orchestrator_notes


def exit_code(selected: dict, role: str | None = None) -> int:
    """Return 3 when the given role, or any role when none is given, needs the user."""
    blocked = selected[role] is None if role else None in selected.values()
    return 3 if blocked else 0


def format_models(pools: dict, selected: dict, notes: list[str]) -> str:
    lines = ['Quota used (5-hour / weekly)']
    for name in sorted(pools):
        pool = pools[name]
        plan = f"  plan: {pool['plan']}" if pool['plan'] else ''
        lines.append(f"  {name:<11} {_show(pool['session']):>6} / {_show(pool['weekly']):>6}{plan}")
    lines += ['', f"{'Role':<12} {'Agent':<12} {'Model':<24} Effort"]
    for role, choice in selected.items():
        if choice is None:
            lines.append(f'{role:<12} ASK USER')
        else:
            lines.append(f"{role:<12} {choice['agent']:<12} {choice['model']:<24} {choice['effort'] or '-'}")
    if notes:
        lines += ['', 'Notes'] + [f'- {note}' for note in notes]
    return '\n'.join(lines)


def run_checks(pools: dict, find=None, roles_dir: Path = ROLES_DIR) -> list[tuple[bool, str]]:
    """Check the CLIs, the pools, and the role files. Return (passed, line) for each check."""
    find = find or shutil.which
    results = []
    for name, command in (('orca', os.environ.get('ORCA_CLI_COMMAND') or 'orca'), *((cli, cli) for cli in CLIS)):
        found = bool(find(command))
        results.append((found, f'cli {name}: ' + ('found on PATH' if found else 'not found on PATH')))
    for name in POOL_NAMES:
        pool = pools.get(name) or _pool(error='no reading')
        if _is_known(pool):
            results.append((True, f"pool {name}: known (5-hour {_show(pool['session'])}, weekly {_show(pool['weekly'])})"))
        else:
            reason = pool['error'] or f'{_missing_windows(pool)} usage has no valid number'
            results.append((False, f'pool {name}: {reason}'))
    for name in ROLE_FILES:
        found = (roles_dir / f'{name}.md').is_file()
        results.append((found, f'role file {name}.md: ' + ('found' if found else 'missing')))
    return results


def _classify(lines: list[str]) -> list[tuple[int, str, str]]:
    """Return (line number, text, kind), where kind is 'prose', 'fence', or 'code'."""
    result = []
    fence = None
    for number, line in enumerate(lines, start=1):
        match = FENCE.match(line)
        marker, rest = match.groups() if match else ('', '')
        # Markdown closes a block only with the same character, at least as many times,
        # and nothing else on the line. A backtick fence cannot have a backtick after it.
        if fence is None and marker and not (marker[0] == '`' and '`' in rest):
            fence = marker
            kind = 'fence'
        elif fence and marker[:1] == fence[0] and len(marker) >= len(fence) and not rest.strip():
            fence = None
            kind = 'fence'
        else:
            kind = 'code' if fence else 'prose'
        result.append((number, line, kind))
    return result


def _task_problems(task_text: str) -> list[str]:
    lines = _classify(task_text.splitlines())
    problems = []
    for section in REQUIRED_SECTIONS:
        starts = [index for index, (_, line, kind) in enumerate(lines) if kind == 'prose' and line.rstrip() == section]
        if not starts:
            problems.append(f'missing section "{section}"')
            continue
        has_content = False
        for _, line, kind in lines[starts[0] + 1:]:
            if kind == 'prose' and line.startswith('## '):
                break
            has_content = has_content or (kind != 'fence' and bool(line.strip()))
        if not has_content:
            problems.append(f'section "{section}" is empty')
    # Exact quotations and expected output go in code formatting, so the check skips code.
    for number, line, kind in lines:
        for character, name in BANNED_CHARACTERS.items():
            if kind == 'prose' and character in INLINE_CODE.sub('', line):
                problems.append(f'line {number} has {name} outside code')
    return problems


def build_spec(role: str, task_text: str) -> str:
    if role not in SPEC_ROLES:
        raise ValueError(f'Unknown role {role!r}. Choose from: {", ".join(SPEC_ROLES)}')
    problems = _task_problems(task_text)
    if problems:
        raise ValueError('The task file is not ready: ' + '; '.join(problems))
    parts = [(ROLES_DIR / 'common.md').read_text(encoding='utf-8'),
             (ROLES_DIR / f'{role}.md').read_text(encoding='utf-8'),
             '# Task\n\n' + task_text]
    return '\n'.join(part.rstrip('\n') + '\n' for part in parts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    models = commands.add_parser('models', help='Show quota usage and the model for each role')
    models.add_argument('--role', choices=[*ROLES, ORCHESTRATE], help='Exit with 3 only when this role needs the user')
    models.add_argument('--session-model', type=parse_session_model,
                        help='Full model ID of this session, for the orchestrate row')
    models.add_argument('--allow-unknown', action='store_true',
                        help='Select a candidate whose usage is unknown when no known candidate fits')
    models.add_argument('--json', action='store_true', help='Print JSON instead of text')
    commands.add_parser('check', help='Check the CLIs, the usage readings, and the role files')
    spec = commands.add_parser('spec', help='Write a worker spec: role rules followed by the task')
    spec.add_argument('role', choices=SPEC_ROLES)
    spec.add_argument('task', type=Path, help='Markdown task file')
    spec.add_argument('out', type=Path, help='Spec file to write')
    args = parser.parse_args(argv)

    if args.command == 'models':
        pools = read_pools()
        selected, notes = choose_all(pools, args.session_model, args.allow_unknown)
        if args.json:
            print(json.dumps({'pools': pools, 'roles': selected, 'notes': notes}, indent=2))
        else:
            print(format_models(pools, selected, notes))
        return exit_code(selected, args.role)

    if args.command == 'check':
        results = run_checks(read_pools())
        for passed, line in results:
            print(f"{'ok  ' if passed else 'FAIL'}  {line}")
        return 0 if all(passed for passed, _ in results) else 1

    try:
        text = build_spec(args.role, args.task.read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text, encoding='utf-8')
    print(args.out)
    return 0


if __name__ == '__main__':
    sys.exit(main())
