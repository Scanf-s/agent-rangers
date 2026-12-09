"""Tests for model selection, spec building, and the repository's own documents."""

import contextlib
import importlib.util
import io
import json
import os
import re
import tempfile
import unittest
from unittest import mock
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location('team', REPO / 'skills' / 'agent-team' / 'scripts' / 'team.py')
team = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(team)

ORCA_OUTPUT = {
    'ok': True,
    'result': {'rateLimits': {
        'claude': {'status': 'ok', 'planType': 'pro',
                   'session': {'usedPercent': 18, 'resetDescription': '2:10 PM'},
                   'weekly': {'usedPercent': 14, 'resetDescription': 'Thu 8:00 PM'}},
        'codex': {'status': 'ok', 'planType': 'plus',
                  'session': {'usedPercent': 42, 'resetDescription': '1:42 PM'},
                  'weekly': {'usedPercent': 24, 'resetDescription': 'Thu 8:24 PM'}},
        'kimi': {'status': 'unavailable', 'error': 'Not signed in'},
    }},
}

AGY_OUTPUT = {'command': {'name': 'usage', 'data': {'groups': [
    {'name': 'Gemini Models', 'buckets': [
        {'window': 'weekly', 'remaining_fraction': 0.92, 'reset_time': '2026-12-13T09:08:29Z'},
        {'window': '5h', 'remaining_fraction': 1, 'reset_time': '2026-12-07T05:51:14Z'}]},
    {'name': 'Claude and GPT models', 'buckets': [
        {'window': 'weekly', 'remaining_fraction': 1, 'reset_time': '1970-01-01T00:00:00Z'},
        {'window': '5h', 'remaining_fraction': 1, 'reset_time': '1970-01-01T00:00:00Z'}]},
]}}}

ORCA_CLAUDE_WITH_FABLE = {'result': {'rateLimits': {'claude': {
    'status': 'ok', 'planType': 'pro',
    'session': {'usedPercent': 60, 'windowMinutes': 300, 'resetsAt': 1796791800281, 'resetDescription': '1:50 PM'},
    'weekly': {'usedPercent': 57, 'windowMinutes': 10080, 'resetsAt': 1796900400281, 'resetDescription': 'Thu 8:00 PM'},
    'fableWeekly': {'usedPercent': 44, 'windowMinutes': 10080, 'resetsAt': 1796900400281,
                    'resetDescription': 'Thu 8:00 PM'},
    'extraUsage': {'enabled': True, 'disabledReason': None, 'spentPercent': 0, 'unit': 'currency'}}}}}


def orca_claude(**changes):
    """Return the Claude pool parsed from ORCA_CLAUDE_WITH_FABLE with some entry keys replaced."""
    entry = {**ORCA_CLAUDE_WITH_FABLE['result']['rateLimits']['claude'], **changes}
    return team.parse_orca({'result': {'rateLimits': {'claude': entry}}})['claude']


def agy_gemini(**buckets):
    """Return the Gemini pool parsed from remaining fractions given as five_h=... and weekly=..."""
    data = [{'window': {'five_h': '5h'}.get(key, key), 'remaining_fraction': value, 'reset_time': '2026-12-09T07:08:08Z'}
            for key, value in buckets.items()]
    return team.parse_agy({'command': {'data': {'groups': [{'name': 'Gemini Models', 'buckets': data}]}}})['agy-gemini']


TASK = ('## Goal\nFix it.\n\n## Context\nBranch `fix`, starting commit `abc123`.\n\n'
        '## Scope\n`a.py`\n\n## Verify\n`make test`\n\n## Deliverable\nThe report.\n')


def pools(**usage):
    """Build all four pools at low usage. Override with name=(session, weekly)."""
    result = {name: team._pool(10, 10) for name in ('claude', 'codex', 'agy-gemini', 'agy-claude')}
    for name, (session, weekly) in usage.items():
        result[name.replace('_', '-')] = team._pool(session, weekly)
    return result


def models(selected):
    return {role: choice and choice['model'] for role, choice in selected.items()}


class ParseTests(unittest.TestCase):
    def test_reads_orca_pools(self):
        result = team.parse_orca(ORCA_OUTPUT)
        self.assertEqual((result['codex']['session'], result['codex']['weekly'], result['codex']['plan']), (42, 24, 'plus'))
        self.assertEqual(result['claude']['weekly_reset'], 'Thu 8:00 PM')
        self.assertNotIn('kimi', result)

    def test_reports_missing_orca_usage(self):
        result = team.parse_orca({'result': {'rateLimits': {'codex': {'status': 'unavailable', 'error': 'signed out'}}}})
        self.assertEqual(result['codex']['error'], 'signed out')
        self.assertIsNone(result['codex']['weekly'])
        self.assertTrue(result['claude']['error'])

    def test_reads_agy_pools_as_used_percent(self):
        result = team.parse_agy(AGY_OUTPUT)
        self.assertEqual(round(result['agy-gemini']['session']), 0)
        self.assertAlmostEqual(result['agy-gemini']['weekly'], 8)
        self.assertEqual(result['agy-claude']['weekly'], 0)
        self.assertTrue(team.parse_agy({})['agy-gemini']['error'])

    def test_malformed_usage_becomes_unknown_instead_of_failing(self):
        for data in ([], None, {'result': []}, {'result': {'rateLimits': {'codex': {'status': 'ok', 'session': 12}}}}):
            with self.subTest(data=data):
                result = team.parse_orca(data)
                self.assertIsNone(result['codex']['session'])
        agy = team.parse_agy({'command': {'data': {'groups': ['bad', {'name': 'Gemini Models', 'buckets': ['bad']}]}}})
        self.assertIsNone(agy['agy-gemini']['weekly'])
        notes = team.choose({**pools(), 'codex': team._pool(None, 20)})[1]
        self.assertIn('codex: 5-hour usage unknown.', notes)
        odd_window = {'command': {'data': {'groups': [{'name': 'Gemini Models', 'buckets': [
            {'window': [], 'remaining_fraction': 0.5}, {'window': 'weekly', 'remaining_fraction': 0.5}]}]}}}
        self.assertEqual(team.parse_agy(odd_window)['agy-gemini']['weekly'], 50)

    def test_invalid_orca_percent_becomes_unknown_and_the_other_window_stays(self):
        for bad in (-1, float('nan'), float('inf'), -float('inf'), True, False, '50', None, 10 ** 400):
            with self.subTest(bad=bad):
                weekly_bad = orca_claude(session={'usedPercent': 60}, weekly={'usedPercent': bad})
                self.assertEqual((weekly_bad['session'], weekly_bad['weekly']), (60, None))
                session_bad = orca_claude(session={'usedPercent': bad}, weekly={'usedPercent': 57})
                self.assertEqual((session_bad['session'], session_bad['weekly']), (None, 57))

    def test_percent_above_100_stays_valid(self):
        pool = orca_claude(session={'usedPercent': 130}, weekly={'usedPercent': 100})
        self.assertEqual((pool['session'], pool['weekly']), (130, 100))

    def test_invalid_agy_fraction_becomes_unknown_and_the_other_window_stays(self):
        for bad in (1.5, 2, float('nan'), float('inf'), True, '0.5', None):
            with self.subTest(bad=bad):
                pool = agy_gemini(five_h=bad, weekly=0.25)
                self.assertEqual((pool['session'], pool['weekly']), (None, 75))
        self.assertEqual(agy_gemini(five_h=1, weekly=0.5)['session'], 0)
        self.assertAlmostEqual(agy_gemini(five_h=-0.2, weekly=0)['session'], 120)

    def test_reads_fable_window_extra_usage_and_reset_times(self):
        pool = orca_claude()
        self.assertEqual((pool['session'], pool['weekly'], pool['fable_weekly']), (60, 57, 44))
        self.assertTrue(pool['fable_window'])
        self.assertIs(pool['extra_usage'], True)
        self.assertEqual((pool['session_reset_at'], pool['weekly_reset_at']), ('2026-12-09T04:50:00Z', '2026-12-10T11:00:00Z'))
        self.assertEqual((pool['session_reset'], pool['weekly_reset']), ('1:50 PM', 'Thu 8:00 PM'))

    def test_pool_tells_no_fable_window_from_a_fable_window_without_a_number(self):
        entry = ORCA_CLAUDE_WITH_FABLE['result']['rateLimits']['claude']
        without_key = team.parse_orca({'result': {'rateLimits': {'claude': {
            key: value for key, value in entry.items() if key != 'fableWeekly'}}}})['claude']
        for without_window in (without_key, orca_claude(fableWeekly=None)):
            self.assertEqual((without_window['fable_window'], without_window['fable_weekly']), (False, None))
        for bad in ({'usedPercent': float('nan')}, {'usedPercent': -3}, {}, 'bad', []):
            with self.subTest(bad=bad):
                pool = orca_claude(fableWeekly=bad)
                self.assertEqual((pool['fable_window'], pool['fable_weekly']), (True, None))
        self.assertFalse(team.parse_orca(ORCA_OUTPUT)['claude']['fable_window'])

    def test_extra_usage_is_known_only_when_enabled_is_a_boolean(self):
        self.assertIs(orca_claude(extraUsage={'enabled': False})['extra_usage'], False)
        for bad in ({'enabled': 'yes'}, {'enabled': 1}, {}, None, []):
            with self.subTest(bad=bad):
                self.assertIsNone(orca_claude(extraUsage=bad)['extra_usage'])
        self.assertIsNone(team.parse_agy(AGY_OUTPUT)['agy-gemini']['extra_usage'])

    def test_invalid_reset_time_becomes_none(self):
        for bad in (-1, float('nan'), float('inf'), True, '1796791800281', None, 10 ** 30):
            with self.subTest(bad=bad):
                pool = orca_claude(session={'usedPercent': 60, 'resetsAt': bad})
                self.assertIsNone(pool['session_reset_at'])
                self.assertEqual(pool['session'], 60)

    def test_agy_reset_time_is_kept_as_given(self):
        pool = team.parse_agy(AGY_OUTPUT)['agy-gemini']
        self.assertEqual((pool['session_reset_at'], pool['weekly_reset_at']), ('2026-12-07T05:51:14Z', '2026-12-13T09:08:29Z'))
        self.assertIsNone(agy_gemini(five_h=1)['weekly_reset_at'])
        no_time = team.parse_agy({'command': {'data': {'groups': [{'name': 'Gemini Models', 'buckets': [
            {'window': '5h', 'remaining_fraction': 1, 'reset_time': 5}]}]}}})['agy-gemini']
        self.assertIsNone(no_time['session_reset_at'])


class ChooseTests(unittest.TestCase):
    def test_low_usage_uses_the_first_choice_for_each_role(self):
        selected, notes = team.choose(pools())
        self.assertEqual(models(selected), {
            'plan-review': 'gpt-6.2-astra', 'code-review': 'gpt-6.2-sol',
            'implement': 'claude-sonnet-5-5', 'edit': 'gemini-4-neon-medium'})
        self.assertEqual(notes, [])

    def test_limits_compare_exact_usage_before_rounding(self):
        current = team.parse_agy({'command': {'data': {'groups': [{'name': 'Gemini Models', 'buckets': [
            {'window': '5h', 'remaining_fraction': 0.104}, {'window': 'weekly', 'remaining_fraction': 0.304}]}]}}})
        selected, notes = team.choose({**pools(), 'agy-gemini': current['agy-gemini']})
        self.assertEqual(selected['edit']['model'], 'gemini-4-neon-medium')
        self.assertIn('69.6%', team.format_models(current, selected, notes))

    def test_weekly_economy_limit_moves_to_the_cheaper_model(self):
        selected, notes = team.choose(pools(codex=(10, 75), agy_gemini=(10, 80)))
        self.assertEqual(models(selected)['plan-review'], 'gpt-6.2-sol')
        self.assertEqual(models(selected)['edit'], 'gemini-4-carbon-medium')
        self.assertTrue(any('gpt-6.2-astra skipped' in note for note in notes))

    def test_implementer_moves_to_antigravity_before_claude_runs_low(self):
        self.assertEqual(team.choose(pools(claude=(10, 75)))[0]['implement']['agent'], 'antigravity')
        fallback = team.choose(pools(claude=(10, 75), agy_claude=(10, 95)))[0]['implement']
        self.assertEqual((fallback['agent'], fallback['model']), ('claude', 'claude-sonnet-5-5'))

    def test_exhausted_pools_ask_the_user(self):
        selected, notes = team.choose(pools(codex=(95, 20), claude=(10, 95), agy_claude=(10, 95)))
        self.assertIsNone(selected['plan-review'])
        self.assertIsNone(selected['code-review'])
        self.assertIsNone(selected['implement'])
        self.assertTrue(any('ask the user' in note for note in notes))
        self.assertIn('ASK USER', team.format_models(pools(), selected, notes))

    def test_a_blocked_role_does_not_stop_other_roles(self):
        selected = team.choose(pools(agy_gemini=(95, 20)))[0]
        self.assertIsNone(selected['edit'])
        self.assertEqual(team.exit_code(selected, 'plan-review'), 0)
        self.assertEqual(team.exit_code(selected, 'edit'), 3)
        self.assertEqual(team.exit_code(selected), 3)

    def test_unknown_usage_asks_the_user_without_the_allow_flag(self):
        current = {**pools(), 'agy-gemini': team._pool(error='agy failed')}
        selected, notes = team.choose(current)
        self.assertIsNone(selected['edit'])
        self.assertIn('agy-gemini: usage unknown (agy failed).', notes)
        self.assertTrue(any(note.startswith('edit:') and 'usage is unknown' in note and 'ask the user' in note
                            for note in notes))
        self.assertEqual(team.exit_code(selected, 'edit'), 3)
        self.assertIn('ASK USER', team.format_models(current, selected, notes))

    def test_a_missing_window_makes_the_pool_unknown(self):
        for current in (team._pool(None, 20), team._pool(20, None)):
            with self.subTest(current=current):
                selected = team.choose({**pools(), 'codex': current})[0]
                self.assertIsNone(selected['code-review'])

    def test_a_known_window_at_its_limit_blocks_even_when_the_other_window_is_unknown(self):
        for current in (team._pool(90, None), team._pool(None, 90), team._pool(95, None), team._pool(None, 95)):
            for allow in (False, True):
                with self.subTest(current=current, allow=allow):
                    selected, notes = team.choose({**pools(), 'codex': current}, allow)
                    self.assertIsNone(selected['code-review'])
                    self.assertTrue(any('code-review:' in note and 'usage is' in note and 'skipped because' in note
                                        for note in notes))

    def test_allowed_unknown_usage_selects_the_first_unknown_candidate(self):
        current = {**pools(), 'codex': team._pool(error='orca failed')}
        selected, notes = team.choose(current, allow_unknown=True)
        self.assertEqual(models(selected)['plan-review'], 'gpt-6.2-astra')
        self.assertEqual(models(selected)['code-review'], 'gpt-6.2-sol')
        self.assertTrue(any('with unknown usage' in note for note in notes))

    def test_a_known_later_candidate_comes_before_an_allowed_unknown_first_candidate(self):
        current = {**pools(), 'claude': team._pool(error='orca failed')}
        for allow in (False, True):
            with self.subTest(allow=allow):
                self.assertEqual(team.choose(current, allow)[0]['implement']['agent'], 'antigravity')
        both = {**current, 'agy-claude': team._pool(error='agy failed')}
        self.assertIsNone(team.choose(both)[0]['implement'])
        self.assertEqual(team.choose(both, allow_unknown=True)[0]['implement']['agent'], 'claude')

    def test_a_known_candidate_below_its_limit_beats_unknown_ones_after_a_blocked_first_candidate(self):
        current = {**pools(claude=(10, 75)), 'agy-claude': team._pool(error='agy failed')}
        selected = team.choose(current)[0]['implement']
        self.assertEqual((selected['agent'], selected['pool']), ('claude', 'claude'))

    def test_extra_usage_is_noted(self):
        current = {**pools(), 'claude': team._pool(10, 10, extra_usage=True)}
        self.assertIn('claude: extra usage is on, so work past the limit is billed.', team.choose(current)[1])
        self.assertEqual(team.choose(pools())[1], [])


def with_claude(**changes):
    values = {'session': 10, 'weekly': 10, 'fable_window': True, 'fable_weekly': 20, **changes}
    return {**pools(), 'claude': team._pool(**values)}


class OrchestratorTests(unittest.TestCase):
    FABLE = 'claude-fable-5-2'
    SONNET = 'claude-sonnet-5-5'

    def test_orchestrator_is_not_a_worker_role(self):
        self.assertNotIn('orchestrate', team.ROLES)
        self.assertEqual(list(team.choose_all(pools())[0])[-1], 'orchestrate')

    def test_row_uses_the_session_model_or_this_session(self):
        self.assertEqual(team.choose_orchestrator(pools(), self.FABLE)[0]['model'], self.FABLE)
        row, notes = team.choose_orchestrator(pools())
        self.assertEqual((row['model'], row['agent'], row['pool']), ('(this session)', 'claude', 'claude'))
        self.assertEqual(notes, [])

    def test_five_hour_or_weekly_usage_at_the_stop_limit_blocks(self):
        for current in (team._pool(90, 10), team._pool(10, 90), team._pool(90, None), team._pool(None, 90)):
            for allow in (False, True):
                for model in (None, self.FABLE, self.SONNET):
                    with self.subTest(current=current, allow=allow, model=model):
                        self.assertIsNone(team.choose_orchestrator({**pools(), 'claude': current}, model, allow)[0])
        self.assertIsNotNone(team.choose_orchestrator(pools(claude=(89, 89)), self.FABLE)[0])

    def test_fable_window_blocks_a_fable_session_only(self):
        current = with_claude(fable_weekly=95)
        row, notes = team.choose_orchestrator(current, self.FABLE)
        self.assertIsNone(row)
        self.assertTrue(any('Fable weekly usage is 95%' in note and 'ask the user' in note for note in notes))
        self.assertIsNotNone(team.choose_orchestrator(current, self.SONNET)[0])
        self.assertIsNotNone(team.choose_orchestrator(current)[0])

    def test_fable_window_at_the_limit_blocks_also_with_unknown_usage_allowed(self):
        current = with_claude(fable_weekly=90, session=None)
        self.assertIsNone(team.choose_orchestrator(current, self.FABLE, allow_unknown=True)[0])

    def test_a_fable_window_without_a_number_needs_the_user_in_a_fable_session(self):
        current = with_claude(fable_weekly=None)
        row, notes = team.choose_orchestrator(current, self.FABLE)
        self.assertIsNone(row)
        self.assertTrue(any('Fable weekly usage is unknown' in note for note in notes))
        self.assertIsNotNone(team.choose_orchestrator(current, self.FABLE, allow_unknown=True)[0])
        self.assertIsNotNone(team.choose_orchestrator(current, self.SONNET)[0])

    def test_an_account_without_a_fable_window_is_not_unknown(self):
        current = with_claude(fable_window=False, fable_weekly=None)
        self.assertIsNotNone(team.choose_orchestrator(current, self.FABLE)[0])

    def test_a_session_model_with_a_suffix_is_still_a_fable_session(self):
        suffixed = 'claude-fable-5-2[1m]'
        self.assertIsNone(team.choose_orchestrator(with_claude(fable_weekly=95), suffixed)[0])
        self.assertIsNotNone(team.choose_orchestrator(with_claude(fable_weekly=20), suffixed)[0])

    def test_unknown_claude_usage_needs_the_user_unless_allowed(self):
        current = {**pools(), 'claude': team._pool(error='orca failed')}
        row, notes = team.choose_orchestrator(current, self.SONNET)
        self.assertIsNone(row)
        self.assertTrue(any('usage is unknown (orca failed)' in note for note in notes))
        self.assertIsNotNone(team.choose_orchestrator(current, self.SONNET, allow_unknown=True)[0])
        self.assertIsNone(team.choose_orchestrator({**pools(), 'claude': team._pool(10, None)}, None)[0])

    def test_a_fable_session_notes_its_window_usage(self):
        notes = team.choose_orchestrator(with_claude(fable_weekly=44), self.FABLE)[1]
        self.assertIn('orchestrate: Fable weekly usage is 44% (limit 90%, resets unknown).', notes)

    def test_the_orchestrator_row_decides_the_exit_code(self):
        selected, notes = team.choose_all(pools(claude=(95, 10)), self.FABLE)
        self.assertIsNone(selected['orchestrate'])
        self.assertEqual(team.exit_code(selected, 'orchestrate'), 3)
        self.assertEqual(team.exit_code(selected), 3)
        self.assertEqual(team.exit_code(selected, 'plan-review'), 0)
        ok = team.choose_all(pools(), self.FABLE)[0]
        self.assertEqual((team.exit_code(ok), team.exit_code(ok, 'orchestrate')), (0, 0))

    def test_extra_usage_is_noted_for_the_orchestrator_run(self):
        current = {**pools(), 'claude': team._pool(10, 10, extra_usage=True)}
        self.assertIn('claude: extra usage is on, so work past the limit is billed.', team.choose_all(current)[1])

    def test_session_model_must_be_a_full_claude_model_id(self):
        self.assertEqual(team.parse_session_model(self.FABLE), self.FABLE)
        self.assertEqual(team.parse_session_model('claude-fable-5-2[1m]'), 'claude-fable-5-2[1m]')
        for bad in ('fable', 'sonnet', 'claude-', 'claude', 'gpt-6.2-sol', '', 'claude-fable 5'):
            with self.subTest(bad=bad), self.assertRaisesRegex(Exception, 'full Claude model ID'):
                team.parse_session_model(bad)


class ModelsCommandTests(unittest.TestCase):
    def run_models(self, current, *argv):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(team, 'read_pools', return_value=current), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = team.main(['models', *argv])
            except SystemExit as exit:
                code = exit.code
        return code, out.getvalue(), err.getvalue()

    def test_table_has_the_four_worker_rows_and_the_orchestrate_row(self):
        code, out, _ = self.run_models(pools(), '--session-model', 'claude-fable-5-2')
        self.assertEqual(code, 0)
        rows = [line.split()[0] for line in out.split('\nRole')[1].splitlines()[1:] if line.strip()]
        self.assertEqual(rows, ['plan-review', 'code-review', 'implement', 'edit', 'orchestrate'])
        self.assertIn('claude-fable-5-2', out)

    def test_orchestrate_role_exits_with_3_when_blocked(self):
        code, out, _ = self.run_models(pools(claude=(95, 10)), '--role', 'orchestrate', '--session-model', 'claude-fable-5-2')
        self.assertEqual(code, 3)
        self.assertIn('ASK USER', out)
        self.assertEqual(self.run_models(pools(claude=(95, 10)), '--role', 'plan-review')[0], 0)

    def test_a_short_session_model_is_a_usage_error(self):
        code, _, err = self.run_models(pools(), '--role', 'orchestrate', '--session-model', 'fable')
        self.assertEqual(code, 2)
        self.assertIn('full Claude model ID', err)

    def test_allow_unknown_flag_reaches_the_selection(self):
        current = {**pools(), 'agy-gemini': team._pool(error='agy failed')}
        self.assertEqual(self.run_models(current, '--role', 'edit')[0], 3)
        self.assertEqual(self.run_models(current, '--role', 'edit', '--allow-unknown')[0], 0)

    def test_json_keeps_the_pool_keys_and_adds_the_orchestrate_row(self):
        current = {**pools(), 'claude': team._pool(10, 20, 'pro', '1:00 PM', 'Mon 1:00 PM', fable_weekly=5, fable_window=True)}
        _, out, _ = self.run_models(current, '--json', '--session-model', 'claude-fable-5-2')
        data = json.loads(out)
        claude = data['pools']['claude']
        for key in ('session', 'weekly', 'plan', 'session_reset', 'weekly_reset', 'error'):
            self.assertIn(key, claude)
        self.assertEqual((claude['fable_weekly'], claude['fable_window']), (5, True))
        self.assertEqual(data['roles']['orchestrate']['model'], 'claude-fable-5-2')


class CheckTests(unittest.TestCase):
    def run_check(self, current, installed=('orca', 'agy', 'claude', 'codex'), roles_dir=None):
        found = lambda command: command if command in installed else None
        with mock.patch.dict(os.environ, {'ORCA_CLI_COMMAND': ''}):
            return team.run_checks(current, found, roles_dir or team.ROLES_DIR)

    def failures(self, results):
        return [line for passed, line in results if not passed]

    def test_everything_in_place_gives_one_passing_line_per_check(self):
        results = self.run_check(pools())
        self.assertEqual(len(results), 4 + 4 + 4)
        self.assertEqual(self.failures(results), [])

    def test_a_missing_cli_fails(self):
        failures = self.failures(self.run_check(pools(), installed=('orca', 'claude', 'codex')))
        self.assertEqual(failures, ['cli agy: not found on PATH'])

    def test_orca_command_comes_from_the_environment(self):
        found = lambda command: command if command in ('custom-orca', 'agy', 'claude', 'codex') else None
        with mock.patch.dict(os.environ, {'ORCA_CLI_COMMAND': 'custom-orca'}):
            self.assertEqual(self.failures(team.run_checks(pools(), found)), [])
        with mock.patch.dict(os.environ, {'ORCA_CLI_COMMAND': 'other-orca'}):
            self.assertEqual(self.failures(team.run_checks(pools(), found)), ['cli orca: not found on PATH'])

    def test_a_pool_with_an_error_fails_with_the_error(self):
        failures = self.failures(self.run_check({**pools(), 'agy-gemini': team._pool(error='agy failed')}))
        self.assertEqual(failures, ['pool agy-gemini: agy failed'])

    def test_a_pool_without_a_valid_window_fails_with_the_window(self):
        for current, window in ((team._pool(None, 20), '5-hour'), (team._pool(20, None), 'weekly'),
                                (team._pool(None, None), '5-hour and weekly')):
            with self.subTest(window=window):
                failures = self.failures(self.run_check({**pools(), 'codex': current}))
                self.assertEqual(failures, [f'pool codex: {window} usage has no valid number'])

    def test_a_missing_pool_fails(self):
        current = pools()
        del current['agy-claude']
        self.assertEqual(self.failures(self.run_check(current)), ['pool agy-claude: no reading'])

    def test_a_missing_role_file_fails(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ('common', 'implementer', 'reviewer'):
                (Path(folder) / f'{name}.md').write_text('rules', encoding='utf-8')
            failures = self.failures(self.run_check(pools(), roles_dir=Path(folder)))
        self.assertEqual(failures, ['role file editor.md: missing'])

    def run_command(self, current, installed):
        out = io.StringIO()
        with mock.patch.object(team, 'read_pools', return_value=current), \
                mock.patch.object(team.shutil, 'which', side_effect=lambda command: command in installed or None), \
                mock.patch.dict(os.environ, {'ORCA_CLI_COMMAND': ''}), contextlib.redirect_stdout(out):
            return team.main(['check']), out.getvalue().splitlines()

    def test_command_prints_ok_lines_and_exits_with_0(self):
        code, lines = self.run_command(pools(), ('orca', 'agy', 'claude', 'codex'))
        self.assertEqual(code, 0)
        self.assertEqual(len(lines), 12)
        self.assertTrue(all(line.startswith('ok  ') for line in lines))

    def test_command_prints_fail_lines_and_exits_with_1(self):
        current = {**pools(), 'codex': team._pool(error='orca failed')}
        code, lines = self.run_command(current, ('orca', 'claude', 'codex'))
        self.assertEqual(code, 1)
        self.assertEqual([line for line in lines if line.startswith('FAIL')],
                         ['FAIL  cli agy: not found on PATH', 'FAIL  pool codex: orca failed'])


class SpecTests(unittest.TestCase):
    def test_spec_puts_common_rules_and_role_rules_before_the_task(self):
        spec = team.build_spec('reviewer', TASK)
        common = spec.index('# Rules for every agent')
        role = spec.index('# Role: reviewer')
        task = spec.index('# Task')
        self.assertLess(common, role)
        self.assertLess(role, task)
        self.assertTrue(spec.endswith('The report.\n'))

    def test_spec_rejects_missing_sections_banned_characters_and_unknown_roles(self):
        with self.assertRaisesRegex(ValueError, 'missing section "## Verify"'):
            team.build_spec('implementer', TASK.replace('## Verify', '## Checks'))
        with self.assertRaisesRegex(ValueError, 'line 2 has an em dash outside code'):
            team.build_spec('implementer', TASK.replace('Fix it.', 'Fix it \u2014 now.'))
        with self.assertRaisesRegex(ValueError, 'section "## Scope" is empty'):
            team.build_spec('implementer', TASK.replace('`a.py`', ''))
        with self.assertRaisesRegex(ValueError, 'Unknown role'):
            team.build_spec('lead', TASK)

    def test_spec_accepts_exact_quotations_in_code(self):
        quoted = TASK.replace('The report.', 'Expect `a \u2014 b` and:\n```\nx \u00b7 y\n```\n~~~\nz \u2014 w\n~~~')
        self.assertIn('x \u00b7 y', team.build_spec('editor', quoted))

    def test_code_block_counts_as_content_but_fenced_headings_do_not(self):
        code_only = TASK.replace('## Verify\n`make test`', '## Verify\n```\nmake test\n```')
        self.assertIn('make test', team.build_spec('implementer', code_only))
        fenced = '```\n' + TASK + '```\n'
        with self.assertRaisesRegex(ValueError, 'missing section "## Goal"'):
            team.build_spec('implementer', fenced)

    def test_shorter_marker_does_not_close_a_longer_fence(self):
        nested = '````markdown\n```\n' + TASK + '```\n````\n'
        with self.assertRaisesRegex(ValueError, 'missing section "## Goal"'):
            team.build_spec('implementer', nested)

    def test_marker_or_heading_indented_four_spaces_is_code(self):
        late_close = '```\n    ```\n' + TASK + '```\n'
        with self.assertRaisesRegex(ValueError, 'missing section "## Goal"'):
            team.build_spec('implementer', late_close)
        with self.assertRaisesRegex(ValueError, 'missing section "## Goal"'):
            team.build_spec('implementer', TASK.replace('## Goal', '    ## Goal'))


class RepositoryTests(unittest.TestCase):
    PROSE = ['README.md', 'AGENTS.md', 'skills/agent-team/SKILL.md'] + [
        f'skills/agent-team/roles/{name}.md' for name in ('common', 'implementer', 'reviewer', 'editor')]

    def test_prose_has_no_em_dash_or_middle_dot_outside_code(self):
        for name in self.PROSE:
            text = re.sub(r'`[^`\n]*`', '', (REPO / name).read_text(encoding='utf-8'))
            with self.subTest(name=name):
                self.assertNotIn('\u2014', text)
                self.assertNotIn('\u00b7', text)

    def test_readme_lists_every_model_that_the_script_can_pick(self):
        readme = (REPO / 'README.md').read_text(encoding='utf-8')
        for candidates in team.ROLES.values():
            for _, model, _, _, _ in candidates:
                with self.subTest(model=model):
                    self.assertIn(f'`{model}`', readme)

    def test_agy_rules_are_the_common_rules(self):
        rules = REPO / 'agy-plugin' / 'rules' / 'AGENTS.md'
        self.assertEqual(rules.resolve(), (REPO / 'skills' / 'agent-team' / 'roles' / 'common.md').resolve())


if __name__ == '__main__':
    unittest.main()
