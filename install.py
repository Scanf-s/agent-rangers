"""Link the agent-team skill into Claude Code and register it in Antigravity."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent


def links(home: Path) -> list[tuple[Path, Path]]:
    """Return (link path, repository source) pairs."""
    return [
        (home / '.claude' / 'skills' / 'agent-team', REPO / 'skills' / 'agent-team'),
    ]


def agy_skills_file(home: Path) -> Path:
    # Antigravity skips a linked skill folder inside plugins/, but it reads each folder that this file lists.
    return home / '.gemini' / 'config' / 'skills.json'


def backup_root(home: Path) -> Path:
    # Backups stay outside the skills folder, because a copy left there
    # would still load as a second skill with the same name.
    return home / '.local' / 'state' / 'agent-rangers' / 'backups'


def _points_to(link: Path, source: Path) -> bool:
    return link.is_symlink() and link.resolve() == source.resolve()


def _check_parents(home: Path) -> None:
    """Fail before any change when a link's parent path cannot be a directory."""
    for path in [link for link, _ in links(home)] + [agy_skills_file(home)]:
        for parent in [path.parent, *path.parent.parents]:
            if parent.exists() and not parent.is_dir():
                raise ValueError(f'Cannot create {path}: {parent} exists and is not a directory')


def _read_agy_skills(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except ValueError as error:
        raise ValueError(f'Cannot read {path}: {error}') from error
    if not isinstance(data, dict) or not isinstance(data.get('entries', []), list):
        raise ValueError(f'Cannot read {path}: expected an object with an "entries" list')
    return data


def _write_agy_skills(path: Path, data: dict) -> None:
    path = path.resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, prefix='.skills.')
    try:
        with os.fdopen(handle, 'w', encoding='utf-8') as file:
            file.write(json.dumps(data, indent=2, ensure_ascii=False) + '\n')
        os.replace(temporary, path)
    except OSError:
        os.unlink(temporary)
        raise


def _set_agy_entry(home: Path, *, present: bool, dry_run: bool) -> list[str]:
    """Add or remove this repository's skills folder, and keep every other entry."""
    path = agy_skills_file(home)
    data = _read_agy_skills(path)
    entries = data.get('entries', [])
    entry = {'path': str(REPO / 'skills')}
    if (entry in entries) == present:
        return [f'unchanged  {path}'] if present else []
    data['entries'] = entries + [entry] if present else [item for item in entries if item != entry]
    if not dry_run:
        _write_agy_skills(path, data)
    return [f'{"register  " if present else "unregister"} {entry["path"]} in {path}']


def _rollback(created: list[tuple[Path, Path]], moved: list[tuple[Path, Path]]) -> None:
    """Remove the links that this run created, then put the moved entries back."""
    for link, source in created:
        # Another process may have replaced the link, and its entry must stay.
        if _points_to(link, source):
            link.unlink()
    for link, backup in moved:
        # When something else now uses the path, the backup stays in the backup folder.
        if not (link.exists() or link.is_symlink()):
            shutil.move(str(backup), str(link))


def install(home: Path, *, dry_run: bool = False) -> list[str]:
    _check_parents(home)
    _read_agy_skills(agy_skills_file(home))
    backup_dir = None
    actions = []
    created: list[tuple[Path, Path]] = []
    moved: list[tuple[Path, Path]] = []
    try:
        for link, source in links(home):
            if _points_to(link, source):
                actions.append(f'unchanged  {link}')
                continue
            backup = None
            if link.exists() or link.is_symlink():
                if dry_run:
                    actions.append(f'backup     {link} -> {backup_root(home)}/<time>/{link.name}')
                else:
                    if backup_dir is None:
                        backup_root(home).mkdir(parents=True, exist_ok=True)
                        backup_dir = Path(tempfile.mkdtemp(prefix=time.strftime('%Y%m%d-%H%M%S-'),
                                                           dir=backup_root(home)))
                    backup = backup_dir / link.name
                    shutil.move(str(link), str(backup))
                    moved.append((link, backup))
                    actions.append(f'backup     {link} -> {backup}')
            actions.append(f'link       {link} -> {source}')
            if not dry_run:
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(source, target_is_directory=True)
                created.append((link, source))
        actions += _set_agy_entry(home, present=True, dry_run=dry_run)
    except OSError:
        _rollback(created, moved)
        raise
    return actions


def uninstall(home: Path, *, dry_run: bool = False) -> list[str]:
    actions = []
    for link, source in links(home):
        if _points_to(link, source):
            actions.append(f'remove     {link}')
            if not dry_run:
                link.unlink()
        elif link.exists() or link.is_symlink():
            actions.append(f'keep       {link} (not a link to this repository)')
    return actions + _set_agy_entry(home, present=False, dry_run=dry_run)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--uninstall', action='store_true', help='Remove the link and the Antigravity entry of this repository')
    parser.add_argument('--dry-run', action='store_true', help='Print the actions without changing files')
    parser.add_argument('--home', type=Path, default=Path.home(), help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    try:
        actions = (uninstall if args.uninstall else install)(args.home, dry_run=args.dry_run)
    except (OSError, ValueError) as error:
        print(f'Install failed: {error}', file=sys.stderr)
        return 1
    prefix = '[dry-run] ' if args.dry_run else ''
    for action in actions:
        print(prefix + action)
    return 0


if __name__ == '__main__':
    sys.exit(main())
