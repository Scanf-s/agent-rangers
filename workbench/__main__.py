import argparse
from pathlib import Path
import subprocess

from .opencode import format_install_summary, install_opencode, launch_red_lead, uninstall_opencode


def main() -> None:
    parser = argparse.ArgumentParser(description='Install and launch Agent Rangers for OpenCode.')
    commands = parser.add_subparsers(dest='command', required=True)

    oc_install = commands.add_parser(
        'install-opencode',
        help='Install Agent Rangers into global OpenCode config (~/.config/opencode)',
    )
    oc_install.add_argument(
        '--mode',
        choices=('local', 'hybrid'),
        default='local',
        help='Ranger squad to install: local (2 Rangers) or hybrid (9 Rangers)',
    )
    oc_install.add_argument(
        '--target',
        type=Path,
        help='OpenCode config directory (default: ~/.config/opencode)',
    )
    oc_install.add_argument('--context', type=int, default=16384,
                            help='Local qwen4 context limit written to opencode.json (default: 16384)')
    oc_install.add_argument('--copy', action='store_true',
                            help='Copy agent Markdown files instead of creating symlinks')
    oc_install.add_argument('--set-default', action='store_true',
                            help='Update default_agent even when opencode.json already exists '
                                 '(hybrid mode also hides the built-in build and plan agents)')
    oc_install.add_argument('--force', action='store_true',
                            help='Overwrite or remove non-symlink agent files with matching Ranger names')
    oc_install.add_argument('--dry-run', action='store_true',
                            help='Print planned changes without modifying files')
    oc_install.add_argument('--uninstall', action='store_true',
                            help='Remove managed Agent Rangers and provider.local-llama from target')

    red = commands.add_parser('red-lead', help='Open Red with Claude or the connected OpenAI fallback')
    red.add_argument('--project', type=Path, default=Path.cwd(), help='Project directory to open')
    red.add_argument('--dry-run', action='store_true', help='Show the selected model without starting a session')

    oc_install.add_argument('--port', type=int, default=8080)
    oc_install.add_argument('--model', default='qwen4')
    args = parser.parse_args()

    try:
        if args.command == 'install-opencode':
            if args.uninstall:
                result = uninstall_opencode(
                    target=args.target,
                    force=args.force,
                    dry_run=args.dry_run,
                )
            else:
                result = install_opencode(
                    mode=args.mode,
                    target=args.target,
                    port=args.port,
                    model=args.model,
                    context=args.context,
                    copy=args.copy,
                    set_default=args.set_default,
                    force=args.force,
                    dry_run=args.dry_run,
                )
            print(format_install_summary(result))
        else:
            launch_red_lead(args.project, dry_run=args.dry_run)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
