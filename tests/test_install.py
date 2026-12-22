"""Tests for linking the skill and registering it in Antigravity in a home directory."""

import importlib.util
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location('install', REPO / 'install.py')
install = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(install)


class InstallTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.home = Path(self._tmp.name).resolve()
        self.skill = self.home / '.claude' / 'skills' / 'agent-team'
        self.agy = self.home / '.gemini' / 'config' / 'skills.json'
        self.entry = {'path': str(REPO / 'skills')}

    def tearDown(self):
        self._tmp.cleanup()

    def write_agy(self, data):
        self.agy.parent.mkdir(parents=True)
        self.agy.write_text(json.dumps(data), encoding='utf-8')

    def read_agy(self):
        return json.loads(self.agy.read_text(encoding='utf-8'))

    def test_fresh_install_adds_both_entries_and_is_repeatable(self):
        install.install(self.home)
        self.assertEqual(self.skill.resolve(), REPO / 'skills' / 'agent-team')
        self.assertEqual(self.read_agy(), {'entries': [self.entry]})
        self.assertTrue((self.skill / 'SKILL.md').is_file())
        self.assertEqual(install.install(self.home), [f'unchanged  {self.skill}', f'unchanged  {self.agy}'])

    def test_antigravity_file_keeps_other_entries_and_keys(self):
        other = {'path': '/other/skills'}
        self.write_agy({'version': 1, 'entries': [other]})
        install.install(self.home)
        self.assertEqual(self.read_agy(), {'version': 1, 'entries': [other, self.entry]})
        install.uninstall(self.home)
        self.assertEqual(self.read_agy(), {'version': 1, 'entries': [other]})

    def test_unreadable_antigravity_file_fails_before_any_change(self):
        self.agy.parent.mkdir(parents=True)
        for content in ('{', '[]', '{"entries": {}}'):
            with self.subTest(content=content):
                self.agy.write_text(content, encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'Cannot read'):
                    install.install(self.home)
                self.assertEqual(self.agy.read_text(encoding='utf-8'), content)
                self.assertFalse(self.skill.is_symlink())

    def test_existing_skill_moves_to_a_backup_outside_the_skills_folder(self):
        self.skill.mkdir(parents=True)
        (self.skill / 'SKILL.md').write_text('old skill', encoding='utf-8')
        install.install(self.home)
        backups = list(install.backup_root(self.home).glob('*/agent-team/SKILL.md'))
        self.assertEqual([path.read_text(encoding='utf-8') for path in backups], ['old skill'])
        self.assertEqual(sorted(path.name for path in self.skill.parent.iterdir()), ['agent-team'])
        self.assertTrue(self.skill.is_symlink())

    def test_each_run_keeps_its_own_backup(self):
        for content in ('first', 'second'):
            if self.skill.is_symlink():
                self.skill.unlink()
            self.skill.mkdir(parents=True)
            (self.skill / 'SKILL.md').write_text(content, encoding='utf-8')
            install.install(self.home)
        backups = sorted(path.read_text(encoding='utf-8')
                         for path in install.backup_root(self.home).glob('*/agent-team/SKILL.md'))
        self.assertEqual(backups, ['first', 'second'])

    def test_blocked_parent_fails_before_any_change(self):
        (self.home / '.gemini').write_text('not a folder', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'is not a directory'):
            install.install(self.home)
        self.assertFalse(self.skill.exists() or self.skill.is_symlink())
        with redirect_stderr(io.StringIO()) as error:
            self.assertEqual(install.main(['--home', str(self.home)]), 1)
        self.assertIn('Install failed', error.getvalue())

    def test_failed_link_restores_the_original_entry(self):
        self.skill.mkdir(parents=True)
        (self.skill / 'SKILL.md').write_text('old skill', encoding='utf-8')
        with patch.object(install.Path, 'symlink_to', side_effect=OSError('no permission')):
            with self.assertRaises(OSError):
                install.install(self.home)
        self.assertFalse(self.skill.is_symlink())
        self.assertEqual((self.skill / 'SKILL.md').read_text(encoding='utf-8'), 'old skill')

    def test_failed_registration_rolls_back_the_link(self):
        self.skill.mkdir(parents=True)
        (self.skill / 'SKILL.md').write_text('old skill', encoding='utf-8')
        self.write_agy({'entries': []})
        with patch.object(install.os, 'replace', side_effect=PermissionError('no permission')):
            with self.assertRaises(PermissionError):
                install.install(self.home)
        self.assertFalse(self.skill.is_symlink())
        self.assertEqual((self.skill / 'SKILL.md').read_text(encoding='utf-8'), 'old skill')
        self.assertEqual(self.read_agy(), {'entries': []})
        self.assertEqual([path.name for path in self.agy.parent.iterdir()], ['skills.json'])

    def test_rollback_keeps_a_link_that_another_process_created(self):
        self.skill.mkdir(parents=True)
        (self.skill / 'SKILL.md').write_text('old skill', encoding='utf-8')
        other = self.home / 'other'
        other.mkdir()
        real_symlink_to = install.Path.symlink_to

        def lose_the_race(path, *args, **kwargs):
            real_symlink_to(path, other, target_is_directory=True)
            raise FileExistsError(f'File exists: {path}')

        with patch.object(install.Path, 'symlink_to', lose_the_race):
            with self.assertRaises(FileExistsError):
                install.install(self.home)
        self.assertEqual(self.skill.resolve(), other)
        backups = list(install.backup_root(self.home).glob('*/agent-team/SKILL.md'))
        self.assertEqual([path.read_text(encoding='utf-8') for path in backups], ['old skill'])

    def test_rollback_keeps_an_entry_that_replaced_this_runs_link(self):
        def replace_skill_then_fail(*args):
            self.skill.unlink()
            self.skill.write_text('other process', encoding='utf-8')
            raise PermissionError('no permission')

        with patch.object(install.os, 'replace', replace_skill_then_fail):
            with self.assertRaises(PermissionError):
                install.install(self.home)
        self.assertEqual(self.skill.read_text(encoding='utf-8'), 'other process')

    def test_dry_run_changes_nothing(self):
        actions = install.install(self.home, dry_run=True)
        self.assertEqual(len(actions), 2)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_uninstall_removes_only_links_to_this_repository(self):
        install.install(self.home)
        install.uninstall(self.home)
        self.assertFalse(self.skill.exists() or self.skill.is_symlink())
        self.skill.mkdir()
        self.assertEqual(install.uninstall(self.home), [f'keep       {self.skill} (not a link to this repository)'])
        self.assertTrue(self.skill.is_dir())


if __name__ == '__main__':
    unittest.main()
