"""Link the agent-team skill into Claude Code and the shared rules into Antigravity."""

from __future__ import annotations

import argparse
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
        (home / '.gemini' / 'config' / 'plugins' / 'agent-rangers', REPO / 'agy-plugin'),
    ]


def backup_root(home: Path) -> Path:
    # Backups stay outside the skills and plugins folders, because a copy left there
    # would still load as a second skill or plugin with the same name.
    return home / '.local' / 'state' / 'agent-rangers' / 'backups'


def _points_to(link: Path, source: Path) -> bool:
    return link.is_symlink() and link.resolve() == source.resolve()


def _check_parents(home: Path) -> None:
    """Fail before any change when a link's parent path cannot be a directory."""
    for link, _ in links(home):
        for parent in [link.parent, *link.parent.parents]:
            if parent.exists() and not parent.is_dir():
                raise ValueError(f'Cannot create {link}: {parent} exists and is not a directory')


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
    return actions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--uninstall', action='store_true', help='Remove the links that point to this repository')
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
