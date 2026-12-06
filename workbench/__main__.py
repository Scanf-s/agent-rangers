import argparse
from pathlib import Path
import subprocess

from .assets import setup
from .context_check import context_check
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
    for command in (serve, check):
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
        else:
            context_check(LocalServer(args.port, args.model))
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
