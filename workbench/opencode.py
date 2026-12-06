"""Install or uninstall Agent Rangers into a global OpenCode config directory."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import NamedTemporaryFile


REPO_ROOT = Path(__file__).resolve().parent.parent
LOCAL_AGENTS_DIR = REPO_ROOT / 'examples' / 'local-opencode' / '.opencode' / 'agents'
HYBRID_AGENTS_DIR = REPO_ROOT / 'examples' / 'hybrid-opencode' / '.opencode' / 'agents'

# Ordered by preference: Claude through the Claude Agent integration or an
# Anthropic API key, then the newest connected OpenAI Sol model.
RED_MODELS = (
    ('claude-agent/opus', 'xhigh'),
    ('anthropic/claude-opus-5-5', 'xhigh'),
    ('openai/gpt-6.2-sol', 'xhigh'),
    ('openai/gpt-6.1-sol', 'xhigh'),
)

# Hiding the built-in primary agents leaves red-lead as the only agent in the
# Shift+Tab cycle. Hidden agents can still be selected by ID.
HIDDEN_BUILTINS = ('build', 'plan')

# Records the `hidden` values that existed before the installer changed them,
# so cleanup restores only what the installer owns. OpenCode ignores this file.
STATE_FILE = '.agent-rangers.json'

SESSION_ID = re.compile(r'ses_[0-9A-Za-z]+')

MODE_SOURCES = {
    'local': (LOCAL_AGENTS_DIR, 'yellow-coder'),
    'hybrid': (HYBRID_AGENTS_DIR, 'red-lead'),
}

# Rangers that each mode installs with a primary-capable `mode`. A managed
# default outside this set does not work after a mode switch.
MODE_PRIMARY_AGENTS = {
    'local': frozenset({'yellow-coder', 'silver-scout'}),
    'hybrid': frozenset({'red-lead'}),
}

MANAGED_AGENTS = frozenset({
    'red-lead.md',
    'blue-coder.md',
    'yellow-coder.md',
    'silver-scout.md',
    'cyan-scout.md',
    'pink-ui.md',
    'green-arch.md',
    'black-review.md',
    'white-final.md',
})
MANAGED_AGENT_IDS = frozenset(name.removesuffix('.md') for name in MANAGED_AGENTS)

JSON_STRING = r'"(?:\\.|[^"\\])*"'
JSONC_COMMENTS = re.compile(rf'{JSON_STRING}|//[^\r\n]*|/\*[\s\S]*?\*/')
JSONC_TRAILING_COMMAS = re.compile(rf'{JSON_STRING}|,(?=\s*[}}\]])')


def _find_opencode() -> str:
    executable = shutil.which('opencode')
    if executable is not None:
        return executable
    installed = Path.home() / '.opencode' / 'bin' / 'opencode'
    if not installed.is_file():
        raise ValueError('OpenCode executable not found on PATH or in ~/.opencode/bin')
    return str(installed)


def _run_opencode(executable: str, args: list[str], project: Path, action: str) -> str:
    try:
        result = subprocess.run([executable, *args], cwd=project, text=True,
                                capture_output=True, check=True, timeout=30)
    except subprocess.TimeoutExpired as error:
        raise ValueError(f'OpenCode did not {action} within 30 seconds') from error
    except subprocess.CalledProcessError as error:
        detail = (error.stderr or error.stdout or '').strip()
        raise ValueError(f'OpenCode could not {action}: {detail}') from error
    return result.stdout


def _api_data(output: str, operation: str):
    try:
        return json.loads(output)['data']
    except (json.JSONDecodeError, KeyError, TypeError) as error:
        raise ValueError(f'Unexpected response from `opencode api {operation}`: {output.strip()[:200]}') from error


def _select_red_model(catalog: list) -> tuple[str, str] | None:
    variants: dict[str, set] = {}
    for item in catalog:
        if not isinstance(item, dict) or item.get('enabled') is False:
            continue
        names = item.get('variants') or []
        variants[f"{item.get('providerID')}/{item.get('id')}"] = {
            entry.get('id') if isinstance(entry, dict) else entry for entry in names
        }
    return next(((model, variant) for model, variant in RED_MODELS
                 if variant in variants.get(model, ())), None)


def launch_red_lead(project: Path, *, dry_run: bool = False) -> None:
    project = project.expanduser().resolve()
    executable = _find_opencode()

    # Model availability is scoped to a project location, so ask for the
    # catalog of the target project. It also lists each model's variants.
    output = _run_opencode(executable, ['api', 'model.list', '--param', f'location[directory]={project}'],
                           project, 'list models')
    catalog = _api_data(output, 'model.list')
    if not isinstance(catalog, list):
        raise ValueError(f'Unexpected model list from `opencode api model.list`: {output.strip()[:200]}')
    choice = _select_red_model(catalog)
    if choice is None:
        candidates = ', '.join(f'{model}#{variant}' for model, variant in RED_MODELS)
        raise ValueError(
            f'No Red model is available for {project}. Red needs one of: {candidates}. '
            'Connect Claude Agent, Anthropic, or OpenAI with `opencode auth login`.'
        )
    model, variant = choice

    print(f'red-lead: {model}#{variant}', flush=True)
    if dry_run:
        return

    # The OpenCode 2 TUI has no --agent or --model flags, so create the session
    # through the server API and open it by ID.
    provider_id, model_id = model.split('/', 1)
    request = {
        'agent': 'red-lead',
        'model': {'providerID': provider_id, 'id': model_id, 'variant': variant},
        'location': {'directory': str(project)},
    }
    output = _run_opencode(executable, ['api', 'session.create', '--data', json.dumps(request)],
                           project, 'create a Red session')
    session = _api_data(output, 'session.create')
    session_id = session.get('id') if isinstance(session, dict) else None
    if not isinstance(session_id, str) or not SESSION_ID.fullmatch(session_id):
        raise ValueError(f'Unexpected session ID from `opencode api session.create`: {session_id!r}')

    os.execv(executable, [executable, '--session', session_id, str(project)])


def build_local_provider(port: int, model: str, context: int) -> dict:
    output_limit = min(4096, max(1024, context // 4))
    return {
        'npm': '@ai-sdk/openai-compatible',
        'name': 'Local llama.cpp (Qwen4)',
        'options': {
            'baseURL': f'http://127.0.0.1:{port}/v1',
            'apiKey': 'local',
        },
        'models': {
            model: {
                'name': 'Qwen4-35B-A3B Q4_K_M (Local)',
                'limit': {
                    'context': context,
                    'output': output_limit,
                },
            }
        },
    }


def _config_path(target: Path) -> Path:
    jsonc_path = target / 'opencode.jsonc'
    return jsonc_path if jsonc_path.exists() else target / 'opencode.json'


def _config_dir(target: Path | None) -> Path:
    config_root = Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config')
    return (target or config_root / 'opencode').expanduser().resolve()


def _load_config(path: Path) -> tuple[dict, bool]:
    if not path.exists():
        return {'$schema': 'https://opencode.ai/config.json'}, True
    source = path.read_text(encoding='utf-8')
    if path.suffix == '.jsonc':
        source = JSONC_COMMENTS.sub(lambda match: match[0] if match[0].startswith('"') else ' ', source)
        source = JSONC_TRAILING_COMMAS.sub(lambda match: match[0] if match[0].startswith('"') else '', source)
    try:
        data = json.loads(source)
    except json.JSONDecodeError as error:
        raise ValueError(f'Could not parse {path}: {error}') from error
    if not isinstance(data, dict):
        raise ValueError(f'Expected a JSON object in {path}')
    return data, False


def _write_config(path: Path, config: dict) -> str | None:
    backup = None
    if path.suffix == '.jsonc' and path.is_file():
        source = path.read_text(encoding='utf-8')
        try:
            json.loads(source)
        except json.JSONDecodeError:
            with NamedTemporaryFile(dir=path.parent, prefix=path.name + '.', suffix='.bak', delete=False) as file:
                file.write(source.encode('utf-8'))
                backup = file.name
    path.write_text(json.dumps(config, indent=2) + '\n', encoding='utf-8')
    return backup


def _load_state(target_dir: Path) -> dict:
    path = target_dir / STATE_FILE
    if not path.is_file():
        return {}
    try:
        state = json.loads(path.read_text(encoding='utf-8'))
    except json.JSONDecodeError as error:
        raise ValueError(f'Could not parse {path}: {error}') from error
    if not isinstance(state, dict):
        raise ValueError(f'Expected a JSON object in {path}')
    return state


def _write_state(target_dir: Path, state: dict) -> None:
    path = target_dir / STATE_FILE
    if state:
        path.write_text(json.dumps(state, indent=2) + '\n', encoding='utf-8')
    elif path.exists():
        path.unlink()


def _hide_builtins(config: dict, state: dict, config_path: Path) -> None:
    # OpenCode 2 reads both the V1 `agent` map and the V2 `agents` map. Reuse
    # the V2 map when present so a V2 value does not override this change.
    key = 'agents' if 'agents' in config else 'agent'
    agents = config.setdefault(key, {})
    if not isinstance(agents, dict):
        raise ValueError(f'Expected "{key}" to be an object in {config_path}')
    for name in HIDDEN_BUILTINS:
        entry = agents.get(name)
        if entry is not None and not isinstance(entry, dict):
            raise ValueError(f'Expected "{key}.{name}" to be an object in {config_path}')

    record = state.setdefault('hidden_builtins', {})
    for name in HIDDEN_BUILTINS:
        entry = agents.setdefault(name, {})
        if entry.get('hidden') is True:
            continue
        # A null `hidden` in the record means that the key did not exist.
        record[name] = {'key': key, 'hidden': entry.get('hidden')}
        entry['hidden'] = True
    if not record:
        del state['hidden_builtins']


def _restore_builtins(config: dict, record: dict) -> bool:
    """Undo `_hide_builtins` and remove each restored name from `record`."""
    changed = False
    for name in [name for name in HIDDEN_BUILTINS if name in record]:
        saved = record[name]
        key = saved.get('key') if isinstance(saved, dict) else None
        agents = config.get(key) if key in ('agent', 'agents') else None
        entry = agents.get(name) if isinstance(agents, dict) else None
        # Keep the value if the user changed it after the install.
        if not isinstance(entry, dict) or entry.get('hidden') is not True:
            continue
        if saved.get('hidden') is None:
            del entry['hidden']
        else:
            entry['hidden'] = saved['hidden']
        if not entry:
            del agents[name]
        if not agents:
            del config[key]
        del record[name]
        changed = True
    return changed


def _hidden_builtins(config: dict) -> list[str]:
    agents = config.get('agents', config.get('agent'))
    if not isinstance(agents, dict):
        return []
    return [name for name in HIDDEN_BUILTINS
            if isinstance(agents.get(name), dict) and agents[name].get('hidden') is True]


def _is_local_model(selector) -> bool:
    # OpenCode accepts `provider/model` strings and expanded selector objects.
    if isinstance(selector, str):
        return selector.startswith('local-llama/')
    return isinstance(selector, dict) and selector.get('providerID') == 'local-llama'


def _is_repo_symlink(path: Path) -> bool:
    if not path.is_symlink():
        return False
    try:
        resolved = path.resolve()
    except OSError:
        return True
    return resolved.is_relative_to(REPO_ROOT)


def _remove_agent_entry(path: Path, *, force: bool, dry_run: bool) -> bool:
    if not path.exists() and not path.is_symlink():
        return False
    if not _is_repo_symlink(path) and not force:
        return False
    if not dry_run:
        path.unlink()
    return True


def install_opencode(
    *,
    mode: str = 'local',
    target: Path | None = None,
    port: int = 8080,
    model: str = 'qwen4',
    context: int = 16384,
    copy: bool = False,
    set_default: bool = False,
    force: bool = False,
    dry_run: bool = False,
) -> dict:
    if mode not in MODE_SOURCES:
        raise ValueError(f'Unsupported mode {mode!r}; choose from {", ".join(MODE_SOURCES)}')
    if context < 1024:
        raise ValueError('--context must be at least 1024')

    target_dir = _config_dir(target)
    source_dir, default_agent = MODE_SOURCES[mode]
    if not source_dir.is_dir():
        raise ValueError(f'Agent template directory not found: {source_dir}')

    source_files = sorted(source_dir.glob('*.md'))
    if not source_files:
        raise ValueError(f'No agent Markdown files found in {source_dir}')

    config_path = _config_path(target_dir)
    config, created = _load_config(config_path)
    config.setdefault('$schema', 'https://opencode.ai/config.json')

    providers = config.get('provider')
    if providers is None:
        providers = {}
        config['provider'] = providers
    elif not isinstance(providers, dict):
        raise ValueError(f'Expected "provider" to be an object in {config_path}')

    providers['local-llama'] = build_local_provider(port, model, context)

    state = _load_state(target_dir)
    current_default = config.get('default_agent')
    stale_default = current_default in MANAGED_AGENT_IDS and current_default not in MODE_PRIMARY_AGENTS[mode]
    if created or set_default or stale_default:
        config['default_agent'] = default_agent
        if mode == 'local':
            config['model'] = f'local-llama/{model}'
            _restore_builtins(config, state.pop('hidden_builtins', None) or {})
        else:
            # Agents without their own model, such as general and explore,
            # use the root model. Hybrid mode should not route them to Qwen4.
            if _is_local_model(config.get('model')):
                del config['model']
            _hide_builtins(config, state, config_path)

    agents_dir = target_dir / 'agents'
    selected_names = {item.name for item in source_files}
    installed: list[str] = []
    removed: list[str] = []

    # Check for conflicts before modifying anything on disk.
    for source in source_files:
        dest = agents_dir / source.name
        if (dest.exists() or dest.is_symlink()) and not _is_repo_symlink(dest) and not force:
            raise ValueError(
                f'Refusing to overwrite existing non-managed agent file: {dest} (pass --force to replace)'
            )

    backup = None
    if not dry_run:
        agents_dir.mkdir(parents=True, exist_ok=True)
        backup = _write_config(config_path, config)
        _write_state(target_dir, state)

    # Remove stale managed Ranger links from the other mode (e.g., hybrid -> local).
    for stale_name in sorted(MANAGED_AGENTS - selected_names):
        if _remove_agent_entry(agents_dir / stale_name, force=force, dry_run=dry_run):
            removed.append(stale_name)

    for source in source_files:
        dest = agents_dir / source.name
        if not dry_run:
            if dest.exists() or dest.is_symlink():
                dest.unlink()
            if copy:
                shutil.copy2(source, dest)
            else:
                dest.symlink_to(source)
        installed.append(source.name)

    return {
        'action': 'install',
        'mode': mode,
        'dry_run': dry_run,
        'target': str(target_dir),
        'config_path': str(config_path),
        'config_created': created,
        'config_backup': backup,
        'default_agent': config.get('default_agent'),
        'hidden_builtins': _hidden_builtins(config),
        'link_type': 'copy' if copy else 'symlink',
        'installed_agents': installed,
        'removed_stale_agents': removed,
    }


def uninstall_opencode(
    *,
    target: Path | None = None,
    force: bool = False,
    dry_run: bool = False,
) -> dict:
    target_dir = _config_dir(target)
    agents_dir = target_dir / 'agents'
    removed_agents: list[str] = []
    skipped_agents: list[str] = []

    config_path = _config_path(target_dir)
    backup = None
    provider_removed = False
    state = _load_state(target_dir)
    hidden_record = state.pop('hidden_builtins', None) or {}
    # Earlier installs may have written opencode.json next to opencode.jsonc,
    # so clean every config file in the directory. Each step runs on its own,
    # so the cleanup still works after the user removes the provider by hand.
    for path in (target_dir / 'opencode.jsonc', target_dir / 'opencode.json'):
        if not path.is_file():
            continue
        config, _ = _load_config(path)
        changed = False
        providers = config.get('provider')
        if isinstance(providers, dict) and 'local-llama' in providers:
            del providers['local-llama']
            if not providers:
                del config['provider']
            provider_removed = changed = True
        if config.get('default_agent') in MANAGED_AGENT_IDS:
            del config['default_agent']
            changed = True
        if _is_local_model(config.get('model')):
            del config['model']
            changed = True
        if _restore_builtins(config, hidden_record):
            changed = True
        if changed and not dry_run:
            backup = _write_config(path, config) or backup
    if not dry_run and target_dir.is_dir():
        _write_state(target_dir, state)

    if agents_dir.is_dir():
        for name in sorted(MANAGED_AGENTS):
            candidate = agents_dir / name
            if not candidate.exists() and not candidate.is_symlink():
                continue
            if _remove_agent_entry(candidate, force=force, dry_run=dry_run):
                removed_agents.append(name)
            else:
                skipped_agents.append(name)

    return {
        'action': 'uninstall',
        'dry_run': dry_run,
        'target': str(target_dir),
        'config_path': str(config_path),
        'config_backup': backup,
        'provider_removed': provider_removed,
        'removed_agents': removed_agents,
        'skipped_non_managed_agents': skipped_agents,
    }


def format_install_summary(result: dict) -> str:
    prefix = '[dry-run] ' if result['dry_run'] else ''
    if result['action'] == 'uninstall':
        lines = [
            f"{prefix}Removed Agent Rangers from {result['target']}",
            f"  Removed agents ({len(result['removed_agents'])}): {', '.join(result['removed_agents']) or 'none'}",
            f"  Removed provider.local-llama: {'yes' if result['provider_removed'] else 'no'}",
        ]
        if result['skipped_non_managed_agents']:
            lines.append(
                f"  Kept non-managed files (pass --force to remove): "
                f"{', '.join(result['skipped_non_managed_agents'])}"
            )
        if result['config_backup']:
            lines.append(f"  Original JSONC saved to {result['config_backup']}")
        return '\n'.join(lines)

    config_state = 'created' if result['config_created'] else 'updated (existing providers preserved)'
    lines = [
        f"{prefix}Installed Agent Rangers ({result['mode']} mode) into {result['target']}",
        f"  Config: {result['config_path']} ({config_state})",
        f"  Default agent: {result['default_agent'] or 'unchanged'}",
        f"  Hidden built-in agents: {', '.join(result['hidden_builtins']) or 'none'}",
        f"  Agents ({result['link_type']}, {len(result['installed_agents'])}): "
        f"{', '.join(result['installed_agents'])}",
    ]
    if result['removed_stale_agents']:
        lines.append(f"  Removed stale Rangers: {', '.join(result['removed_stale_agents'])}")
    if result['config_backup']:
        lines.append(f"  Original JSONC saved to {result['config_backup']}")
    return '\n'.join(lines)
