"""Apply bounded edits in an isolated copy, with a diff for human inspection."""

from difflib import unified_diff
import json
from pathlib import Path
import shutil

from .cases import MAIN, PARSER, PIPELINE, SCOPE_TEST, replace_once


WRITABLE_FILES = {
    'scope-exit-test': (SCOPE_TEST,),
    'validation-fix': (PIPELINE,),
    'frame-limit': (MAIN, PARSER),
    'frame-limit-split': (MAIN, PARSER),
}


def content(path: Path) -> dict:
    record = json.loads(path.read_text())
    choice = record['exchanges'][-1]['response']['choices'][0]
    if choice['finish_reason'] != 'stop':
        raise ValueError(f'{path} did not contain a complete answer: {choice["finish_reason"]}')
    return json.loads(choice['message']['content'])


def read_edits(case: str, responses: list[Path], source: Path) -> list[dict]:
    if case == 'frame-limit-split':
        if len(responses) != 2:
            raise ValueError('Pass the parser answer and then the main answer')
        return [{'path': PARSER, 'old': '', 'new': content(responses[0])['content']},
                {'path': MAIN, 'old': (source / MAIN).read_text(),
                 'new': content(responses[1])['content']}]
    if len(responses) != 1:
        raise ValueError('Pass one model response file')
    result = content(responses[0])
    if case == 'scope-exit-test':
        return [{'path': SCOPE_TEST, 'old': '', 'new': result['content']}]
    return result['edits']


def inspect(case: str, responses: list[Path], source: Path, candidate: Path) -> str:
    files = WRITABLE_FILES[case]
    original = {name: (source / name).read_text() if (source / name).is_file() else None
                for name in files}
    changed = original.copy()
    edits = read_edits(case, responses, source)
    if not isinstance(edits, list) or not 1 <= len(edits) <= 12:
        raise ValueError('Expected between 1 and 12 edits')
    for edit in edits:
        name, old, new = edit['path'], edit['old'], edit['new']
        if name not in changed or not isinstance(old, str) or not isinstance(new, str):
            raise ValueError(f'Invalid edit for {name!r}')
        previous = changed[name]
        if previous is None:
            if old or not new:
                raise ValueError(f'Expected complete content for new file {name}')
            changed[name] = new
        else:
            changed[name] = replace_once(previous, old, new)

    if any(changed[name] == original[name] for name in files):
        raise ValueError('Every required file must change')

    shutil.copytree(source, candidate)
    diffs = []
    for name in files:
        dest = candidate / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(changed[name])
        diffs.extend(unified_diff((original[name] or '').splitlines(keepends=True),
                                  changed[name].splitlines(keepends=True),
                                  fromfile=f'a/{name}' if original[name] is not None else '/dev/null',
                                  tofile=f'b/{name}'))
    return ''.join(diffs)
