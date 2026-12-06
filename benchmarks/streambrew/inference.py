"""Run a model request without applying or executing the answer."""

import json
from pathlib import Path

from workbench.server import LocalServer

from .cases import HEADER, OPTIONS


DOC_FILES = (HEADER, OPTIONS)
READ_SOURCE = {
    'type': 'function',
    'function': {
        'name': 'read_source',
        'description': 'Read an inclusive, 1-based source range of at most 70 lines.',
        'parameters': {
            'type': 'object',
            'properties': {
                'path': {'type': 'string', 'enum': list(DOC_FILES)},
                'start': {'type': 'integer', 'minimum': 1},
                'end': {'type': 'integer', 'minimum': 1},
            },
            'required': ['path', 'start', 'end'],
            'additionalProperties': False,
        },
    },
}


def read_source(base: Path, call: dict) -> str:
    try:
        if call['function']['name'] != 'read_source':
            raise ValueError('Unknown tool')
        args = json.loads(call['function']['arguments'])
        path, first, last = args['path'], args['start'], args['end']
        if path not in DOC_FILES or type(first) is not int or type(last) is not int:
            raise ValueError('Invalid path or line numbers')
        if not 1 <= first <= last < first + 70:
            raise ValueError('Expected at most 70 lines in an inclusive range')
        lines = (base / path).read_text().splitlines()[first - 1:last]
    except (KeyError, TypeError, ValueError) as error:
        return f'Tool error: {error}'
    return '\n'.join(f'{i}: {line}' for i, line in enumerate(lines, first))


def ask(server: LocalServer, base: Path, job: dict, feedback: str | None = None) -> list[dict]:
    messages = list(job['messages'])
    if feedback:
        messages.append({'role': 'user', 'content':
                         'Return a complete replacement answer using this verification feedback:\n' + feedback})

    exchanges = []
    max_rounds = 4 if job.get('tools') else 1
    for _ in range(max_rounds):
        options = {'cache_prompt': False}
        if job.get('tools'):
            options['tools'] = [READ_SOURCE]
        if job.get('json'):
            options['response_format'] = {'type': 'json_object'}

        exchange = server.chat(messages, job['max_tokens'], **options)
        exchanges.append(exchange)
        message = exchange['response']['choices'][0]['message']
        calls = message.get('tool_calls') or []
        if not calls:
            break

        messages.append(message)
        outputs = [read_source(base, call) for call in calls]
        exchange['tool_outputs'] = outputs
        for call, output in zip(calls, outputs, strict=True):
            messages.append({'role': 'tool', 'tool_call_id': call['id'], 'content': output})
    return exchanges
