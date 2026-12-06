import argparse
import json
from pathlib import Path
import subprocess

from .assets import setup
from .bench import format_report, run_benchmark
from .context_check import context_check
from .opencode import format_install_summary, install_opencode, launch_red_lead, uninstall_opencode
from .server import LocalServer, launch


DEFAULT_ASSETS = Path('.local/assets')


def main() -> None:
    parser = argparse.ArgumentParser(description='Serve and check a local Qwen4 model.')
    commands = parser.add_subparsers(dest='command', required=True)

    install = commands.add_parser('setup', help='Download and verify the CUDA runtime and GGUF shards')
    install.add_argument('--assets', type=Path, default=DEFAULT_ASSETS)
    install.add_argument('--mtp', action='store_true', help='Also download the Q4_0 MTP draft GGUF')

    serve = commands.add_parser('serve', help='Start the loopback chat server')
    serve.add_argument('--assets', type=Path, default=DEFAULT_ASSETS)
    serve.add_argument('--context', type=int, default=16384)
    serve.add_argument('--gpu-layers', default='auto')
    serve.add_argument('--cpu-expert-layers', type=int,
                       help='Keep the first N layers of MoE experts on CPU (default: all)')
    serve.add_argument('--batch-size', type=int, default=256,
                       help='Maximum logical batch size in tokens (default: 256)')
    serve.add_argument('--microbatch-size', type=int, default=128,
                       help='Maximum physical batch size in tokens (default: 128)')
    serve.add_argument('--mtp', action='store_true', help='Enable Qwen4 multi-token prediction')

    check = commands.add_parser('context-check', help='Run a four-turn recall check')
    bench = commands.add_parser('bench', help='Measure tok/s, TTFT, VRAM, and tool calling')
    bench.add_argument('--runs', type=int, default=3, help='Number of timed runs (default: 3)')
    bench.add_argument('--warmup', type=int, default=1, help='Number of warmup runs (default: 1)')
    bench.add_argument('--max-tokens', type=int, default=256, help='Max tokens per run (default: 256)')
    bench.add_argument('--skip-tool-check', action='store_true',
                       help='Skip the OpenAI tool-calling smoke check')
    bench.add_argument('--json', action='store_true', dest='as_json',
                       help='Print raw JSON metrics instead of a formatted table')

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
                            help='Update default_agent even when opencode.json already exists')
    oc_install.add_argument('--force', action='store_true',
                            help='Overwrite or remove non-symlink agent files with matching Ranger names')
    oc_install.add_argument('--dry-run', action='store_true',
                            help='Print planned changes without modifying files')
    oc_install.add_argument('--uninstall', action='store_true',
                            help='Remove managed Agent Rangers and provider.local-llama from target')

    red = commands.add_parser('red-lead', help='Open Red with Claude or the connected OpenAI fallback')
    red.add_argument('--project', type=Path, default=Path.cwd(), help='Project directory to open')
    red.add_argument('--dry-run', action='store_true', help='Show the selected model without starting a session')

    for command in (serve, check, bench, oc_install):
        command.add_argument('--port', type=int, default=8080)
        command.add_argument('--model', default='qwen4')
    args = parser.parse_args()

    try:
        if args.command == 'setup':
            setup(args.assets.resolve(), mtp=args.mtp)
        elif args.command == 'serve':
            launch(args.assets.resolve(), args.context, args.port, args.gpu_layers, args.model,
                   cpu_expert_layers=args.cpu_expert_layers, batch_size=args.batch_size,
                   microbatch_size=args.microbatch_size, mtp=args.mtp)
        elif args.command == 'bench':
            report = run_benchmark(
                LocalServer(args.port, args.model),
                runs=args.runs,
                warmup=args.warmup,
                max_tokens=args.max_tokens,
                skip_tool_check=args.skip_tool_check,
            )
            print(json.dumps(report, indent=2) if args.as_json else format_report(report))
        elif args.command == 'install-opencode':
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
        elif args.command == 'red-lead':
            launch_red_lead(args.project, dry_run=args.dry_run)
        else:
            context_check(LocalServer(args.port, args.model))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
