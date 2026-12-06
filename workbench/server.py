"""Launch llama-server and call its loopback API."""

import json
import os
from pathlib import Path
import time
from urllib.request import ProxyHandler, Request, build_opener

from .assets import CUDA_DIR, MODEL_FILE, RUNTIME_DIR, SHARDS


class LocalServer:
    def __init__(self, port: int, model: str):
        self.url = f'http://127.0.0.1:{port}'
        self.model = model
        self.opener = build_opener(ProxyHandler({}))

    def get(self, path: str) -> dict:
        with self.opener.open(self.url + path, timeout=10) as response:
            return json.load(response)

    def chat(self, messages: list[dict], max_tokens: int, **options) -> dict:
        payload = {'model': self.model, 'messages': messages, 'max_tokens': max_tokens,
                   'temperature': 0, 'seed': 42, **options}
        request = Request(self.url + '/v1/chat/completions', json.dumps(payload).encode(),
                          {'Content-Type': 'application/json'})
        start = time.monotonic()
        with self.opener.open(request, timeout=180) as response:
            result = json.load(response)
        return {'seconds': round(time.monotonic() - start, 3), 'response': result}


def launch(root: Path, context: int, port: int, gpu_layers: str, model: str, *,
           cpu_expert_layers: int | None = None) -> None:
    if cpu_expert_layers is not None and cpu_expert_layers < 0:
        raise ValueError('--cpu-expert-layers must be nonnegative')
    runtime = root / 'runtime' / RUNTIME_DIR
    cuda = root / 'runtime' / CUDA_DIR
    executable = runtime / 'llama-server'
    required = [executable, cuda / 'libcudart.so.12', *(root / shard.path for shard in SHARDS)]
    missing = [str(path) for path in required if not path.is_file()]
    if missing:
        raise ValueError('Missing assets. Run `python3 -m workbench setup` first.\n' + '\n'.join(missing))

    libraries = [str(cuda), str(runtime)]
    wsl = Path('/usr/lib/wsl/lib')
    if wsl.is_dir():
        libraries.append(str(wsl))
    if existing := os.environ.get('LD_LIBRARY_PATH'):
        libraries.append(existing)

    experts = ['--cpu-moe'] if cpu_expert_layers is None else ['--n-cpu-moe', str(cpu_expert_layers)]
    args = [str(executable), '-m', str(root / 'models' / MODEL_FILE),
            '--load-mode', 'mmap', '--lazy-mode', 'on', *experts, '-ngl', gpu_layers,
            '-c', str(context), '-np', '1', '-b', '256', '-ub', '128', '-t', '6', '-tb', '6',
            '-fa', 'auto', '--reasoning', 'off', '--host', '127.0.0.1', '--port', str(port),
            '--alias', model]
    os.execve(executable, args, {**os.environ, 'LD_LIBRARY_PATH': os.pathsep.join(libraries)})
