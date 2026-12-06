"""Unit tests for global OpenCode installation and removal."""

import json
from pathlib import Path
from subprocess import CalledProcessError, CompletedProcess, TimeoutExpired
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from workbench.opencode import (
    MANAGED_AGENTS,
    STATE_FILE,
    format_install_summary,
    install_opencode,
    launch_red_lead,
    uninstall_opencode,
)

EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max']


def model_list(*models: str, variants: list[str] = EFFORTS, **overrides: dict) -> str:
    """Build `opencode api model.list` output. `overrides` maps a model to extra fields."""
    data = []
    for ref in models:
        provider_id, model_id = ref.split('/', 1)
        entry = {'id': model_id, 'providerID': provider_id, 'enabled': True,
                 'variants': [{'id': name} for name in variants]}
        entry.update(overrides.get(ref, {}))
        data.append(entry)
    return json.dumps({'location': {'directory': '/'}, 'data': data})


class RedLeadTests(unittest.TestCase):
    def _launch(self, catalog: str, *, dry_run: bool = False, session=None):
        if session is None:
            session = CompletedProcess([], 0, stdout='{"data": {"id": "ses_db4b5585dffe1HW7EdB4xBaw6p"}}')
        elif isinstance(session, str):
            session = CompletedProcess([], 0, stdout=session)
        responses = [CompletedProcess([], 0, stdout=catalog), session]
        with TemporaryDirectory() as directory:
            project = Path(directory).resolve()
            with (patch('workbench.opencode.shutil.which', return_value='/usr/bin/opencode'),
                  patch('workbench.opencode.subprocess.run', side_effect=responses) as run,
                  patch('workbench.opencode.os.execv') as launch,
                  patch('builtins.print')):
                launch_red_lead(project, dry_run=dry_run)
        return project, run, launch

    def test_prefers_claude_then_the_newest_available_sol(self) -> None:
        claude_agent = 'claude-agent/opus'
        anthropic = 'anthropic/claude-opus-5-5'
        preferred = 'openai/gpt-6.2-sol'
        compatible = 'openai/gpt-6.1-sol'
        for catalog, selected in (
            (model_list(compatible, preferred, anthropic, claude_agent), claude_agent),
            (model_list(compatible, preferred, anthropic), anthropic),
            (model_list(compatible, preferred), preferred),
            (model_list(compatible, 'local-llama/qwen4'), compatible),
            # A preferred model without the xhigh variant or a disabled model is skipped.
            (model_list(claude_agent, preferred, **{claude_agent: {'variants': [{'id': 'high'}]}}), preferred),
            (model_list(claude_agent, compatible, **{claude_agent: {'enabled': False}}), compatible),
        ):
            with self.subTest(selected=selected):
                project, run, launch = self._launch(catalog)
                models_call, create_call = run.call_args_list
                self.assertEqual(models_call.args[0], [
                    '/usr/bin/opencode', 'api', 'model.list', '--param', f'location[directory]={project}',
                ])
                self.assertEqual(models_call.kwargs['cwd'], project)

                command = create_call.args[0]
                self.assertEqual(command[:4], ['/usr/bin/opencode', 'api', 'session.create', '--data'])
                provider_id, model_id = selected.split('/', 1)
                self.assertEqual(json.loads(command[4]), {
                    'agent': 'red-lead',
                    'model': {'providerID': provider_id, 'id': model_id, 'variant': 'xhigh'},
                    'location': {'directory': str(project)},
                })
                launch.assert_called_once_with('/usr/bin/opencode', [
                    '/usr/bin/opencode', '--session', 'ses_db4b5585dffe1HW7EdB4xBaw6p', str(project),
                ])

    def test_dry_run_does_not_create_a_session(self) -> None:
        _, run, launch = self._launch(model_list('claude-agent/opus'), dry_run=True)
        self.assertEqual(run.call_count, 1)
        launch.assert_not_called()

    def test_reports_missing_models_and_bad_model_lists(self) -> None:
        for catalog in (model_list('local-llama/qwen4'), model_list('claude-agent/opus', variants=['high'])):
            with self.subTest(catalog=catalog), self.assertRaisesRegex(ValueError, 'No Red model is available'):
                self._launch(catalog)
        for catalog in ('HTTP 404 Not Found', '{"data": {}}'):
            with self.subTest(catalog=catalog), self.assertRaisesRegex(ValueError, 'model.list'):
                self._launch(catalog)

    def test_reports_bad_session_responses_and_command_failures(self) -> None:
        for session in ('HTTP 404 Not Found', '{"data": {}}', '{"data": []}', '{"data": {"id": ""}}',
                        '{"data": {"id": "   "}}', '{"data": {"id": "not-a-session"}}'):
            with self.subTest(session=session), self.assertRaisesRegex(ValueError, 'session.create'):
                self._launch(model_list('claude-agent/opus'), session=session)
        for error, message in (
            (CalledProcessError(1, 'opencode', output='', stderr='Agent not found'), 'Agent not found'),
            (TimeoutExpired('opencode', 30), 'within 30 seconds'),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                self._launch(model_list('claude-agent/opus'), session=error)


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
            self.assertNotIn('agent', config)
            self.assertEqual(result['hidden_builtins'], [])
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
            self.assertNotIn('agent', merged)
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

    def test_hybrid_default_hides_builtins_until_local_or_uninstall(self) -> None:
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / 'opencode'
            target.mkdir(parents=True)
            config_path = target / 'opencode.json'
            config_path.write_text(json.dumps({
                'model': 'local-llama/qwen4',
                'agent': {'build': {'permission': {'bash': 'ask'}}},
            }), encoding='utf-8')

            result = install_opencode(mode='hybrid', target=target, set_default=True)
            self.assertEqual(result['hidden_builtins'], ['build', 'plan'])
            self.assertIn('Hidden built-in agents: build, plan', format_install_summary(result))
            config = json.loads(config_path.read_text(encoding='utf-8'))
            self.assertEqual(config['default_agent'], 'red-lead')
            self.assertNotIn('model', config)
            self.assertEqual(config['agent'], {
                'build': {'permission': {'bash': 'ask'}, 'hidden': True},
                'plan': {'hidden': True},
            })

            install_opencode(mode='local', target=target, set_default=True)
            config = json.loads(config_path.read_text(encoding='utf-8'))
            self.assertEqual(config['model'], 'local-llama/qwen4')
            self.assertEqual(config['agent'], {'build': {'permission': {'bash': 'ask'}}})

            uninstall_opencode(target=target)
            config = json.loads(config_path.read_text(encoding='utf-8'))
            self.assertNotIn('model', config)
            self.assertNotIn('default_agent', config)

            install_opencode(mode='hybrid', target=target, set_default=True)
            uninstall_opencode(target=target)
            config = json.loads(config_path.read_text(encoding='utf-8'))
            self.assertNotIn('default_agent', config)
            self.assertEqual(config['agent'], {'build': {'permission': {'bash': 'ask'}}})

    def test_hybrid_default_uses_existing_v2_agents_map(self) -> None:
        with TemporaryDirectory() as tmp:
            target = Path(tmp) / 'opencode'
            target.mkdir(parents=True)
            config_path = target / 'opencode.json'
            config_path.write_text(json.dumps({'agents': {'plan': {'hidden': False}}}), encoding='utf-8')

            install_opencode(mode='hybrid', target=target, set_default=True)
            config = json.loads(config_path.read_text(encoding='utf-8'))
            self.assertNotIn('agent', config)
            self.assertEqual(config['agents'], {'plan': {'hidden': True}, 'build': {'hidden': True}})

            config_path.write_text(json.dumps({'agent': {'build': 'hide'}}), encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'agent.build'):
                install_opencode(mode='hybrid', target=target, set_default=True)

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
