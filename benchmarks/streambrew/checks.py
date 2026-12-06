"""Build and run verification commands after a candidate has been inspected."""

from pathlib import Path
import shlex
import shutil
import subprocess
from typing import TextIO

from .cases import SCOPE_TEST


def run(args: list[str], cwd: Path, log: TextIO, *, expected=(0,), timeout=90):
    result = subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, timeout=timeout)
    print(f'$ {shlex.join(args)}\nExit: {result.returncode}\n{result.stdout}{result.stderr}',
          file=log, flush=True)
    if result.returncode not in expected:
        detail = (result.stdout + result.stderr)[-2200:]
        raise ValueError(f'{args[0]} exited {result.returncode}; expected {expected}\n{detail}')
    return result


def build(repo: Path, directory: Path, log: TextIO) -> None:
    run(['cmake', '-S', str(repo), '-B', str(directory), '-DCMAKE_BUILD_TYPE=Debug'], repo, log)
    run(['cmake', '--build', str(directory), '-j4'], repo, log)


def test_suite(repo: Path, directory: Path, log: TextIO) -> None:
    result = run(['ctest', '--test-dir', str(directory), '--output-on-failure'], repo, log)
    if 'Skipped' in result.stdout or 'Did not run' in result.stdout:
        raise ValueError('Expected all three Streambrew tests to run; check the video fixture and decoder')


def check_scope_exit(repo: Path, scratch: Path, log: TextIO) -> None:
    header = (repo / 'src/utils/scope_exit.h').read_text()
    variants = {
        'original': header,
        'no-unwind': '#include <exception>\n' +
        header.replace('if (active_)', 'if (active_ && std::uncaught_exceptions() == 0)'),
        'ignore-release': header.replace('active_ = false;', ''),
        'double-cleanup': header.replace('action_();', 'action_();\n            action_();'),
    }

    for name, implementation in variants.items():
        directory = scratch / name
        include = directory / 'utils'
        include.mkdir(parents=True, exist_ok=True)
        (include / 'scope_exit.h').write_text(implementation)
        binary = directory / 'scope-exit-test'
        run(['c++', '-std=c++17', '-DNDEBUG', '-Wall', '-Wextra', '-Werror', '-I', str(directory),
             SCOPE_TEST, '-o', str(binary)], repo, log)
        expected = (0,) if name == 'original' else (1,)
        run([str(binary)], repo, log, expected=expected, timeout=10)


def check_frame_limit(repo: Path, executable: Path, fixture: Path, log: TextIO) -> None:
    invalid = [['--max-frames', value] for value in ('0', '-1', '+1', '1 ', '1p', '1' * 60)]
    invalid.extend([['--max-frames'], ['--max-frames', '2', '--max-frames', '3'],
                    ['--max-frames-extra', '3'], ['--max-frames=3'], ['--oops'], ['-q'],
                    ['--help', 'extra'], ['a', 'b']])
    for arguments in invalid:
        result = run([str(executable), *arguments], repo, log, expected=(2,), timeout=10)
        if not result.stderr.strip():
            raise ValueError(f'Missing stderr diagnostic for {arguments!r}')

    result = run([str(executable), '--help'], repo, log, timeout=10)
    if ('[--max-frames N] [--] [source]' not in result.stdout or '--source' in result.stdout
            or result.stderr):
        raise ValueError('Help must describe the supported option and positional source on stdout')

    shutil.copyfile(fixture, repo / '-fixture.avi')
    shutil.copyfile(fixture, repo / 'media/sample1.mp4')
    for arguments in ([], [str(fixture)], ['--', '-fixture.avi']):
        result = run([str(executable), *arguments], repo, log, timeout=15)
        if 'End of stream.' not in result.stdout or 'Frames delivered:' in result.stdout:
            raise ValueError(f'Original invocation changed for {arguments!r}')

    for limit, expected_count in ((1, 1), (3, 3), (999, 60)):
        result = run([str(executable), '--max-frames', str(limit), str(fixture)], repo, log, timeout=15)
        lines = [line for line in result.stdout.splitlines() if line.startswith('Frames delivered:')]
        if lines != [f'Frames delivered: {expected_count}']:
            raise ValueError(f'Expected one count of {expected_count} with a limit of {limit}; got {lines}')


def check_buffered_eos(repo: Path, directory: Path, source: Path, expected_frames: int,
                       log: TextIO) -> None:
    flags = run(['pkg-config', '--cflags', '--libs', 'gstreamer-1.0', 'gstreamer-app-1.0',
                 'gstreamer-video-1.0'], repo, log).stdout
    binary = directory / 'check_buffered_eos'
    run(['c++', '-std=c++17', '-Wall', '-Wextra', '-Werror', '-I', str(repo / 'src'),
         str(source), str(directory / 'libstreambrew.a'), *shlex.split(flags), '-pthread',
         '-o', str(binary)], repo, log)
    result = run([str(binary)], repo, log, expected=(0,) if expected_frames == 5 else (1,), timeout=10)
    if f'Delivered {expected_frames}/5 buffered frames after EOS' not in result.stdout:
        raise ValueError('The EOS regression did not produce the expected frame count')
