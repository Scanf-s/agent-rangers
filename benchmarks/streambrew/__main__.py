"""Prepare the snapshot, request model output, inspect changes, and verify them."""

import argparse
from io import BytesIO
import json
from pathlib import Path
import shutil
import subprocess
import tarfile

from workbench.server import LocalServer

from .cases import PIPELINE, WAITER, make_cases, move_eos_check_before_pull, seed_validation_regression
from .checks import build, check_buffered_eos, check_frame_limit, check_scope_exit, run, test_suite
from .inference import ask
from .patches import WRITABLE_FILES, inspect


SNAPSHOT = 'ef8896fd6df1b4e0528a0c6a27417549be834a1b'
EOS_TEST = Path(__file__).with_name('check_buffered_eos.cpp').resolve()


def prepare(work: Path, repo: Path, ref: str) -> None:
    if work.exists():
        raise ValueError(f'{work} already exists; choose a new --work directory for a fresh run')
    archive = subprocess.check_output(['git', '-C', str(repo), 'archive', '--format=tar', ref])
    commit = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', ref], text=True)
    base = work / 'base'
    base.mkdir(parents=True)
    with tarfile.open(fileobj=BytesIO(archive)) as snapshot:
        snapshot.extractall(base, filter='data')
    (work / 'commit.txt').write_text(commit)

    with (work / 'prepare.log').open('w') as log:
        run(['ffmpeg', '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i',
             'testsrc2=size=96x64:rate=30', '-frames:v', '60', '-c:v', 'libx264', '-pix_fmt',
             'yuv420p', str(base / 'media/sample3.mp4')], base, log)
        build(base, work / 'base-build', log)
        test_suite(base, work / 'base-build', log)

        broken = work / 'validation-regression'
        shutil.copytree(base, broken)
        seed_validation_regression(broken / PIPELINE)
        build(broken, work / 'regression-build', log)
        failure = run(['ctest', '--test-dir', str(work / 'regression-build'), '-R',
                       '^frame_pipeline_lifecycle$', '--output-on-failure'], broken, log, expected=(8,))
        if 'FramePipeline::run() can only be called once' not in failure.stdout:
            raise ValueError('The seeded regression failed for an unexpected reason')

    jobs = work / 'jobs'
    jobs.mkdir()
    for name, spec in make_cases(base, broken, failure.stdout).items():
        (jobs / f'{name}.json').write_text(json.dumps(spec, indent=2) + '\n')
    print(f'Prepared {commit.strip()} and verified the seeded failure in {work}')


def verify(work: Path, case: str, candidate: Path) -> None:
    if not candidate.is_dir():
        raise ValueError('Run inspect first to assemble a candidate and review its diff')
    directory = candidate.with_name(candidate.name + '-checks')
    directory.mkdir(exist_ok=True)
    log_path = directory / 'verify.log'
    with log_path.open('w') as log:
        if case == 'scope-exit-test':
            check_scope_exit(candidate, directory, log)
        else:
            build(candidate, directory, log)
            test_suite(candidate, directory, log)
            if case.startswith('frame-limit'):
                fixture = work / 'base-build/pipeline-options-fixture.avi'
                check_frame_limit(candidate, directory / 'main', fixture, log)
    print(f'PASS: {case} ({log_path})')


def verify_review(work: Path) -> None:
    base = work / 'base'
    mutant = work / 'eos-regression'
    shutil.copytree(base, mutant)
    path = mutant / WAITER
    path.write_text(move_eos_check_before_pull(path.read_text()))
    log_path = work / 'eos-review.log'
    with log_path.open('w') as log:
        build(mutant, work / 'eos-build', log)
        test_suite(mutant, work / 'eos-build', log)
        check_buffered_eos(base, work / 'base-build', EOS_TEST, 5, log)
        check_buffered_eos(mutant, work / 'eos-build', EOS_TEST, 0, log)
    print(f'PASS: reproduced the lost buffered frames ({log_path})')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, default=Path('.local/streambrew'))
    commands = parser.add_subparsers(dest='command', required=True)

    setup = commands.add_parser('prepare')
    setup.add_argument('--repo', required=True, type=Path)
    setup.add_argument('--ref', default=SNAPSHOT)

    request = commands.add_parser('ask')
    request.add_argument('case', choices=('diagnosis', 'scope-exit-test', 'validation-fix',
                                          'frame-limit', 'frame-limit-parser', 'frame-limit-main',
                                          'api-docs', 'eos-review'))
    request.add_argument('--port', type=int, default=8080)
    request.add_argument('--model', default='qwen4')
    request.add_argument('--feedback', type=Path, help='Verification errors to include in a new request')

    for name in ('inspect', 'verify'):
        command = commands.add_parser(name)
        command.add_argument('case', choices=tuple(WRITABLE_FILES))
        command.add_argument('--candidate', required=True, type=Path)
        if name == 'inspect':
            command.add_argument('responses', nargs='+', type=Path)
    commands.add_parser('verify-review')
    args = parser.parse_args()
    work = args.work.resolve()

    try:
        if args.command == 'prepare':
            prepare(work, args.repo.resolve(), args.ref)
        elif args.command == 'ask':
            spec = json.loads((work / 'jobs' / f'{args.case}.json').read_text())
            feedback = args.feedback.read_text() if args.feedback else None
            exchanges = ask(LocalServer(args.port, args.model), work / 'base', spec, feedback)
            print(json.dumps({'exchanges': exchanges}, indent=2, ensure_ascii=False))
        elif args.command == 'inspect':
            source = 'validation-regression' if args.case == 'validation-fix' else 'base'
            print(inspect(args.case, args.responses, work / source, args.candidate.resolve()), end='')
        elif args.command == 'verify':
            verify(work, args.case, args.candidate.resolve())
        else:
            verify_review(work)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        parser.exit(1, f'{error}\n')


if __name__ == '__main__':
    main()
