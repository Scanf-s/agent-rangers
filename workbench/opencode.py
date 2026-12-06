"""Install or uninstall Agent Rangers into a global OpenCode config directory."""

import json
from pathlib import Path
import shutil


REPO_ROOT = Path(__file__).resolve().parent.parent
LOCAL_AGENTS_DIR = REPO_ROOT / '.opencode' / 'agents'
HYBRID_AGENTS_DIR = REPO_ROOT / 'examples' / 'hybrid-opencode' / '.opencode' / 'agents'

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


def _load_config(target: Path) -> tuple[Path, dict, bool]:
    json_path = target / 'opencode.json'
    jsonc_path = target / 'opencode.jsonc'
    if not json_path.exists() and jsonc_path.exists():
        raise ValueError(
            f'Found {jsonc_path} (JSONC). Merge provider.local-llama manually or migrate to opencode.json.'
        )
    if not json_path.exists():
        return json_path, {'$schema': 'https://opencode.ai/config.json'}, True
    try:
        data = json.loads(json_path.read_text(encoding='utf-8'))
    except json.JSONDecodeError as error:
        raise ValueError(f'Could not parse {json_path}: {error}') from error
    if not isinstance(data, dict):
        raise ValueError(f'Expected a JSON object in {json_path}')
    return json_path, data, False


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

    target_dir = (target or (Path.home() / '.config' / 'opencode')).expanduser().resolve()
    source_dir, default_agent = MODE_SOURCES[mode]
    if not source_dir.is_dir():
        raise ValueError(f'Agent template directory not found: {source_dir}')

    source_files = sorted(source_dir.glob('*.md'))
    if not source_files:
        raise ValueError(f'No agent Markdown files found in {source_dir}')

    config_path, config, created = _load_config(target_dir)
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

    if not dry_run:
        agents_dir.mkdir(parents=True, exist_ok=True)
        config_path.write_text(json.dumps(config, indent=2) + '\n', encoding='utf-8')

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
    target_dir = (target or (Path.home() / '.config' / 'opencode')).expanduser().resolve()
    agents_dir = target_dir / 'agents'
    removed_agents: list[str] = []
    skipped_agents: list[str] = []

    if agents_dir.is_dir():
        for name in sorted(MANAGED_AGENTS):
            candidate = agents_dir / name
            if not candidate.exists() and not candidate.is_symlink():
                continue
            if _remove_agent_entry(candidate, force=force, dry_run=dry_run):
                removed_agents.append(name)
            else:
                skipped_agents.append(name)

    config_path = target_dir / 'opencode.json'
    provider_removed = False
    if config_path.is_file():
        _, config, _ = _load_config(target_dir)
        providers = config.get('provider')
        if isinstance(providers, dict) and 'local-llama' in providers:
            provider_removed = True
            if not dry_run:
                del providers['local-llama']
                if not providers:
                    del config['provider']
                if config.get('default_agent') in {name[:-3] for name in MANAGED_AGENTS}:
                    del config['default_agent']
                config_path.write_text(json.dumps(config, indent=2) + '\n', encoding='utf-8')

    return {
        'action': 'uninstall',
        'dry_run': dry_run,
        'target': str(target_dir),
        'config_path': str(config_path),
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
    return '\n'.join(lines)
