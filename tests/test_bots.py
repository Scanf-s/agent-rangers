"""Tests for generating and syncing Orca bot SOUL.md files."""

from __future__ import annotations

import importlib.util
import re
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location('bots', REPO / 'bots.py')
bots = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bots)


class BotsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name).resolve()
        self.home = self.root / 'home'
        self.bots_dir = self.home / '.orca' / 'bots'
        self.bots_dir.mkdir(parents=True)

    def tearDown(self):
        self._tmp.cleanup()

    def make_bot(self, slug: str, soul: str = 'old soul\n') -> Path:
        folder = self.bots_dir / slug
        folder.mkdir()
        (folder / 'SOUL.md').write_text(soul, encoding='utf-8')
        return folder

    def test_models_come_from_team_py_and_split_antigravity_effort(self):
        by_slug = {spec.slug: bots.bot_model(spec) for spec in bots.BOTS}
        self.assertEqual(by_slug['orchestrator'], ('antigravity', 'gemini-helium', 'high'))
        self.assertEqual(by_slug['plan-reviewer'], ('codex', 'gpt-6.3-astra', 'high'))
        self.assertEqual(by_slug['implementer'], ('antigravity', 'gemini-helium', 'high'))
        self.assertEqual(by_slug['hard-implementer'], ('antigravity', 'gemini-4-neon', 'high'))
        self.assertEqual(by_slug['code-reviewer'], ('codex', 'gpt-6.2-sol', 'high'))
        self.assertEqual(by_slug['detailed-code-reviewer'], ('claude', 'claude-opus-5-6', 'xhigh'))
        self.assertEqual(by_slug['document-editor'], ('antigravity', 'gemini-helium', 'high'))

    def test_permissions_match_role_mode(self):
        for spec in bots.BOTS:
            text = bots.render_soul(spec)
            with self.subTest(bot=spec.slug):
                self.assertIn('# Rules for every agent', text)
                if spec.mode == 'read-only':
                    self.assertIn('Read and report only.', text)
                    self.assertIn('# Role: reviewer', text)
                elif spec.mode == 'write':
                    self.assertIn('create local commits inside the assigned worktree', text)
                    self.assertIn('Never push, merge, rebase', text)
                else:
                    self.assertIn('## Workflow', text)
                    self.assertIn('do not switch automatically to `Detailed Code Reviewer`', text)
                    self.assertIn('up to two fix rounds', text)

    def test_generated_souls_have_no_em_dash_or_middle_dot_outside_code(self):
        for spec in bots.BOTS:
            text = re.sub(r'`[^`\n]*`', '', bots.render_soul(spec))
            with self.subTest(bot=spec.slug):
                self.assertNotIn('\u2014', text)
                self.assertNotIn('\u00b7', text)

    def test_dry_run_does_not_write_and_missing_bots_are_skipped(self):
        folder = self.make_bot('orchestrator', 'old\n')
        actions = bots.sync_bots(self.bots_dir, self.home, apply=False)
        self.assertEqual((folder / 'SOUL.md').read_text(encoding='utf-8'), 'old\n')
        self.assertTrue(any(action.startswith('write') for action in actions))
        self.assertTrue(any(action.startswith('skip') and 'plan-reviewer' in action for action in actions))

    def test_apply_backs_up_old_soul_and_is_repeatable(self):
        folder = self.make_bot('implementer', 'old implementer soul\n')
        (folder / 'bot.json').write_text('{"keep": true}\n', encoding='utf-8')
        bots.sync_bots(self.bots_dir, self.home, apply=True)
        expected = bots.render_soul(next(spec for spec in bots.BOTS if spec.slug == 'implementer'))
        self.assertEqual((folder / 'SOUL.md').read_text(encoding='utf-8'), expected)
        self.assertEqual((folder / 'bot.json').read_text(encoding='utf-8'), '{"keep": true}\n')
        backups = list(bots.backup_root(self.home).glob('*/implementer/SOUL.md'))
        self.assertEqual([path.read_text(encoding='utf-8') for path in backups], ['old implementer soul\n'])

        second = bots.sync_bots(self.bots_dir, self.home, apply=True)
        self.assertIn(f'unchanged  {folder / "SOUL.md"}', second)

    def test_bot_set_command_quotes_spaces(self):
        spec = next(spec for spec in bots.BOTS if spec.slug == 'plan-reviewer')
        self.assertEqual(
            bots.bot_set_command(spec),
            "orca bot set --bot 'Plan Reviewer' --agent codex --model gpt-6.3-astra --effort high",
        )


if __name__ == '__main__':
    unittest.main()
