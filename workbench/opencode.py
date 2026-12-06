"""Install or uninstall Agent Rangers into a global OpenCode config directory."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import NamedTemporaryFile


REPO_ROOT = Path(__file__).resolve().parent.parent
LOCAL_AGENTS_DIR = REPO_ROOT / '.opencode' / 'agents'
HYBRID_AGENTS_DIR = REPO_ROOT / 'examples' / 'hybrid-opencode' / '.opencode' / 'agents'

RED_MODELS = (
    'anthropic/claude-opus-5-5',
    'openai/gpt-6.2-sol',
    'openai/gpt-6.1-sol',
)

MODE_SOURCES = {
    'local': (LOCAL_AGENTS_DIR, 'yellow-coder'),
    'hybrid': (HYBRID_AGENTS_DIR, 'red-lead'),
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

JSON_STRING = r'"(?:\\.|[^"\\])*"'
JSONC_COMMENTS = re.compile(rf'{JSON_STRING}|//[^\r\n]*|/\*[\s\S]*?\*/')
JSONC_TRAILING_COMMAS = re.compile(rf'{JSON_STRING}|,(?=\s*[}}\]])')


def launch_red_lead(project: Path, *, dry_run: bool = False) -> None:
    project = project.expanduser().resolve()
    executable = shutil.which('opencode')
    if executable is None:
        installed = Path.home() / '.opencode' / 'bin' / 'opencode'
        if not installed.is_file():
            raise ValueError('OpenCode executable not found on PATH or in ~/.opencode/bin')
        executable = str(installed)

    try:
        catalog = subprocess.run([executable, 'models'], cwd=project, text=True,
                                 capture_output=True, check=True, timeout=30)
    except subprocess.TimeoutExpired as error:
        raise ValueError('OpenCode did not list models within 30 seconds') from error
    except subprocess.CalledProcessError as error:
        raise ValueError('Could not list models for this project. Check `opencode models`.') from error

    available = set(catalog.stdout.split())
    model = next((candidate for candidate in RED_MODELS if candidate in available), None)
    if model is None:
        raise ValueError('No Red model is available. Connect Anthropic or OpenAI in OpenCode with /connect.')

    print(f'red-lead: {model}', flush=True)
    if not dry_run:
        os.execv(executable, [executable, '--agent', 'red-lead', '--model', model, str(project)])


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

    if created or set_default:
        config['default_agent'] = default_agent
        if mode == 'local':
            config['model'] = f'local-llama/{model}'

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
    if config_path.is_file():
        config, _ = _load_config(config_path)
        providers = config.get('provider') or {}
        legacy_path = target_dir / 'opencode.json'
        if config_path != legacy_path and 'local-llama' not in providers and legacy_path.is_file():
            config_path = legacy_path
            config, _ = _load_config(config_path)
            providers = config.get('provider')
        if isinstance(providers, dict) and 'local-llama' in providers:
            provider_removed = True
            if not dry_run:
                del providers['local-llama']
                if not providers:
                    del config['provider']
                if config.get('default_agent') in {name[:-3] for name in MANAGED_AGENTS}:
                    del config['default_agent']
                backup = _write_config(config_path, config)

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
        f"  Agents ({result['link_type']}, {len(result['installed_agents'])}): "
        f"{', '.join(result['installed_agents'])}",
    ]
    if result['removed_stale_agents']:
        lines.append(f"  Removed stale Rangers: {', '.join(result['removed_stale_agents'])}")
    if result['config_backup']:
        lines.append(f"  Original JSONC saved to {result['config_backup']}")
    return '\n'.join(lines)
