"""Prompts and controlled regressions for the pinned Streambrew snapshot."""

from difflib import unified_diff
from pathlib import Path


PIPELINE = 'src/pipeline/frame_pipeline.cpp'
HEADER = 'src/pipeline/frame_pipeline.h'
OPTIONS = 'src/pipeline/run_options.h'
WAITER = 'src/pipeline/frame_waiter.cpp'
SCOPE_TEST = 'tests/scope_exit_test.cpp'
MAIN = 'src/main.cpp'
PARSER = 'src/cli/demo_args.h'
EDIT_FORMAT = ('Return a JSON object with an edits array. Each edit has path, old, and new strings. '
               'For an existing file, old is a unique exact substring. For a new file, old is empty.')
CLI_INTERFACE = ('namespace cli { struct DemoArgs { std::string source = "media/sample1.mp4"; '
                 'std::optional<std::size_t> max_frames; bool help = false; }; '
                 'inline bool parse_demo_args(int argc, char* argv[], DemoArgs& args, std::string& error); }')
FILE_FORMAT = 'Return only JSON with a content string containing the complete C++ file.'


def replace_once(text: str, old: str, new: str) -> str:
    if not old or text.count(old) != 1:
        raise ValueError(f'Expected one exact match for {old[:120]!r}')
    return text.replace(old, new, 1)


def seed_validation_regression(path: Path) -> None:
    text = replace_once(path.read_text(), '    validate_run_options(options);\n\n', '')
    marker = '    // define stop lambda function'
    path.write_text(replace_once(text, marker, '    validate_run_options(options);\n\n' + marker))


def move_eos_check_before_pull(text: str) -> str:
    eos_check = ('        if (state.eos_received) {\n'
                 '            state.result = RunResult::EndOfStream;\n'
                 '            return {};\n'
                 '        }\n')
    marker = '        const auto revision = state.frame_revision;\n'
    return replace_once(replace_once(text, eos_check, ''), marker, eos_check + marker)


def source(root: Path, name: str) -> str:
    return f'--- {name} ---\n{(root / name).read_text()}'


def job(prompt: str, max_tokens: int, **options) -> dict:
    return {'messages': [{'role': 'user', 'content': prompt}], 'max_tokens': max_tokens, **options}


def make_cases(base: Path, broken: Path, failure: str) -> dict:
    contract = source(base, HEADER)
    regression = source(broken, PIPELINE)
    evidence = f'CTest output:\n{failure}\n\n{regression}\n{contract}'
    waiter = (base / WAITER).read_text()
    diff = ''.join(unified_diff(waiter.splitlines(keepends=True),
                                move_eos_check_before_pull(waiter).splitlines(keepends=True),
                                fromfile=f'a/{WAITER}', tofile=f'b/{WAITER}'))
    return {
        'diagnosis': job('Diagnose this CTest failure in three brief bullets: observed failure, '
                         'code-level cause, and the smallest fix.\n\n' + evidence, 400),
        'scope-exit-test': job(
            f'Write {SCOPE_TEST} as a standalone C++17 test. Include "utils/scope_exit.h". '
            'Check exactly-once cleanup at normal exit and during unwinding, and that release suppresses '
            'cleanup. Use a counter and return 1 for a failed check, including with NDEBUG. '
            'Keep it under 45 lines. ' + FILE_FORMAT + '\n\n' + source(base, 'src/utils/scope_exit.h'),
            650, json=True),
        'validation-fix': job(
            f'Fix the regression, editing only {PIPELINE}. Invalid options and callbacks must leave a '
            'fresh pipeline ready for a valid run. Preserve the atomic gate and cleanup. ' +
            EDIT_FORMAT + '\n\n' + evidence, 650, json=True),
        'frame-limit': job(
            'Implement `main [--max-frames N] [--] [source]` and standalone `main --help`. Put '
            f'parsing in {PARSER} and connect it in {MAIN}. ' + EDIT_FORMAT + '\n' +
            'N must be a positive plain decimal integer fitting size_t. Reject missing/invalid counts, '
            'duplicate/unknown flags, mixed --help and extra sources with a stderr diagnostic and exit 2 '
            'before opening video. Preserve existing defaults and accept a leading dash in a path after --. '
            'Stop on precisely the requested frame from the callback, using request_stop(). After a '
            'successful capped run print `Frames delivered: N` with the actual count. Earlier EOS is valid. '
            'Preserve the worker thread and error handling.\n\n' + source(base, MAIN), 1600, json=True),
        'frame-limit-parser': job(
            f'Write only the C++17 header {PARSER} with this exact interface: {CLI_INTERFACE}\n'
            'Accept `main [--max-frames N] [--] [source]` or standalone `main --help`. Validate that N '
            'is a positive decimal integer fitting size_t, reject duplicate flags, unknown flags, and '
            'extra arguments. Only the exact separate `--max-frames N` syntax is supported. A path '
            'after -- can start with a dash. Preserve the default source. Fill error on failure. '
            'Use no I/O or process exits in this header. ' + FILE_FORMAT, 900, json=True),
        'frame-limit-main': job(
            f'Write only {MAIN} using cli/demo_args.h and this interface: {CLI_INTERFACE}\n'
            'On parse failure print the error to stderr and return 2. For help print the usage '
            '`main [--max-frames N] [--] [source]` and return 0. Construct the pipeline in the try block '
            'before defining the callback so it can capture it by reference. With a cap, request_stop '
            'on precisely that frame and print `Frames delivered: N` with the actual count on success. '
            'Count delivered frames with size_t separately from FPS. Preserve the worker and error handling. '
            + FILE_FORMAT + '\n\n' + source(base, MAIN), 850, json=True),
        'api-docs': job(
            f'Read {HEADER} lines 36–50 and {OPTIONS} lines 30–42. After both reads, write six short '
            'bullets with source citations about the one-shot run contract, invalid options, frame lifetime, '
            'exact stop method, stop semantics, both timeouts, and handler thread and exceptions.',
            650, tools=True),
        'eos-review': job(
            'Review this patch. Trace delivery when EOS arrives with queued frames and suggest one focused '
            'regression test. Keep the review under 140 words.\n\n' + diff + '\n\n' +
            waiter[waiter.index('gst::SamplePtr PipelineObserver::next_frame()'):], 420),
    }
