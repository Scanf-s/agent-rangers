"""Unit tests for global OpenCode installation and removal."""

import json
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from workbench.opencode import (
    MANAGED_AGENTS,
    format_install_summary,
    install_opencode,
    launch_red_lead,
    uninstall_opencode,
)


class RedLeadTests(unittest.TestCase):
    def test_uses_claude_or_the_newest_available_sol(self) -> None:
        primary = 'anthropic/claude-opus-5-5'
        preferred = 'openai/gpt-6.2-sol'
        compatible = 'openai/gpt-6.1-sol'
        for catalog, selected in (
            ((compatible, preferred, primary), primary),
            ((compatible, preferred), preferred),
            ((compatible, 'local-llama/qwen4'), compatible),
        ):
            with self.subTest(selected=selected), TemporaryDirectory() as directory:
                project = Path(directory)
                listing = CompletedProcess([], 0, stdout='\n'.join(catalog))
                with (patch('workbench.opencode.shutil.which', return_value='/usr/bin/opencode'),
                      patch('workbench.opencode.subprocess.run', return_value=listing) as models,
                      patch('workbench.opencode.os.execv') as launch,
                      patch('builtins.print')):
                    launch_red_lead(project)
                self.assertEqual(models.call_args.kwargs['cwd'], project)
                launch.assert_called_once_with('/usr/bin/opencode', [
                    '/usr/bin/opencode', '--agent', 'red-lead', '--model', selected, str(project),
                ])


class InstallOpenCodeTests(unittest.TestCase):
    def test_fresh_local_install_creates_config_and_symlinks(self) -> None:
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / 'opencode'
            result = install_opencode(mode='local', target=target, port=8081, context=8192)

            self.assertTrue(result['config_created'])
            self.assertEqual(result['default_agent'], 'yellow-coder')
            self.assertEqual(result['installed_agents'], ['silver-scout.md', 'yellow-coder.md'])

            config = json.loads((target / 'opencode.json').read_text(encoding='utf-8'))
            self.assertEqual(config['model'], 'local-llama/qwen4')
            self.assertEqual(config['default_agent'], 'yellow-coder')
            provider = config['provider']['local-llama']
            self.assertEqual(provider['options']['baseURL'], 'http://127.0.0.1:8081/v1')
            self.assertEqual(provider['models']['qwen4']['limit']['context'], 8192)

            for name in ('silver-scout.md', 'yellow-coder.md'):
                agent_path = target / 'agents' / name
                self.assertTrue(agent_path.is_symlink())
                self.assertTrue(agent_path.is_file())

    def test_hybrid_install_preserves_existing_providers_and_custom_agents(self) -> None:
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / 'opencode'
            agents_dir = target / 'agents'
            agents_dir.mkdir(parents=True)

            existing_config = {
                '$schema': 'https://opencode.ai/config.json',
                'model': 'anthropic/claude-opus-5-5',
                'default_agent': 'my-existing-agent',
                'provider': {
                    'anthropic': {'options': {'apiKey': 'keep-me'}},
                    'openai': {'options': {'apiKey': 'keep-me-too'}},
                },
            }
            (target / 'opencode.json').write_text(json.dumps(existing_config), encoding='utf-8')
            custom_agent = agents_dir / 'my-custom.md'
            custom_agent.write_text('custom agent', encoding='utf-8')

            result = install_opencode(mode='hybrid', target=target)
            self.assertFalse(result['config_created'])
            self.assertEqual(len(result['installed_agents']), 9)
            self.assertEqual(result['default_agent'], 'my-existing-agent')

            merged = json.loads((target / 'opencode.json').read_text(encoding='utf-8'))
            self.assertIn('anthropic', merged['provider'])
            self.assertIn('openai', merged['provider'])
            self.assertIn('local-llama', merged['provider'])
            self.assertEqual(merged['default_agent'], 'my-existing-agent')
            self.assertEqual(custom_agent.read_text(encoding='utf-8'), 'custom agent')

            # Switching back to local removes the 7 extra Ranger links, keeping custom_agent.
            switched = install_opencode(mode='local', target=target, set_default=True)
            self.assertEqual(switched['default_agent'], 'yellow-coder')
            self.assertEqual(len(switched['removed_stale_agents']), 7)
            self.assertTrue(custom_agent.is_file())
            self.assertFalse((agents_dir / 'red-lead.md').exists())

    def test_updates_jsonc_default_without_touching_other_config(self) -> None:
        with TemporaryDirectory() as tmp:
            target = Path(tmp)
            secondary = target / 'opencode.json'
            secondary.write_text('{"username":"other"}\n', encoding='utf-8')
            config = target / 'opencode.jsonc'
            original = '''{
                // Keep a copy of this comment when normalizing JSONC.
                "default_agent": "plan",
                "provider": {"custom": {"options": {"baseURL": "https://example.test/v1"}},},
            }
            '''
            config.write_text(original, encoding='utf-8')

            preview = install_opencode(mode='hybrid', target=target, set_default=True, dry_run=True)
            self.assertEqual(preview['config_path'], str(config))
            self.assertEqual(config.read_text(encoding='utf-8'), original)

            result = install_opencode(mode='hybrid', target=target, set_default=True)
            self.assertEqual(Path(result['config_backup']).read_text(encoding='utf-8'), original)
            updated = json.loads(config.read_text(encoding='utf-8'))
            self.assertEqual(updated['default_agent'], 'red-lead')
            self.assertEqual(updated['provider']['custom']['options']['baseURL'], 'https://example.test/v1')
            self.assertIn('local-llama', updated['provider'])
            self.assertEqual(secondary.read_text(encoding='utf-8'), '{"username":"other"}\n')

            uninstall_opencode(target=target)
            updated = json.loads(config.read_text(encoding='utf-8'))
            self.assertNotIn('local-llama', updated['provider'])
            self.assertIn('custom', updated['provider'])

    def test_dry_run_makes_no_changes(self) -> None:
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / 'opencode'
            result = install_opencode(mode='hybrid', target=target, dry_run=True)
            self.assertEqual(len(result['installed_agents']), 9)
            self.assertFalse(target.exists())
            self.assertIn('[dry-run]', format_install_summary(result))

    def test_refuses_to_overwrite_non_managed_file_without_force(self) -> None:
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / 'opencode'
            agents_dir = target / 'agents'
            agents_dir.mkdir(parents=True)
            conflict = agents_dir / 'yellow-coder.md'
            conflict.write_text('user owned file', encoding='utf-8')

            with self.assertRaises(ValueError):
                install_opencode(mode='local', target=target)
            self.assertEqual(conflict.read_text(encoding='utf-8'), 'user owned file')

            install_opencode(mode='local', target=target, force=True, copy=True)
            self.assertFalse(conflict.is_symlink())
            self.assertIn('yellow-coder', conflict.read_text(encoding='utf-8'))

    def test_uninstall_removes_only_managed_rangers_and_local_provider(self) -> None:
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / 'opencode'
            target.mkdir(parents=True)
            (target / 'opencode.json').write_text(
                json.dumps({'provider': {'anthropic': {'options': {}}}}),
                encoding='utf-8',
            )
            install_opencode(mode='hybrid', target=target, set_default=True)
            custom = target / 'agents' / 'personal.md'
            custom.write_text('keep', encoding='utf-8')

            removed = uninstall_opencode(target=target)
            self.assertEqual(set(removed['removed_agents']), MANAGED_AGENTS)
            self.assertTrue(removed['provider_removed'])
            self.assertTrue(custom.is_file())

            after = json.loads((target / 'opencode.json').read_text(encoding='utf-8'))
            self.assertIn('anthropic', after['provider'])
            self.assertNotIn('local-llama', after['provider'])
            self.assertNotIn('default_agent', after)


if __name__ == '__main__':
    unittest.main()
