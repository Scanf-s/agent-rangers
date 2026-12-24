"""Tests for model selection, spec building, and the repository's own documents."""

import contextlib
import importlib.util
import io
import json
import os
import re
import shlex
import shutil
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

    def test_an_overflowing_agy_used_percent_becomes_unknown(self):
        for bad in (-1e308, -1.7e308):
            with self.subTest(bad=bad):
                pool = agy_gemini(five_h=bad, weekly=0.25)
                self.assertEqual((pool['session'], pool['weekly']), (None, 75))
                self.assertIsNone(pool['session_reset_at'])
                self.assertFalse(team._is_known(pool))
                json.dumps(team.snapshot({**pools(), 'agy-gemini': pool}), allow_nan=False)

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
            'plan-review': 'gpt-6.3-astra', 'code-review': 'gpt-6.2-sol',
            'detailed-code-review': 'claude-opus-5-6',
            'implement': 'gemini-helium-high', 'implement-hard': 'gemini-4-neon-high',
            'edit': 'gemini-helium-high'})
        self.assertEqual(notes, [])

    def test_limits_compare_exact_usage_before_rounding(self):
        current = team.parse_agy({'command': {'data': {'groups': [{'name': 'Gemini Models', 'buckets': [
            {'window': '5h', 'remaining_fraction': 0.104}, {'window': 'weekly', 'remaining_fraction': 0.304}]}]}}})
        selected, notes = team.choose({**pools(), 'agy-gemini': current['agy-gemini']})
        self.assertEqual(selected['implement']['model'], 'gemini-helium-high')
        self.assertIn('69.6%', team.format_models(current, selected, notes))

    def test_weekly_economy_limit_moves_to_the_cheaper_model(self):
        selected, notes = team.choose(pools(codex=(10, 75), agy_gemini=(10, 80)))
        self.assertEqual(models(selected)['plan-review'], 'gpt-6.2-sol')
        self.assertEqual(models(selected)['implement'], 'claude-sonnet-5-5-high')
        self.assertEqual(models(selected)['implement-hard'], 'claude-opus-5-6')
        self.assertEqual(models(selected)['edit'], 'gemini-helium-high')
        self.assertTrue(any('gpt-6.3-astra skipped' in note for note in notes))

    def test_exhausted_codex_does_not_affect_detailed_code_review(self):
        selected, notes = team.choose(pools(codex=(10, 95)))
        self.assertIsNone(selected['plan-review'])
        self.assertIsNone(selected['code-review'])
        self.assertEqual(selected['detailed-code-review']['model'], 'claude-opus-5-6')
        self.assertEqual(selected['detailed-code-review']['effort'], 'xhigh')
        self.assertTrue(any('code-review:' in note and 'ask the user' in note for note in notes))

    def test_implementers_fall_back_from_gemini_to_claude_and_stay_on_gemini_if_claude_is_full(self):
        low = team.choose(pools(agy_gemini=(10, 75)))[0]['implement']
        self.assertEqual((low['agent'], low['model'], low['pool']), ('antigravity', 'claude-sonnet-5-5-high', 'agy-claude'))
        direct = team.choose(pools(agy_gemini=(10, 75), agy_claude=(10, 95)))[0]['implement']
        self.assertEqual((direct['agent'], direct['model'], direct['pool']), ('claude', 'claude-sonnet-5-5', 'claude'))
        stay = team.choose(pools(agy_gemini=(10, 75), agy_claude=(10, 95), claude=(10, 95)))[0]['implement']
        self.assertEqual((stay['agent'], stay['model'], stay['pool']), ('antigravity', 'gemini-helium-high', 'agy-gemini'))

        hard_low = team.choose(pools(agy_gemini=(10, 75)))[0]['implement-hard']
        self.assertEqual((hard_low['agent'], hard_low['model'], hard_low['effort'], hard_low['pool']),
                         ('claude', 'claude-opus-5-6', 'high', 'claude'))
        hard_stay = team.choose(pools(agy_gemini=(10, 75), claude=(10, 95)))[0]['implement-hard']
        self.assertEqual((hard_stay['agent'], hard_stay['model'], hard_stay['pool']),
                         ('antigravity', 'gemini-4-neon-high', 'agy-gemini'))

    def test_exhausted_pools_ask_the_user(self):
        selected, notes = team.choose(pools(codex=(95, 20), claude=(10, 95), agy_claude=(10, 95), agy_gemini=(10, 95)))
        self.assertIsNone(selected['plan-review'])
        self.assertIsNone(selected['code-review'])
        self.assertIsNone(selected['implement'])
        self.assertIsNone(selected['implement-hard'])
        self.assertIsNone(selected['edit'])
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
        self.assertEqual(models(selected)['plan-review'], 'gpt-6.3-astra')
        self.assertEqual(models(selected)['code-review'], 'gpt-6.2-sol')
        self.assertTrue(any('with unknown usage' in note for note in notes))

    def test_a_known_later_candidate_comes_before_an_allowed_unknown_first_candidate(self):
        current = {**pools(), 'agy-gemini': team._pool(error='agy failed')}
        for allow in (False, True):
            with self.subTest(allow=allow):
                selected = team.choose(current, allow)[0]['implement']
                self.assertEqual((selected['agent'], selected['pool']), ('antigravity', 'agy-claude'))
        no_claude = {**current, 'agy-claude': team._pool(error='agy failed')}
        self.assertEqual(team.choose(no_claude)[0]['implement']['pool'], 'claude')
        all_unknown = {**no_claude, 'claude': team._pool(error='orca failed')}
        self.assertIsNone(team.choose(all_unknown)[0]['implement'])
        chosen = team.choose(all_unknown, allow_unknown=True)[0]['implement']
        self.assertEqual((chosen['agent'], chosen['model']), ('antigravity', 'gemini-helium-high'))

    def test_a_known_candidate_below_its_limit_beats_unknown_ones_after_a_blocked_first_candidate(self):
        current = {**pools(agy_gemini=(10, 75)), 'agy-claude': team._pool(error='agy failed'),
                   'claude': team._pool(error='orca failed')}
        selected = team.choose(current)[0]['implement']
        self.assertEqual((selected['agent'], selected['model'], selected['pool']),
                         ('antigravity', 'gemini-helium-high', 'agy-gemini'))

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

    def test_session_model_must_be_a_full_claude_or_gemini_model_id(self):
        self.assertEqual(team.parse_session_model(self.FABLE), self.FABLE)
        self.assertEqual(team.parse_session_model('claude-fable-5-2[1m]'), 'claude-fable-5-2[1m]')
        self.assertEqual(team.parse_session_model('gemini-4-neon-xhigh'), 'gemini-4-neon-xhigh')
        for bad in ('fable', 'sonnet', 'neon', 'claude-', 'gemini-', 'claude', 'gpt-6.2-sol', '', 'claude-fable 5',
                    'gemini-4 neon'):
            with self.subTest(bad=bad), self.assertRaisesRegex(Exception, 'full Claude or Gemini model ID'):
                team.parse_session_model(bad)

    def test_gemini_session_checks_the_agy_gemini_pool(self):
        model = 'gemini-4-neon-xhigh'
        claude_down = {**pools(), 'claude': team._pool(error='signed out')}
        row, notes = team.choose_orchestrator(claude_down, model)
        self.assertEqual((row['agent'], row['model'], row['pool']), ('antigravity', model, 'agy-gemini'))
        self.assertEqual(notes, [])
        for current in (team._pool(90, 10), team._pool(10, 90), team._pool(90, None), team._pool(None, 90)):
            for allow in (False, True):
                with self.subTest(current=current, allow=allow):
                    self.assertIsNone(team.choose_orchestrator({**claude_down, 'agy-gemini': current}, model, allow)[0])
        unknown = {**claude_down, 'agy-gemini': team._pool(error='agy failed')}
        self.assertIsNone(team.choose_orchestrator(unknown, model)[0])
        self.assertIsNotNone(team.choose_orchestrator(unknown, model, allow_unknown=True)[0])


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

    def test_table_has_the_worker_rows_and_the_orchestrate_row(self):
        code, out, _ = self.run_models(pools(), '--session-model', 'claude-fable-5-2')
        self.assertEqual(code, 0)
        rows = [line.split()[0] for line in out.split('\nRole')[1].splitlines()[1:] if line.strip()]
        self.assertEqual(rows, ['plan-review', 'code-review', 'detailed-code-review',
                                'implement', 'implement-hard', 'edit', 'orchestrate'])
        self.assertIn('claude-fable-5-2', out)

    def test_gemini_session_model_uses_agy_gemini_for_orchestrate(self):
        current = pools(claude=(95, 95))
        code, out, _ = self.run_models(current, '--role', 'orchestrate', '--session-model', 'gemini-4-neon-xhigh')
        self.assertEqual(code, 0)
        self.assertIn('gemini-4-neon-xhigh', out)
        code, out, _ = self.run_models(pools(agy_gemini=(95, 10)), '--role', 'orchestrate', '--session-model', 'gemini-4-neon-xhigh')
        self.assertEqual(code, 3)
        self.assertIn('ASK USER', out)

    def test_a_suffixed_session_model_goes_through_the_parser_and_the_fable_window_decides(self):
        argv = ('--role', 'orchestrate', '--session-model', 'claude-fable-5-2[1m]')
        self.assertEqual(self.run_models(with_claude(fable_weekly=90), *argv)[0], 3)
        self.assertEqual(self.run_models(with_claude(fable_weekly=95), *argv)[0], 3)
        code, out, _ = self.run_models(with_claude(fable_weekly=89), *argv)
        self.assertEqual(code, 0)
        self.assertIn('claude-fable-5-2[1m]', out)

    def test_orchestrate_role_exits_with_3_when_blocked(self):
        code, out, _ = self.run_models(pools(claude=(95, 10)), '--role', 'orchestrate', '--session-model', 'claude-fable-5-2')
        self.assertEqual(code, 3)
        self.assertIn('ASK USER', out)
        self.assertEqual(self.run_models(pools(claude=(95, 10)), '--role', 'plan-review')[0], 0)

    def test_a_short_session_model_is_a_usage_error(self):
        code, _, err = self.run_models(pools(), '--role', 'orchestrate', '--session-model', 'fable')
        self.assertEqual(code, 2)
        self.assertIn('full Claude or Gemini model ID', err)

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

    def test_command_fails_with_1_when_only_a_role_file_is_missing(self):
        with tempfile.TemporaryDirectory() as folder:
            for name in ('common', 'implementer', 'reviewer'):
                (Path(folder) / f'{name}.md').write_text('rules', encoding='utf-8')
            with mock.patch.object(team, 'ROLES_DIR', Path(folder)):
                code, lines = self.run_command(pools(), ('orca', 'agy', 'claude', 'codex'))
        self.assertEqual(code, 1)
        self.assertEqual([line for line in lines if not line.startswith('ok')], ['FAIL  role file editor.md: missing'])

    def test_command_prints_fail_lines_and_exits_with_1(self):
        current = {**pools(), 'codex': team._pool(error='orca failed')}
        code, lines = self.run_command(current, ('orca', 'claude', 'codex'))
        self.assertEqual(code, 1)
        self.assertEqual([line for line in lines if line.startswith('FAIL')],
                         ['FAIL  cli agy: not found on PATH', 'FAIL  pool codex: orca failed'])


ALL_FOUND = lambda command: command


class RunTestCase(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.run_dir = self.root / 'agent-team' / 'run-1'
        self.records = self.root / 'home' / '.local' / 'state' / 'agent-rangers' / 'runs.jsonl'
        self.task = self.root / 'task.md'
        self.task.write_text(TASK, encoding='utf-8')

    def init(self, current=None):
        code, text = team.init_run(self.run_dir, 'claude-sonnet-5-5', 'run_trial', current or pools())
        self.assertEqual(code, 0, text)

    def start(self, role='edit', current=None, **options):
        options.setdefault('find', ALL_FOUND)
        return team.start_run(self.run_dir, role, 'claude-sonnet-5-5', current or pools(), **options)

    def finish(self, number, outcome='done', current=None, **counts):
        return team.finish_run(self.run_dir, number, outcome, current or pools(), self.records,
                               (counts.get('findings'), counts.get('accepted'), counts.get('rejected')))

    def call(self, *argv, current=None):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(team, 'read_pools', return_value=current or pools()), \
                mock.patch.object(team.shutil, 'which', side_effect=lambda command: command), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = team.main([argv[0], *argv[1:], '--home', str(self.root / 'home')])
            except SystemExit as exit:
                code = exit.code
        return code, out.getvalue(), err.getvalue()

    def state(self):
        return json.loads((self.run_dir / 'state.json').read_text(encoding='utf-8'))

    def lines(self):
        return [json.loads(line) for line in self.records.read_text(encoding='utf-8').splitlines()]


class InitTests(RunTestCase):
    def test_creates_state_json_and_prints_the_run_id_and_table(self):
        code, text = team.init_run(self.run_dir, 'claude-sonnet-5-5', 'run_trial', pools())
        state = self.state()
        self.assertEqual(code, 0)
        self.assertRegex(state['run_id'], '^[0-9a-f]{12}$')
        self.assertEqual((state['version'], state['orca_run'], state['workers']), (1, 'run_trial', []))
        self.assertRegex(state['started_at'], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        self.assertIn(f"Run ID: {state['run_id']}", text)
        self.assertIn('orchestrate', text)
        self.assertFalse(self.records.exists())

    def test_refuses_an_existing_directory_file_or_link(self):
        parent = self.run_dir.parent
        parent.mkdir()
        (parent / 'a-directory').mkdir()
        (parent / 'a-file').write_text('x', encoding='utf-8')
        (parent / 'a-link').symlink_to(self.root)
        (parent / 'a-dangling-link').symlink_to(self.root / 'nowhere')
        for name in ('a-directory', 'a-file', 'a-link', 'a-dangling-link'):
            with self.subTest(name=name), self.assertRaisesRegex(team.RunError, 'already exists'):
                team.init_run(parent / name, 'claude-sonnet-5-5', 'run_trial', pools())
        self.assertEqual(os.listdir(parent / 'a-directory'), [])

    def test_refuses_a_parent_with_another_name(self):
        with self.assertRaisesRegex(team.RunError, 'named "agent-team"'):
            team.init_run(self.root / 'other' / 'run-1', 'claude-sonnet-5-5', 'run_trial', pools())
        self.assertFalse((self.root / 'other').exists())

    def test_refuses_a_symbolic_link_for_the_other_commands(self):
        self.init()
        link = self.root / 'agent-team' / 'link'
        link.symlink_to(self.run_dir)
        for call in (lambda: team.start_run(link, 'edit', 'claude-sonnet-5-5', pools(), find=ALL_FOUND),
                     lambda: team.finish_run(link, 1, 'done', pools(), self.records),
                     lambda: team.close_run(link, False, pools(), self.records)):
            with self.assertRaisesRegex(team.RunError, 'symbolic link'):
                call()
        self.assertTrue((self.run_dir / 'state.json').exists())

    def test_creates_nothing_when_the_orchestrator_needs_the_user(self):
        code, text = team.init_run(self.run_dir, 'claude-sonnet-5-5', 'run_trial', pools(claude=(95, 10)))
        self.assertEqual(code, 3)
        self.assertIn('ASK USER', text)
        self.assertFalse(self.run_dir.parent.exists())

    def test_allow_unknown_lets_an_unknown_claude_pool_start_a_run(self):
        current = {**pools(), 'claude': team._pool(error='orca failed')}
        self.assertEqual(team.init_run(self.run_dir, 'claude-sonnet-5-5', 'run_trial', current)[0], 3)
        self.assertEqual(team.init_run(self.run_dir, 'claude-sonnet-5-5', 'run_trial', current, True)[0], 0)

    def test_gemini_session_starts_even_when_claude_is_unavailable(self):
        current = {**pools(), 'claude': team._pool(error='signed out')}
        self.assertEqual(team.init_run(self.run_dir, 'gemini-4-neon-xhigh', 'run_trial', current)[0], 0)
        self.assertEqual(team.init_run(self.root / 'agent-team' / 'run-2', 'gemini-4-neon-xhigh', 'run_trial',
                                       pools(agy_gemini=(95, 10)))[0], 3)


class StartTests(RunTestCase):
    def test_adds_numbered_workers_with_the_selection_and_the_usage_before(self):
        self.init()
        code, text = self.start('implement', pools(agy_gemini=(11, 22)), round_number=1)
        self.start('edit')
        first, second = self.state()['workers']
        self.assertEqual(code, 0)
        self.assertEqual((first['worker'], first['role'], first['round'], first['agent'], first['model'], first['effort'], first['pool']),
                         (1, 'implement', 1, 'antigravity', 'gemini-helium-high', None, 'agy-gemini'))
        self.assertEqual((second['worker'], second['round'], second['pool']), (2, 0, 'agy-gemini'))
        self.assertEqual(first['session_model'], 'claude-sonnet-5-5')
        self.assertEqual(sorted(first['before']), ['agy-claude', 'agy-gemini', 'claude', 'codex'])
        self.assertEqual(first['before']['agy-gemini']['session'], 11)
        self.assertEqual(sorted(first['before']['claude']), sorted(team.SNAPSHOT_FIELDS))
        self.assertEqual((first['outcome'], first['finished_at'], first['after']), (None, None, None))
        self.assertIn('Worker 1: implement', text)

    def test_stores_the_plan_label_of_the_pool(self):
        self.init()
        current = {**pools(), 'agy-gemini': team._pool(10, 10), 'codex': team._pool(10, 10, 'plus')}
        self.start('code-review', current)
        self.assertEqual(self.state()['workers'][0]['plan'], 'plus')

    def test_with_a_task_it_writes_the_spec_and_prints_the_worker_start_command(self):
        self.init()
        _, text = self.start('implement', task=self.task)
        spec = self.run_dir / 'worker-1.spec.md'
        self.assertEqual(spec.read_text(encoding='utf-8'), team.build_spec('implementer', TASK))
        self.assertIn(f'--spec-file {spec} --task-title "worker-1 implement" --worktree current --agent antigravity '
                      '--model gemini-helium-high', text)
        self.assertNotIn('--effort', text)
        _, text = self.start('implement-hard', task=self.task)
        spec2 = self.run_dir / 'worker-2.spec.md'
        self.assertEqual(spec2.read_text(encoding='utf-8'), team.build_spec('implementer', TASK))
        self.assertIn(f'--spec-file {spec2} --task-title "worker-2 implement-hard" --worktree current --agent antigravity '
                      '--model gemini-4-neon-high', text)
        self.assertNotIn('--effort', text)
        _, text = self.start('edit', task=self.task)
        self.assertTrue(text.rstrip().endswith('--agent antigravity --model gemini-helium-high'))
        self.assertNotIn('--effort', text)
        self.assertIn('worker-3.spec.md', text)

    def test_reviewer_roles_use_the_reviewer_rules(self):
        self.init()
        self.start('plan-review', task=self.task)
        self.assertIn('# Role: reviewer', (self.run_dir / 'worker-1.spec.md').read_text(encoding='utf-8'))
        self.start('detailed-code-review', task=self.task)
        self.assertIn('# Role: reviewer', (self.run_dir / 'worker-2.spec.md').read_text(encoding='utf-8'))

    def test_without_a_task_it_prints_no_command(self):
        self.init()
        self.assertNotIn('worker-start', self.start('edit')[1])
        self.assertEqual(len(list(self.run_dir.glob('worker-*'))), 0)

    def test_a_task_that_spec_refuses_records_nothing(self):
        self.init()
        self.task.write_text(TASK.replace('## Verify', '## Checks'), encoding='utf-8')
        with self.assertRaisesRegex(team.RunError, 'missing section "## Verify"'):
            self.start('edit', task=self.task)
        with self.assertRaisesRegex(team.RunError, 'task file cannot be read'):
            self.start('edit', task=self.root / 'missing.md')
        self.assertEqual(self.state()['workers'], [])
        self.assertEqual(list(self.run_dir.glob('worker-*')), [])

    def test_a_role_or_orchestrator_that_needs_the_user_records_nothing(self):
        self.init()
        for current in (pools(agy_gemini=(95, 10)), pools(claude=(95, 10))):
            code, text = self.start('edit', current)
            self.assertEqual(code, 3)
            self.assertIn('ASK USER', text)
        self.assertEqual(self.state()['workers'], [])

    def test_unknown_usage_needs_the_flag(self):
        self.init()
        current = {**pools(), 'agy-gemini': team._pool(error='agy failed')}
        self.assertEqual(self.start('edit', current)[0], 3)
        self.assertEqual(self.start('edit', current, allow_unknown=True)[0], 0)

    def test_a_missing_cli_records_nothing(self):
        self.init()
        with self.assertRaisesRegex(team.RunError, 'Not found on PATH: agy'):
            self.start('edit', find=lambda command: None if command == 'agy' else command)
        with mock.patch.dict(os.environ, {'ORCA_CLI_COMMAND': 'other-orca'}), \
                self.assertRaisesRegex(team.RunError, 'Not found on PATH: orca'):
            self.start('edit', find=lambda command: None if command == 'other-orca' else command)
        self.assertEqual(self.state()['workers'], [])

    def test_the_agent_cli_depends_on_the_agent(self):
        self.init()
        asked = []
        self.start('edit', find=lambda command: asked.append(command) or command)
        self.start('plan-review', find=lambda command: asked.append(command) or command)
        self.assertEqual(asked, ['orca', 'agy', 'orca', 'codex'])

    def test_refuses_orchestrate_and_a_directory_without_state(self):
        self.init()
        with self.assertRaisesRegex(team.RunError, 'Unknown role'):
            self.start('orchestrate')
        (self.run_dir / 'state.json').unlink()
        with self.assertRaisesRegex(team.RunError, 'cannot be read'):
            self.start('edit')


class StartChoiceTests(RunTestCase):
    SONNET = 'claude-sonnet-5-5'
    FABLE = 'claude-fable-5-2'

    def choose(self, role, agent, model, effort=None, current=None, **options):
        return self.start(role, current, **{'agent': agent, 'model': model, 'effort': effort, **options})

    def test_a_user_choice_is_recorded_and_printed_and_a_table_choice_says_table(self):
        self.init()
        code, text = self.choose('implement', 'antigravity', 'claude-sonnet-5-5-high', task=self.task)
        self.start('edit')
        chosen, table = self.state()['workers']
        self.assertEqual(code, 0)
        self.assertEqual((chosen['source'], chosen['agent'], chosen['model'], chosen['effort'], chosen['pool'], chosen['plan']),
                         ('user', 'antigravity', 'claude-sonnet-5-5-high', None, 'agy-claude', None))
        self.assertEqual((table['source'], table['model']), ('table', 'gemini-helium-high'))
        self.assertIn('Source: user', text)
        self.assertIn('implement: the user chose antigravity claude-sonnet-5-5-high, so the role table was not used.', text)
        self.assertTrue(text.rstrip().endswith('--agent antigravity --model claude-sonnet-5-5-high'))

    def test_the_pool_comes_from_the_agent_and_the_model_prefix(self):
        for agent, model, pool in (('claude', 'claude-opus-5-6', 'claude'), ('codex', 'gpt-6.2-sol', 'codex'),
                                   ('antigravity', 'gemini-4-neon-medium', 'agy-gemini'),
                                   ('antigravity', 'claude-sonnet-5-5-high', 'agy-claude'),
                                   ('antigravity', 'gpt-6.2-sol-high', 'agy-claude')):
            with self.subTest(agent=agent, model=model):
                self.assertEqual(team.user_candidate(agent, model, None)[3], pool)
                self.run_dir = self.root / 'agent-team' / f'run-{model}'
                self.init()
                self.assertEqual(self.choose('edit', agent, model, current={**pools(), pool: team._pool(10, 95)})[0], 3)
                full = {name: team._pool(95, 95) for name in pools() if name not in (pool, 'claude')}
                self.assertEqual(self.choose('edit', agent, model, current={**pools(), **full})[0], 0)

    def test_an_antigravity_model_without_a_known_prefix_records_nothing(self):
        self.init()
        with self.assertRaisesRegex(team.RunError, 'No quota pool is known for the Antigravity model'):
            self.choose('edit', 'antigravity', 'mystery-model')
        self.assertEqual(self.state()['workers'], [])

    def test_a_user_choice_starts_a_role_that_the_table_cannot_start(self):
        self.init()
        current = pools(agy_gemini=(95, 10))
        code, text = self.start('edit', current)
        self.assertEqual((code, 'edit            ASK USER' in text), (3, True))
        code, text = self.choose('edit', 'codex', 'gpt-6.2-sol', 'high', current)
        self.assertEqual(code, 0, text)
        notes = [line for line in text.splitlines() if line.startswith('- edit:')]
        self.assertEqual(len(notes), 1)
        self.assertNotIn('ask the user', notes[0])
        self.assertEqual(self.state()['workers'][0]['model'], 'gpt-6.2-sol')

    def test_a_chosen_pool_at_the_stop_limit_in_either_window_records_nothing(self):
        self.init()
        for current in (pools(codex=(90, 10)), pools(codex=(10, 90)), pools(codex=(95, 95))):
            with self.subTest(current=current['codex']):
                code, text = self.choose('edit', 'codex', 'gpt-6.2-sol', current=current)
                self.assertEqual(code, 3)
                self.assertIn('ASK USER', text)
                self.assertIn('gpt-6.2-sol skipped because codex', text)
        self.assertEqual(self.state()['workers'], [])

    def test_a_chosen_pool_between_the_economy_and_stop_limits_is_allowed(self):
        self.init()
        self.assertEqual(self.choose('edit', 'codex', 'gpt-6.2-sol', current=pools(codex=(89, 75)))[0], 0)
        self.assertEqual(self.state()['workers'][0]['source'], 'user')

    def test_an_unknown_chosen_pool_needs_the_flag_but_a_known_full_window_never_passes(self):
        self.init()
        unknown = {**pools(), 'codex': team._pool(error='orca failed')}
        code, text = self.choose('edit', 'codex', 'gpt-6.2-sol', current=unknown)
        self.assertEqual(code, 3)
        self.assertIn('--allow-unknown', text)
        self.assertEqual(self.choose('edit', 'codex', 'gpt-6.2-sol', current=unknown, allow_unknown=True)[0], 0)
        half = {**pools(), 'codex': team._pool(10, None)}
        self.assertEqual(self.choose('edit', 'codex', 'gpt-6.2-sol', current=half)[0], 3)
        full = {**pools(), 'codex': team._pool(95, None)}
        self.assertEqual(self.choose('edit', 'codex', 'gpt-6.2-sol', current=full, allow_unknown=True)[0], 3)
        self.assertEqual(len(self.state()['workers']), 1)

    def test_a_chosen_claude_fable_model_is_checked_against_the_fable_window(self):
        self.init()
        for allow in (False, True):
            code, text = self.choose('implement', 'claude', self.FABLE, 'high', with_claude(fable_weekly=90), allow_unknown=allow)
            self.assertEqual(code, 3)
            self.assertIn('Fable weekly usage is 90%', text)
        self.assertEqual(self.choose('implement', 'claude', self.FABLE, 'high', with_claude(fable_weekly=89))[0], 0)
        self.assertEqual(self.choose('implement', 'claude', self.FABLE + '[1m]', 'high', with_claude(fable_weekly=95))[0], 3)
        self.assertEqual(len(self.state()['workers']), 1)

    def test_a_fable_window_without_a_number_needs_the_flag_and_no_window_is_fine(self):
        self.init()
        broken = with_claude(fable_weekly=None)
        code, text = self.choose('implement', 'claude', self.FABLE, current=broken)
        self.assertEqual(code, 3)
        self.assertIn('Fable weekly usage is unknown', text)
        self.assertEqual(self.choose('implement', 'claude', self.FABLE, current=broken, allow_unknown=True)[0], 0)
        self.assertEqual(self.choose('implement', 'claude', self.FABLE, current=with_claude(fable_window=False, fable_weekly=None))[0], 0)

    def test_a_fable_model_under_antigravity_and_another_claude_model_skip_the_fable_window(self):
        self.init()
        current = {**with_claude(fable_weekly=95), 'agy-claude': team._pool(10, 10, fable_window=True, fable_weekly=95)}
        self.assertEqual(self.choose('implement', 'antigravity', 'claude-fable-5-2-high', current=current)[0], 0)
        self.assertEqual(self.choose('implement', 'claude', 'claude-opus-5-6', current=current)[0], 0)

    def test_a_blocked_orchestrator_stops_start_also_with_a_user_choice(self):
        self.init()
        code, text = self.choose('edit', 'codex', 'gpt-6.2-sol', current=pools(claude=(95, 10)))
        self.assertEqual(code, 3)
        self.assertIn('orchestrate     ASK USER', text)
        self.assertEqual(self.state()['workers'], [])

    def test_a_missing_cli_of_the_chosen_agent_records_nothing(self):
        self.init()
        with self.assertRaisesRegex(team.RunError, 'Not found on PATH: codex'):
            self.choose('edit', 'codex', 'gpt-6.2-sol', find=lambda command: None if command == 'codex' else command)
        self.assertEqual(self.state()['workers'], [])

    def test_the_command_refuses_a_wrong_combination_of_the_flags_with_exit_code_2(self):
        run = str(self.run_dir)
        self.call('init', run, '--session-model', self.SONNET, '--orca-run', 'run_trial')
        base = ('start', run, 'edit', '--session-model', self.SONNET)
        for flags in (('--agent', 'codex'), ('--model', 'gpt-6.2-sol'), ('--effort', 'high'),
                      ('--model', 'gpt-6.2-sol', '--effort', 'high'),
                      ('--agent', 'antigravity', '--model', 'gemini-4-neon-medium', '--effort', 'high'),
                      ('--agent', 'cursor', '--model', 'gpt-6.2-sol'),
                      ('--agent', 'codex', '--model', 'gpt-6.2-sol', '--effort', 'extreme'),
                      ('--agent', 'claude', '--model', 'fable'),
                      ('--agent', 'codex', '--model', 'gpt 6.2'), ('--agent', 'codex', '--model', '-gpt'),
                      ('--agent', 'codex', '--model', 'gpt;ls'), ('--agent', 'codex', '--model', '')):
            with self.subTest(flags=flags):
                self.assertEqual(self.call(*base, *flags)[0], 2)
        self.assertEqual(self.state()['workers'], [])
        self.assertEqual(self.call(*base, '--agent', 'codex', '--model', 'gpt-6.2-sol')[0], 0)

    def test_the_command_passes_the_whole_model_id_and_the_effort_to_orca(self):
        run = str(self.run_dir)
        self.call('init', run, '--session-model', self.SONNET, '--orca-run', 'run_trial')
        flags = ('start', run, 'implement', '--session-model', self.SONNET, '--task', str(self.task),
                 '--agent', 'claude', '--model', 'claude-fable-5-2[1m]')
        code, out, _ = self.call(*flags, '--effort', 'high', current=with_claude(fable_weekly=20))
        words = shlex.split(out.splitlines()[-1])
        self.assertEqual(code, 0, out)
        self.assertEqual(words[words.index('--model'):], ['--model', 'claude-fable-5-2[1m]', '--effort', 'high'])
        self.assertIn("--model 'claude-fable-5-2[1m]' --effort high", out)
        self.assertEqual(self.state()['workers'][0]['effort'], 'high')
        code, out, _ = self.call(*flags, current=with_claude(fable_weekly=20))
        self.assertEqual(code, 0, out)
        self.assertNotIn('--effort', out)
        self.assertIn('Effort: -', out)
        self.assertEqual(self.state()['workers'][1]['effort'], None)

    def test_the_record_line_carries_the_source(self):
        self.init()
        self.choose('edit', 'codex', 'gpt-6.2-sol', 'high')
        self.start('edit')
        self.finish(1)
        self.finish(2)
        first, second = self.lines()
        self.assertEqual((first['source'], second['source']), ('user', 'table'))
        self.assertEqual(list(first), list(team.RECORD_FIELDS))

    def test_a_user_choice_keeps_the_plan_label_of_its_pool_in_the_state_and_the_record(self):
        self.init()
        current = {**pools(), 'codex': team._pool(10, 10, 'plus')}
        self.choose('edit', 'codex', 'gpt-6.2-sol', 'high', current)
        self.finish(1)
        self.assertEqual((self.state()['workers'][0]['source'], self.state()['workers'][0]['plan']), ('user', 'plus'))
        self.assertEqual(self.lines()[0]['plan'], 'plus')

    def test_a_worker_without_a_source_is_valid_and_keeps_its_old_record_line(self):
        self.init()
        self.start('edit')
        self.finish(1)
        state = self.state()
        del state['workers'][0]['source']
        (self.run_dir / 'state.json').write_text(json.dumps(state), encoding='utf-8')
        old = {key: value for key, value in self.lines()[0].items() if key != 'source'}
        self.records.write_text(json.dumps(old) + '\n', encoding='utf-8')
        self.assertIn('already there', self.finish(1)[1])
        self.assertEqual(team.close_run(self.run_dir, False, pools(), self.records)[0], 0)
        self.assertEqual(self.lines(), [old])


class FinishTests(RunTestCase):
    def test_saves_the_end_in_state_and_appends_one_exact_record_line(self):
        self.init()
        self.start('code-review', pools(codex=(30, 40)))
        code, _ = self.finish(1, 'done', pools(codex=(35, 41)), findings=4, accepted=3, rejected=1)
        worker = self.state()['workers'][0]
        (record,) = self.lines()
        self.assertEqual(code, 0)
        self.assertEqual((worker['outcome'], worker['findings']), ('done', 4))
        self.assertEqual(list(record), list(team.RECORD_FIELDS))
        self.assertEqual((record['run_id'], record['worker'], record['role'], record['round'], record['agent'],
                          record['model'], record['effort'], record['pool'], record['plan'], record['session_model']),
                         (self.state()['run_id'], 1, 'code-review', 0, 'codex', 'gpt-6.2-sol', 'high', 'codex', None,
                          'claude-sonnet-5-5'))
        self.assertEqual((record['outcome'], record['findings'], record['accepted'], record['rejected']), ('done', 4, 3, 1))
        self.assertEqual((record['before']['codex']['session'], record['after']['codex']['session']), (30, 35))
        self.assertEqual(sorted(record['after']['claude']), sorted(team.SNAPSHOT_FIELDS))
        for key in ('started_at', 'finished_at'):
            self.assertRegex(record[key], r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$')
        self.assertNotIn(str(self.root), self.records.read_text(encoding='utf-8'))

    def test_two_workers_that_finish_in_reverse_order_get_the_right_records(self):
        self.init()
        self.start('edit', pools(agy_gemini=(1, 1)))
        self.start('code-review', pools(codex=(2, 2)))
        self.finish(2, 'quota', pools(codex=(50, 50)))
        self.finish(1, 'done', pools(agy_gemini=(9, 9)))
        second, first = self.lines()
        self.assertEqual((second['worker'], second['outcome'], second['before']['codex']['session'],
                          second['after']['codex']['session']), (2, 'quota', 2, 50))
        self.assertEqual((first['worker'], first['outcome'], first['before']['agy-gemini']['session'],
                          first['after']['agy-gemini']['session']), (1, 'done', 1, 9))

    def test_a_repeated_finish_writes_no_second_line_and_keeps_the_first_end(self):
        self.init()
        self.start('edit')
        self.finish(1, 'done', pools(agy_gemini=(9, 9)), findings=2)
        first = self.state()['workers'][0]
        code, text = self.finish(1, 'done', pools(agy_gemini=(70, 70)))
        self.assertEqual(code, 0)
        self.assertIn('already there', text)
        self.assertEqual(len(self.lines()), 1)
        self.assertEqual(self.state()['workers'][0], first)

    def test_a_repeated_finish_writes_the_line_that_a_crash_left_out(self):
        self.init()
        self.start('edit')
        self.finish(1)
        self.records.unlink()
        self.finish(1)
        self.assertEqual(len(self.lines()), 1)

    def test_a_different_outcome_or_an_unknown_worker_is_refused(self):
        self.init()
        self.start('edit')
        self.finish(1, 'done')
        with self.assertRaisesRegex(team.RunError, 'already finished with the outcome done'):
            self.finish(1, 'failed')
        with self.assertRaisesRegex(team.RunError, 'Worker 7 is not in this run'):
            self.finish(7)
        self.assertEqual(len(self.lines()), 1)

    def test_a_half_written_last_line_does_not_damage_the_new_line(self):
        self.init()
        self.start('edit')
        self.records.parent.mkdir(parents=True)
        self.records.write_text('{"run_id": "old", "wor', encoding='utf-8')
        self.finish(1)
        lines = self.records.read_text(encoding='utf-8').splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(json.loads(lines[1])['worker'], 1)

    def test_a_complete_last_line_gets_no_blank_line(self):
        self.init()
        self.start('edit')
        self.records.parent.mkdir(parents=True)
        self.records.write_text('{"run_id": "old", "worker": 1}\n', encoding='utf-8')
        self.finish(1)
        self.assertEqual(len(self.records.read_text(encoding='utf-8').splitlines()), 2)

    def test_a_line_of_another_run_with_the_same_worker_number_does_not_hide_the_new_line(self):
        self.init()
        self.start('edit')
        self.records.parent.mkdir(parents=True)
        self.records.write_text('{"run_id": "other", "worker": 1}\n', encoding='utf-8')
        self.finish(1)
        self.assertEqual(len(self.lines()), 2)


class CloseTests(RunTestCase):
    def test_refuses_unfinished_workers_and_keeps_the_directory(self):
        self.init()
        self.start('edit')
        self.start('edit')
        self.start('edit')
        self.finish(2)
        with self.assertRaisesRegex(team.RunError, 'not finished: 1, 3'):
            team.close_run(self.run_dir, False, pools(), self.records)
        self.assertTrue(self.run_dir.exists())

    def test_abandon_records_the_unfinished_workers_and_deletes_the_directory(self):
        self.init()
        self.start('edit', pools(agy_gemini=(1, 1)))
        self.start('edit')
        self.finish(2, 'failed')
        code, _ = team.close_run(self.run_dir, True, pools(agy_gemini=(8, 8)), self.records)
        self.assertEqual(code, 0)
        self.assertFalse(self.run_dir.exists())
        by_worker = {line['worker']: line for line in self.lines()}
        self.assertEqual((by_worker[1]['outcome'], by_worker[2]['outcome']), ('abandoned', 'failed'))
        self.assertEqual((by_worker[1]['before']['agy-gemini']['session'], by_worker[1]['after']['agy-gemini']['session']), (1, 8))

    def test_writes_the_record_lines_that_are_missing_and_no_more(self):
        self.init()
        self.start('edit')
        self.start('edit')
        self.finish(1)
        self.finish(2)
        self.records.write_text(self.records.read_text(encoding='utf-8').splitlines()[0] + '\n', encoding='utf-8')
        team.close_run(self.run_dir, False, pools(), self.records)
        self.assertEqual(sorted(line['worker'] for line in self.lines()), [1, 2])
        self.assertFalse(self.run_dir.exists())

    def test_a_run_without_workers_closes_and_writes_no_file(self):
        self.init()
        team.close_run(self.run_dir, False, pools(), self.records)
        self.assertFalse(self.run_dir.exists())
        self.assertFalse(self.records.exists())

    def test_refuses_a_directory_without_a_valid_state_file(self):
        bad_states = (None, 'not json', '[]', '{"version": 1}', '{"version": 1, "run_id": "", "workers": []}',
                      '{"version": 1, "run_id": "abc"}', '{"version": 1, "run_id": "abc", "workers": [1]}',
                      '{"version": 2, "run_id": "abc", "workers": []}')
        for text in bad_states:
            with self.subTest(text=text):
                self.run_dir.mkdir(parents=True, exist_ok=True)
                (self.run_dir / 'keep.txt').write_text('x', encoding='utf-8')
                state = self.run_dir / 'state.json'
                if state.exists():
                    state.unlink()
                if text is not None:
                    state.write_text(text, encoding='utf-8')
                with self.assertRaises(team.RunError):
                    team.close_run(self.run_dir, True, pools(), self.records)
                self.assertTrue((self.run_dir / 'keep.txt').exists())

    def test_refuses_a_parent_with_another_name(self):
        other = self.root / 'other' / 'run-1'
        other.mkdir(parents=True)
        (other / 'state.json').write_text('{"version": 1, "run_id": "abc", "workers": []}', encoding='utf-8')
        with self.assertRaisesRegex(team.RunError, 'named "agent-team"'):
            team.close_run(other, True, pools(), self.records)
        self.assertTrue(other.exists())


class StateFileTests(RunTestCase):
    def test_write_leaves_only_state_json_and_replaces_the_old_file(self):
        self.init()
        state = self.state()
        state['orca_run'] = 'changed'
        team.write_state(self.run_dir, state)
        self.assertEqual(os.listdir(self.run_dir), ['state.json'])
        self.assertEqual(self.state()['orca_run'], 'changed')

    def test_a_failed_write_keeps_the_old_state(self):
        self.init()
        before = (self.run_dir / 'state.json').read_text(encoding='utf-8')
        with mock.patch.object(team.json, 'dump', side_effect=OSError('disk full')), self.assertRaises(OSError):
            team.write_state(self.run_dir, {'version': 1})
        self.assertEqual((self.run_dir / 'state.json').read_text(encoding='utf-8'), before)
        self.assertEqual(os.listdir(self.run_dir), ['state.json'])


class RunSafetyTests(RunTestCase):
    def make_run(self, workers=1):
        self.init()
        for _ in range(workers):
            self.start('edit')
        (self.run_dir / 'keep.txt').write_text('x', encoding='utf-8')

    def write_state(self, change):
        state = self.state()
        change(state)
        (self.run_dir / 'state.json').write_text(json.dumps(state), encoding='utf-8')

    def assert_untouched(self):
        self.assertTrue((self.run_dir / 'keep.txt').exists())
        self.assertTrue((self.run_dir / 'state.json').exists())

    def test_a_linked_agent_team_directory_is_refused_for_every_command(self):
        self.make_run()
        outer = self.root / 'outer'
        outer.mkdir()
        (outer / 'agent-team').symlink_to(self.run_dir.parent)
        linked = outer / 'agent-team' / 'run-1'
        calls = (lambda: team.init_run(outer / 'agent-team' / 'new', 'claude-sonnet-5-5', 'run_trial', pools()),
                 lambda: team.start_run(linked, 'edit', 'claude-sonnet-5-5', pools(), find=ALL_FOUND),
                 lambda: team.finish_run(linked, 1, 'done', pools(), self.records),
                 lambda: team.close_run(linked, True, pools(), self.records))
        for call in calls:
            with self.assertRaisesRegex(team.RunError, 'agent-team" directory is a symbolic link'):
                call()
        self.assert_untouched()
        self.assertFalse((self.run_dir.parent / 'new').exists())

    def test_a_link_above_agent_team_is_allowed(self):
        above = self.root / 'above'
        above.symlink_to(self.root)
        run = above / 'agent-team' / 'run-2'
        self.assertEqual(team.init_run(run, 'claude-sonnet-5-5', 'run_trial', pools())[0], 0)
        self.assertEqual(team.close_run(run, False, pools(), self.records)[0], 0)
        self.assertFalse((self.root / 'agent-team' / 'run-2').exists())

    def test_a_state_file_that_is_a_link_is_refused(self):
        self.make_run()
        real = self.root / 'real-state.json'
        (self.run_dir / 'state.json').rename(real)
        (self.run_dir / 'state.json').symlink_to(real)
        for call in (lambda: team.finish_run(self.run_dir, 1, 'done', pools(), self.records),
                     lambda: team.close_run(self.run_dir, True, pools(), self.records)):
            with self.assertRaisesRegex(team.RunError, 'state.json is a symbolic link'):
                call()
        self.assertTrue(real.exists())
        self.assertTrue((self.run_dir / 'keep.txt').exists())

    def test_a_damaged_state_file_is_refused_and_nothing_is_written_or_deleted(self):
        damages = {
            'worker with only its number': lambda state: state['workers'].__setitem__(0, {'worker': 1}),
            'worker without one field': lambda state: state['workers'][0].pop('outcome'),
            'boolean number': lambda state: state['workers'][0].update(worker=True),
            'number 0': lambda state: state['workers'][0].update(worker=0),
            'negative number': lambda state: state['workers'][0].update(worker=-1),
            'text number': lambda state: state['workers'][0].update(worker='1'),
            'duplicate numbers': lambda state: state['workers'].append(dict(state['workers'][0])),
            'no orca_run': lambda state: state.pop('orca_run'),
            'empty orca_run': lambda state: state.update(orca_run=''),
            'blank orca_run': lambda state: state.update(orca_run='  '),
            'number as orca_run': lambda state: state.update(orca_run=5),
        }
        for name, damage in damages.items():
            with self.subTest(name=name):
                shutil.rmtree(self.run_dir, ignore_errors=True)
                self.make_run()
                self.write_state(damage)
                before = (self.run_dir / 'state.json').read_text(encoding='utf-8')
                for call in (lambda: team.finish_run(self.run_dir, 1, 'done', pools(), self.records),
                             lambda: team.close_run(self.run_dir, True, pools(), self.records),
                             lambda: self.start('edit')):
                    with self.assertRaisesRegex(team.RunError, 'is not a valid state file'):
                        call()
                self.assertEqual((self.run_dir / 'state.json').read_text(encoding='utf-8'), before)
                self.assertTrue((self.run_dir / 'keep.txt').exists())
                self.assertFalse(self.records.exists())

    def test_a_worker_with_only_its_number_gives_exit_code_1_from_the_commands(self):
        self.make_run()
        self.write_state(lambda state: state['workers'].__setitem__(0, {'worker': 1}))
        for argv in (('finish', str(self.run_dir), '1', '--outcome', 'done'), ('close', str(self.run_dir)),
                     ('close', str(self.run_dir), '--abandon')):
            with self.subTest(argv=argv):
                self.assertEqual(self.call(*argv)[0], 1)
        self.assert_untouched()

    def test_init_refuses_an_empty_orca_run_id(self):
        for value in ('', '   '):
            with self.subTest(value=value), self.assertRaisesRegex(team.RunError, 'Orca Run ID'):
                team.init_run(self.run_dir, 'claude-sonnet-5-5', value, pools())
        self.assertFalse(self.run_dir.parent.exists())

    def test_a_failed_first_write_removes_the_new_directory(self):
        with mock.patch.object(team, 'write_state', side_effect=OSError('disk full')), self.assertRaisesRegex(OSError, 'disk full'):
            self.init()
        self.assertFalse(self.run_dir.exists())
        self.init()
        self.assertTrue((self.run_dir / 'state.json').exists())

    def test_a_line_with_the_same_run_and_worker_but_other_content_does_not_count_as_saved(self):
        self.make_run(workers=0)
        self.start('edit')
        run_id = self.state()['run_id']
        self.records.parent.mkdir(parents=True)
        self.records.write_text(json.dumps({'run_id': run_id, 'worker': 1}) + '\n', encoding='utf-8')
        self.finish(1)
        lines = self.lines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[1]['role'], 'edit')

    def test_an_identical_line_is_not_written_twice_and_a_write_is_flushed_to_disk(self):
        self.make_run(workers=0)
        self.start('edit')
        with mock.patch.object(team.os, 'fsync', wraps=os.fsync) as fsync:
            self.finish(1)
            self.assertEqual(fsync.call_count, 2)
            self.finish(1)
            self.assertEqual(fsync.call_count, 2)
        self.assertEqual(len(self.lines()), 1)

    def test_close_flushes_the_record_before_it_deletes_the_directory(self):
        self.make_run(workers=0)
        self.start('edit')
        self.finish(1)
        self.records.unlink()
        order = []
        with mock.patch.object(team.os, 'fsync', side_effect=lambda fd: order.append('fsync')), \
                mock.patch.object(team.shutil, 'rmtree', side_effect=lambda path: order.append('rmtree')):
            team.close_run(self.run_dir, False, pools(), self.records)
        self.assertEqual(order, ['fsync', 'rmtree'])


class OrcaCommandTests(RunTestCase):
    def test_start_prints_the_orca_executable_and_the_run_from_state(self):
        self.init()
        for env, executable in (({'ORCA_CLI_COMMAND': ''}, 'orca'),
                                ({'ORCA_CLI_COMMAND': '/opt/my orca/orca'}, "'/opt/my orca/orca'")):
            with self.subTest(executable=executable), mock.patch.dict(os.environ, env):
                found = []
                text = self.start('edit', task=self.task, find=lambda command: found.append(command) or command)[1]
                self.assertEqual(found[0], env['ORCA_CLI_COMMAND'] or 'orca')
                command = text.splitlines()[-1]
                self.assertTrue(command.startswith(f'{executable} orchestration worker-start --environment local '
                                                   '--run run_trial --spec-file '), command)

    def test_the_run_value_is_quoted(self):
        code, _ = team.init_run(self.run_dir, 'claude-sonnet-5-5', 'run one; x', pools())
        self.assertEqual(code, 0)
        text = self.start('edit', task=self.task)[1]
        self.assertIn("--run 'run one; x' --spec-file", text)

    def test_the_same_helper_serves_the_usage_reader_and_the_checks(self):
        commands = []
        with mock.patch.dict(os.environ, {'ORCA_CLI_COMMAND': 'custom-orca'}), \
                mock.patch.object(team, '_run_json', side_effect=lambda command: commands.append(command) or {}):
            team.read_pools()
        self.assertEqual(commands[0][0], 'custom-orca')
        asked = []
        with mock.patch.dict(os.environ, {'ORCA_CLI_COMMAND': 'custom-orca'}):
            team.run_checks(pools(), lambda command: asked.append(command) or command)
        self.assertEqual(asked[0], 'custom-orca')
        with mock.patch.dict(os.environ, {'ORCA_CLI_COMMAND': ''}):
            self.assertEqual(team.orca_command(), 'orca')


class CancelledOutcomeTests(RunTestCase):
    def test_a_cancelled_entry_is_recorded_and_lets_close_run_without_abandon(self):
        self.init()
        self.start('edit')
        self.start('code-review')
        self.finish(1, 'cancelled')
        self.finish(2, 'done')
        self.assertEqual({line['worker']: line['outcome'] for line in self.lines()}, {1: 'cancelled', 2: 'done'})
        self.assertEqual(team.close_run(self.run_dir, False, pools(), self.records)[0], 0)
        self.assertFalse(self.run_dir.exists())

    def test_the_command_accepts_cancelled_and_still_refuses_abandoned(self):
        self.init()
        self.start('edit')
        self.assertEqual(self.call('finish', str(self.run_dir), '1', '--outcome', 'cancelled')[0], 0)
        self.assertEqual(self.call('finish', str(self.run_dir), '1', '--outcome', 'abandoned')[0], 2)
        self.assertEqual(self.call('finish', str(self.run_dir), '1', '--outcome', 'done')[0], 1)


class RunCommandTests(RunTestCase):
    def test_a_whole_run_through_the_commands(self):
        run = str(self.run_dir)
        self.assertEqual(self.call('init', run, '--session-model', 'claude-sonnet-5-5', '--orca-run', 'run_trial')[0], 0)
        code, out, _ = self.call('start', run, 'edit', '--session-model', 'claude-sonnet-5-5', '--task', str(self.task))
        self.assertEqual(code, 0)
        self.assertIn('orca orchestration worker-start', out)
        self.assertEqual(self.call('finish', run, '1', '--outcome', 'done', '--findings', '2')[0], 0)
        self.assertEqual(self.call('finish', run, '1', '--outcome', 'done')[0], 0)
        self.assertEqual(len(self.lines()), 1)
        self.assertEqual(self.call('close', run)[0], 0)
        self.assertFalse(self.run_dir.exists())

    def test_exit_codes(self):
        run = str(self.run_dir)
        self.call('init', run, '--session-model', 'claude-sonnet-5-5', '--orca-run', 'run_trial')
        self.assertEqual(self.call('init', run, '--session-model', 'claude-sonnet-5-5', '--orca-run', 'run_trial')[0], 1)
        self.assertEqual(self.call('start', run, 'edit', '--session-model', 'claude-sonnet-5-5', current=pools(claude=(95, 1)))[0], 3)
        self.assertEqual(self.call('start', run, 'orchestrate', '--session-model', 'claude-sonnet-5-5')[0], 2)
        self.assertEqual(self.call('start', run, 'edit', '--session-model', 'fable')[0], 2)
        self.assertEqual(self.call('start', run, 'edit', '--session-model', 'claude-sonnet-5-5', '--round', '-1')[0], 2)
        self.assertEqual(self.call('finish', run, '9', '--outcome', 'done')[0], 1)
        self.assertEqual(self.call('finish', run, '1', '--outcome', 'abandoned')[0], 2)
        self.assertEqual(self.call('close', str(self.root / 'nowhere' / 'run'))[0], 1)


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


if __name__ == '__main__':
    unittest.main()
