"""Pick worker models from the current quota, and build worker specs for the agent-team skill."""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
import tempfile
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
WORKER_SPEC_ROLE = {'plan-review': 'reviewer', 'code-review': 'reviewer', 'implement': 'implementer', 'edit': 'editor'}
AGENT_CLIS = {'codex': 'codex', 'claude': 'claude', 'antigravity': 'agy'}

RUN_PARENT = 'agent-team'
STATE_FILE = 'state.json'
STATE_VERSION = 1
FINISH_OUTCOMES = ('done', 'quota', 'failed', 'cancelled')
SNAPSHOT_FIELDS = ('session', 'weekly', 'fable_weekly', 'session_reset_at', 'weekly_reset_at')
# A record line holds only labels and numbers: no path, no error text, and no task text.
RECORD_FIELDS = ('run_id', 'worker', 'role', 'round', 'agent', 'model', 'effort', 'pool', 'plan', 'session_model',
                 'started_at', 'finished_at', 'outcome', 'findings', 'accepted', 'rejected', 'before', 'after')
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
            # A very negative fraction overflows to infinity, so the used percent is checked again.
            used_percent = None if remaining is None else _percent((1 - remaining) * 100)
            if window in ('5h', 'weekly') and used_percent is not None:
                used[window] = used_percent
                resets[window] = _text(bucket.get('reset_time'))
        pools[pool] = _pool(used.get('5h'), used.get('weekly'), None, resets.get('5h'), resets.get('weekly'),
                            session_reset_at=resets.get('5h'), weekly_reset_at=resets.get('weekly'))
    for pool in ('agy-gemini', 'agy-claude'):
        pools.setdefault(pool, _pool(error='agy usage has no group for this pool'))
    return pools


def orca_command() -> str:
    return os.environ.get('ORCA_CLI_COMMAND') or 'orca'


def _run_json(command: list[str]):
    result = subprocess.run(command, capture_output=True, text=True, timeout=60, check=True)
    return json.loads(result.stdout)


def read_pools() -> dict:
    pools = {}
    readers = (
        ([orca_command(), 'account', 'list', '--json'], parse_orca, ('claude', 'codex')),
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


def run_checks(pools: dict, find=None, roles_dir: Path | None = None) -> list[tuple[bool, str]]:
    """Check the CLIs, the pools, and the role files. Return (passed, line) for each check."""
    find = find or shutil.which
    roles_dir = roles_dir or ROLES_DIR
    results = []
    for name, command in (('orca', orca_command()), *((cli, cli) for cli in CLIS)):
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


class RunError(Exception):
    """A refused action. The message says why, and the exit code is 1."""


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def records_path(home: Path) -> Path:
    return home / '.local' / 'state' / 'agent-rangers' / 'runs.jsonl'


def _run_path(run_dir: Path, existing: bool = True) -> Path:
    """Accept only a path inside a real directory named `agent-team`. An existing run must not be a link either.

    Directories above `agent-team` may be links, so the path is not fully resolved.
    """
    path = Path(os.path.abspath(run_dir))
    if path.parent.name != RUN_PARENT:
        raise RunError(f'The run directory must be inside a directory named "{RUN_PARENT}": {run_dir}')
    if path.parent.is_symlink():
        raise RunError(f'The "{RUN_PARENT}" directory is a symbolic link: {path.parent}')
    if existing and path.is_symlink():
        raise RunError(f'The run directory is a symbolic link: {run_dir}')
    return path


def _valid_state(state) -> bool:
    if not isinstance(state, dict) or state.get('version') != STATE_VERSION:
        return False
    if not all(isinstance(state.get(key), str) and state[key].strip() for key in ('run_id', 'orca_run')):
        return False
    workers = state.get('workers')
    if not isinstance(workers, list) or not all(isinstance(worker, dict) for worker in workers):
        return False
    numbers = [worker.get('worker') for worker in workers]
    if not all(type(number) is int and number >= 1 for number in numbers) or len(set(numbers)) != len(numbers):
        return False
    return all(field in worker for worker in workers for field in RECORD_FIELDS if field != 'run_id')


def read_state(path: Path) -> dict:
    if (path / STATE_FILE).is_symlink():
        raise RunError(f'{path / STATE_FILE} is a symbolic link')
    try:
        state = json.loads((path / STATE_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError) as error:
        raise RunError(f'{path / STATE_FILE} cannot be read: {error}')
    if not _valid_state(state):
        raise RunError(f'{path / STATE_FILE} is not a valid state file')
    return state


def write_state(path: Path, state: dict) -> None:
    """Replace state.json in one step, so a reader never sees half a file."""
    handle, temp = tempfile.mkstemp(dir=path, prefix='.state-', suffix='.tmp')
    try:
        with os.fdopen(handle, 'w', encoding='utf-8') as out:
            json.dump(state, out, indent=2)
            out.write('\n')
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path / STATE_FILE)
    except BaseException:
        if os.path.exists(temp):
            os.unlink(temp)
        raise


def snapshot(pools: dict) -> dict:
    result = {}
    for name in POOL_NAMES:
        pool = pools.get(name) or _pool(error='missing')
        result[name] = {key: pool[key] for key in SNAPSHOT_FIELDS}
    return result


def init_run(run_dir: Path, session_model: str, orca_run: str, pools: dict,
             allow_unknown: bool = False) -> tuple[int, str]:
    """Create a run directory with state.json. Return (exit code, text)."""
    path = _run_path(run_dir, existing=False)
    if not orca_run.strip():
        raise RunError('The Orca Run ID must not be empty')
    if os.path.lexists(path):
        raise RunError(f'{run_dir} already exists. A new run needs a new directory name.')
    selected, notes = choose_all(pools, session_model, allow_unknown)
    table = format_models(pools, selected, notes)
    if selected[ORCHESTRATE] is None:
        return 3, table
    path.mkdir(parents=True)
    state = {'version': STATE_VERSION, 'run_id': secrets.token_hex(6), 'orca_run': orca_run,
             'started_at': _utc_now(), 'workers': []}
    try:
        write_state(path, state)
    except BaseException:
        # Without state.json the name is taken, and close refuses the directory.
        shutil.rmtree(path, ignore_errors=True)
        raise
    return 0, f"Run ID: {state['run_id']}\n\n{table}"


def start_run(run_dir: Path, role: str, session_model: str, pools: dict, task: Path | None = None,
              round_number: int = 0, allow_unknown: bool = False, find=None) -> tuple[int, str]:
    """Pick the model for one worker and record it in state.json. Return (exit code, text)."""
    if role not in ROLES:
        raise RunError(f'Unknown role {role!r}. Choose from: {", ".join(ROLES)}')
    path = _run_path(run_dir)
    state = read_state(path)
    selected, notes = choose_all(pools, session_model, allow_unknown)
    if selected[ORCHESTRATE] is None or selected[role] is None:
        return 3, format_models(pools, selected, notes)
    choice = selected[role]
    find = find or shutil.which
    needed = (('orca', orca_command()), (AGENT_CLIS[choice['agent']],) * 2)
    missing = [name for name, command in needed if not find(command)]
    if missing:
        raise RunError(f'Not found on PATH: {", ".join(missing)}')
    number = max((worker['worker'] for worker in state['workers']), default=0) + 1
    spec_path = None
    if task is not None:
        try:
            text = build_spec(WORKER_SPEC_ROLE[role], task.read_text(encoding='utf-8'))
        except OSError as error:
            raise RunError(f'The task file cannot be read: {error}')
        except ValueError as error:
            raise RunError(str(error))
        spec_path = path / f'worker-{number}.spec.md'
        spec_path.write_text(text, encoding='utf-8')
    state['workers'].append({
        'worker': number, 'role': role, 'round': round_number, 'agent': choice['agent'], 'model': choice['model'],
        'effort': choice['effort'], 'pool': choice['pool'], 'plan': pools[choice['pool']]['plan'],
        'session_model': session_model, 'started_at': _utc_now(), 'finished_at': None, 'outcome': None,
        'findings': None, 'accepted': None, 'rejected': None, 'before': snapshot(pools), 'after': None})
    write_state(path, state)
    lines = [f'Worker {number}: {role}', f"Agent: {choice['agent']}", f"Model: {choice['model']}",
             f"Effort: {choice['effort'] or '-'}"]
    if notes:
        lines += ['Notes:'] + [f'- {note}' for note in notes]
    if spec_path:
        command = (f"{shlex.quote(orca_command())} orchestration worker-start --environment local "
                   f"--run {shlex.quote(state['orca_run'])} --spec-file {shlex.quote(str(spec_path))} "
                   f"--task-title \"worker-{number} {role}\" --worktree current --agent {choice['agent']} "
                   f"--model {choice['model']}")
        if choice['effort']:
            command += f" --effort {choice['effort']}"
        lines += [f'Spec: {spec_path}', 'Command:', command]
    return 0, '\n'.join(lines)


def _record(state: dict, worker: dict) -> dict:
    return {field: state['run_id'] if field == 'run_id' else worker.get(field) for field in RECORD_FIELDS}


def append_record(records: Path, record: dict) -> bool:
    """Append one line unless the file already has this exact line. Return whether it wrote."""
    records.parent.mkdir(parents=True, exist_ok=True)
    data = records.read_bytes() if records.exists() else b''
    for line in data.decode('utf-8', errors='replace').splitlines():
        try:
            old = json.loads(line)
        except ValueError:
            continue
        if old == record:
            return False
    # A half-written last line must not join the new line.
    prefix = '\n' if data and not data.endswith(b'\n') else ''
    with open(records, 'a', encoding='utf-8') as out:
        out.write(prefix + json.dumps(record) + '\n')
        out.flush()
        # close deletes the run directory right after the append.
        os.fsync(out.fileno())
    return True


def _save_finish(worker: dict, outcome: str, pools: dict, counts: tuple = (None, None, None)) -> None:
    worker.update(finished_at=_utc_now(), outcome=outcome, after=snapshot(pools),
                  findings=counts[0], accepted=counts[1], rejected=counts[2])


def finish_run(run_dir: Path, number: int, outcome: str, pools: dict, records: Path,
               counts: tuple = (None, None, None)) -> tuple[int, str]:
    """Save the end of one worker in state.json, then append its record line."""
    path = _run_path(run_dir)
    state = read_state(path)
    worker = next((item for item in state['workers'] if item['worker'] == number), None)
    if worker is None:
        raise RunError(f'Worker {number} is not in this run')
    if worker['outcome'] is None:
        _save_finish(worker, outcome, pools, counts)
        write_state(path, state)
    elif worker['outcome'] != outcome:
        raise RunError(f"Worker {number} already finished with the outcome {worker['outcome']}")
    written = append_record(records, _record(state, worker))
    return 0, f"Worker {number} finished with the outcome {worker['outcome']}. " + (
        'The record line is written.' if written else 'The record line was already there.')


def close_run(run_dir: Path, abandon: bool, pools: dict, records: Path) -> tuple[int, str]:
    """Make sure that every worker has a record line, then delete the run directory."""
    path = _run_path(run_dir)
    state = read_state(path)
    unfinished = [worker for worker in state['workers'] if worker['outcome'] is None]
    if unfinished and not abandon:
        numbers = ', '.join(str(worker['worker']) for worker in unfinished)
        raise RunError(f'These workers are not finished: {numbers}. Run finish for each one, or use --abandon.')
    for worker in unfinished:
        _save_finish(worker, 'abandoned', pools)
    if unfinished:
        write_state(path, state)
    written = sum(append_record(records, _record(state, worker)) for worker in state['workers'])
    shutil.rmtree(path)
    return 0, f"Run {state['run_id']} closed: {written} new record lines, directory deleted."


def _count(value: str) -> int:
    if not (value.isascii() and value.isdigit()):
        raise argparse.ArgumentTypeError(f'{value!r} is not a whole number of 0 or more')
    return int(value)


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
    home = argparse.ArgumentParser(add_help=False)
    home.add_argument('--home', type=Path, default=None, help=argparse.SUPPRESS)
    allow = argparse.ArgumentParser(add_help=False)
    allow.add_argument('--allow-unknown', action='store_true',
                       help='Continue when usage is unknown. Use it only when the user allows it.')
    init = commands.add_parser('init', parents=[home, allow], help='Create a run directory with state.json')
    init.add_argument('run_dir', type=Path)
    init.add_argument('--session-model', type=parse_session_model, required=True)
    init.add_argument('--orca-run', required=True, help='ID of the Orca run')
    start = commands.add_parser('start', parents=[home, allow], help='Pick a model for one worker and record it')
    start.add_argument('run_dir', type=Path)
    start.add_argument('role', choices=list(ROLES))
    start.add_argument('--session-model', type=parse_session_model, required=True)
    start.add_argument('--task', type=Path, help='Task file to build the spec from')
    start.add_argument('--round', type=_count, default=0, dest='round_number', metavar='N', help='Fix round, 0 for the first pass')
    finish = commands.add_parser('finish', parents=[home], help='Record the end of one worker')
    finish.add_argument('run_dir', type=Path)
    finish.add_argument('worker', type=int)
    finish.add_argument('--outcome', choices=FINISH_OUTCOMES, required=True)
    finish.add_argument('--findings', type=_count)
    finish.add_argument('--accepted', type=_count)
    finish.add_argument('--rejected', type=_count)
    close = commands.add_parser('close', parents=[home], help='Write the missing records and delete the run directory')
    close.add_argument('run_dir', type=Path)
    close.add_argument('--abandon', action='store_true', help='Finish the unfinished workers as abandoned')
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

    if args.command in ('init', 'start', 'finish', 'close'):
        records = records_path(args.home or Path.home())
        try:
            if args.command == 'init':
                code, text = init_run(args.run_dir, args.session_model, args.orca_run, read_pools(), args.allow_unknown)
            elif args.command == 'start':
                code, text = start_run(args.run_dir, args.role, args.session_model, read_pools(), args.task,
                                       args.round_number, args.allow_unknown)
            elif args.command == 'finish':
                code, text = finish_run(args.run_dir, args.worker, args.outcome, read_pools(), records,
                                        (args.findings, args.accepted, args.rejected))
            else:
                code, text = close_run(args.run_dir, args.abandon, read_pools(), records)
        except (RunError, OSError) as error:
            print(error, file=sys.stderr)
            return 1
        print(text)
        return code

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
