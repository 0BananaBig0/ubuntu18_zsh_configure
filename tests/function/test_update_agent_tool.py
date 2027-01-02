import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'function'))
import update_agent_tool

PI_WORKFLOW = ['restore-policy', 'restore-settings', 'configure-runtime', 'configure-codegraph', 'refresh-sandbox']
SKILLS = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex').expanduser() / 'skills'
CODEX = SKILLS / 'manage-codex-workflows/scripts'
PI = SKILLS / 'manage-pi-workflows/scripts'
INSTALLED = (CODEX / 'update.py').is_file() and (PI / 'restore.py').is_file()
if INSTALLED:
    sys.path[:0] = [str(CODEX), str(PI)]
    import update
    import restore
    import pi_issue_support


@unittest.skipUnless(INSTALLED, 'requires the Codex and Pi managers under CODEX_HOME')
class AgentUpdates(unittest.TestCase):
    def setUp(self):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        self.root = Path(workspace.name)
        self.ctx = update.manage.Context(self.root / 'codex')
        self.ctx.codex.mkdir()

    def run_updates(self, args):
        return update_agent_tool.run_updates(update, args)

    def test_only_shell_entry_selects_both_managers(self):
        plugin = Path(__file__).resolve().parents[2]
        (self.root / 'ubuntu18_zsh_configure').symlink_to(plugin)
        (self.ctx.codex / 'skills').symlink_to(SKILLS.resolve())
        env = {'HOME': str(self.root), 'CODEX_HOME': str(self.ctx.codex), 'PATH': os.defpath}
        for command in (plugin / 'function/update_agent_tool.py', CODEX / 'update.py'):
            with self.subTest(command=command):
                result = subprocess.run([sys.executable, '-B', str(command), '--agent-dir', 'absent', 'pi-packages'],
                                        env=env, cwd=self.root, capture_output=True, text=True)
                self.assertEqual(result.returncode, 2 if command == CODEX / 'update.py' else 1, result.stderr)
                if command != CODEX / 'update.py':
                    self.assertIn(str(self.root / 'absent'), result.stderr)
                self.assertNotIn('Traceback', result.stderr)

    def test_pi_agent_selection_matches_manager_and_write_guard(self):
        with patch.dict(os.environ, HOME=str(self.root), PI_CODING_AGENT_DIR=''), \
                patch.object(update_agent_tool.shutil, 'which', return_value='/bin/pi'), \
                patch.object(update_agent_tool, 'pi_action') as pi, patch.object(restore, 'run') as run:
            def check(expected, *args):
                with patch.object(sys, 'argv', ['restore.py', *args, 'status']):
                    restore.main()
                self.assertEqual(run.call_args.args[0].agent_dir, expected)
                self.assertEqual(self.run_updates([*args, 'pi-packages']), 0)
                self.assertEqual(pi.call_args.args[1], expected)
                if not args:
                    self.assertEqual(pi_issue_support.pi_root(), expected)

            default = self.root / '.pi/agent'
            default.mkdir(parents=True)
            check(default)
            managed = self.root / '.local/.codex_home/pi/agent'
            managed.mkdir(parents=True)
            check(managed)
            os.environ['PI_CODING_AGENT_DIR'] = '~/.pi/agent'
            check(default)
            link = self.root / 'selected'
            link.symlink_to(managed)
            check(link, '--agent-dir', '~/selected')
            self.assertEqual(pi_issue_support.pi_root(), default)

    def test_explicit_missing_pi_directory_fails_before_updating_other_tools(self):
        with patch.object(update, 'update_plugins') as plugins, patch.dict(os.environ, {'CODEX_HOME': str(self.ctx.codex)}):
            self.assertEqual(self.run_updates(['--agent-dir', str(self.root / 'absent')]), 1)
            plugins.assert_not_called()

    def test_default_refreshes_stale_assets_before_verification(self):
        (self.ctx.codex / 'AGENTS.md').write_text(update.manage.policy_text('rigorous'))
        (self.ctx.codex / 'plugins').mkdir()
        self.ctx.rtk_bin = self.root / 'rtk'
        self.ctx.codegraph_bin_dir = self.root
        agent = self.root / 'pi'
        (agent / 'bin').mkdir(parents=True)
        (agent / 'AGENTS.md').write_text('<!-- begin managed Pi workflow -->')
        (agent / 'bin/pi-reviewer.ts').touch()
        stale = {'reviewer', 'extensions'}
        def pi(ctx, selected, action):
            if action == 'refresh-reviewer':
                stale.remove('reviewer')
            if action in ('update', 'verify'):
                self.assertNotIn('reviewer', stale)
        def extensions(ctx, verify):
            stale.remove('extensions')
            verify()
        with patch.object(update.manage.Context, 'from_env', return_value=self.ctx), \
                patch.object(update_agent_tool.shutil, 'which', return_value='/bin/pi'), \
                patch.object(update, 'update_plugins', side_effect=lambda ctx, verify, **kw: verify()), \
                patch.object(update.manage.extensions, 'managed_evidence', return_value=True), \
                patch('extension_updates.update_extensions', side_effect=extensions), \
                patch.object(update.manage, 'verify', side_effect=lambda *a, **kw: sorted(stale)), \
                patch.object(update_agent_tool, 'pi_action', side_effect=pi), patch.object(update_agent_tool, 'sync_codex'):
            self.assertEqual(self.run_updates(['--agent-dir', str(agent)]), 0)
        self.assertFalse(stale)

    def test_workflow_and_package_update_requests_one_pi_verification(self):
        (self.ctx.codex / 'AGENTS.md').write_text(update.manage.policy_text('rigorous'))
        agent = self.root / 'pi'
        agent.mkdir()
        (agent / 'AGENTS.md').write_text(restore.BEGIN)
        actions = []

        def launch(command, *, cwd, check):
            self.assertEqual(command[2], str(self.ctx.codex / 'skills/manage-pi-workflows/scripts/restore.py'))
            self.assertTrue(check)
            actions.append(command[-1])
            if command[-1] == 'update':
                self.assertIsNone(cwd)
                if failure:
                    raise subprocess.CalledProcessError(failure, command)

        self.enterContext(patch.object(update.manage.Context, 'from_env', return_value=self.ctx))
        self.enterContext(patch.object(update_agent_tool.shutil, 'which', return_value='/bin/pi'))
        self.enterContext(patch.object(update_agent_tool, 'sync_codex'))
        self.enterContext(patch.object(subprocess, 'run', side_effect=launch))
        for failure in (0, 1):
            with self.subTest(failure=failure), patch.object(update.manage, 'verify', return_value=[]) as codex:
                actions.clear()
                result = self.run_updates(['--agent-dir', str(agent), 'workflows', 'pi-packages'])
                self.assertEqual(result, failure)
                self.assertEqual(actions, [*PI_WORKFLOW, 'update'])
                if not failure:
                    codex.assert_called_once()

    def test_pi_only_workflow_stops_at_first_failure(self):
        agent = self.root / 'pi'
        agent.mkdir()
        (agent / 'AGENTS.md').write_text(restore.BEGIN)
        self.enterContext(patch.object(update.manage.Context, 'from_env', return_value=self.ctx))
        self.enterContext(patch.object(update_agent_tool.shutil, 'which', return_value='/bin/pi'))
        self.enterContext(patch.object(update_agent_tool, 'sync_codex', side_effect=AssertionError))
        for failure in (False, True):
            def launch(ctx, selected, action):
                self.assertEqual(selected, agent)
                if failure and action == 'configure-runtime':
                    raise subprocess.CalledProcessError(1, action)

            with self.subTest(failure=failure), patch.object(update_agent_tool, 'pi_action', side_effect=launch) as pi:
                self.assertEqual(self.run_updates(['--agent-dir', str(agent), 'workflows']), int(failure))
                expected = PI_WORKFLOW[:3] if failure else [*PI_WORKFLOW, 'verify']
                self.assertEqual([call.args[2] for call in pi.call_args_list], expected)
        self.assertFalse((self.ctx.codex / 'AGENTS.md').exists())

    def test_workflows_combined_with_pi_still_verifies_codex(self):
        (self.ctx.codex / 'AGENTS.md').write_text(update.manage.policy_text('rigorous'))
        agent = self.root / 'pi'
        agent.mkdir()
        (agent / 'AGENTS.md').write_text('<!-- begin managed Pi workflow -->')
        with patch.object(update.manage.Context, 'from_env', return_value=self.ctx), \
                patch.object(update_agent_tool.shutil, 'which', return_value='/bin/pi'), \
                patch.object(update.manage, 'verify', return_value=[]) as verify, \
                patch.object(update_agent_tool, 'pi_action') as pi, patch.object(update_agent_tool, 'sync_codex'):
            self.assertEqual(self.run_updates(['--agent-dir', str(agent), 'workflows', 'pi-reviewer']), 0)
            verify.assert_called_once()
            self.assertEqual([x.args[2] for x in pi.call_args_list], [*PI_WORKFLOW, 'reviewer', 'verify'])

    def test_codex_only_does_not_probe_or_update_the_sibling(self):
        (self.ctx.codex / 'AGENTS.md').write_text(update.manage.policy_text('rigorous'))
        with patch.object(update.manage.Context, 'from_env', return_value=self.ctx), \
                patch.object(update_agent_tool, 'agent_directory', side_effect=AssertionError), \
                patch.object(update_agent_tool, 'pi_action', side_effect=AssertionError), \
                patch.object(update_agent_tool, 'sync_codex') as sync, \
                patch.object(update.manage, 'verify', return_value=[]) as verify:
            self.assertEqual(self.run_updates(['--codex-only', 'workflows']), 0)
            sync.assert_called_once_with(update, self.ctx)
            verify.assert_called_once()

    def test_targeted_updates_verify_only_affected_managed_clients(self):
        (self.ctx.codex / 'AGENTS.md').write_text(update.manage.policy_text('rigorous'))
        agent = self.root / 'pi'
        agent.mkdir()
        (agent / 'AGENTS.md').write_text('<!-- begin managed Pi workflow -->')
        with patch.object(update.manage.Context, 'from_env', return_value=self.ctx), \
                patch.object(update_agent_tool.shutil, 'which', return_value='/bin/pi'), \
                patch.object(update.manage, 'verify', return_value=[]) as verify, \
                patch.object(update_agent_tool, 'pi_action') as pi, patch('tool_updates.update_codegraph', return_value={'after':'1'}), \
                patch('tool_updates.repair_registration'), patch('tool_updates.prune_codegraph') as prune:
            args = ['--agent-dir', str(agent)]
            self.assertEqual(self.run_updates([*args, 'pi-reviewer']), 0)
            self.assertEqual([x.args[2] for x in pi.call_args_list], ['reviewer', 'verify'])
            verify.assert_not_called()
            pi.reset_mock()
            self.assertEqual(self.run_updates([*args, 'codegraph', 'codegraph']), 0)
            verify.assert_called_once()
            self.assertEqual([x.args[2] for x in pi.call_args_list], ['configure-codegraph', 'verify'])
            prune.assert_called_once()
            prune.reset_mock()
            self.assertEqual(self.run_updates(['--codex-only', 'codegraph']), 0)
            prune.assert_not_called()
            verify.return_value = ['failed effective check']
            self.assertEqual(self.run_updates([*args, 'codegraph']), 1)
            prune.assert_not_called()

    def test_default_skips_absent_binaries_and_continues_to_pi(self):
        agent = self.root / 'pi'
        agent.mkdir()
        env = {'CODEX_HOME': str(self.ctx.codex), 'CODEGRAPH_BIN_DIR': str(self.root / 'bin'),
               'RTK_INSTALL_DIR': str(self.root / 'bin'), 'PI_CODING_AGENT_DIR': str(agent)}
        with patch.dict(os.environ, env), patch.object(update_agent_tool, 'pi_action') as pi, \
                patch.object(update_agent_tool.shutil, 'which', return_value='/bin/pi'), \
                patch('tool_updates.update_rtk') as rtk, patch('tool_updates.update_codegraph') as graph:
            self.assertEqual(self.run_updates([]), 0)
            self.assertEqual(pi.call_args.args[1:], (agent, 'update'))
            rtk.assert_not_called()
            graph.assert_not_called()

    def test_pi_reviewer_target_and_installed_default(self):
        agent = self.root / 'pi'
        (agent / 'bin').mkdir(parents=True)
        with patch.dict(os.environ, {'CODEX_HOME': str(self.ctx.codex), 'PI_CODING_AGENT_DIR': str(agent),
                'CODEGRAPH_BIN_DIR': str(self.root), 'RTK_INSTALL_DIR': str(self.root)}), \
                patch.object(update_agent_tool, 'pi_action') as pi, patch.object(update_agent_tool.shutil, 'which', return_value='/bin/pi'):
            self.assertEqual(self.run_updates(['pi-reviewer']), 0)
            self.assertEqual(pi.call_args.args[1:], (agent, 'reviewer'))
            (agent / 'bin/pi-reviewer.ts').touch()
            pi.reset_mock()
            self.assertEqual(self.run_updates([]), 0)
            self.assertIn('refresh-reviewer', [call.args[2] for call in pi.call_args_list])

    def test_scoped_pi_update_uses_selected_agent_without_codex_mutations(self):
        agent = self.root / 'pi-agent'
        agent.mkdir()
        with patch.dict(os.environ, {'CODEX_HOME': str(self.ctx.codex)}), \
                patch.object(update_agent_tool, 'pi_action') as pi, patch.object(update, 'update_plugins') as plugins:
            self.assertEqual(self.run_updates(['--agent-dir', str(agent), 'pi-packages']), 0)
            self.assertEqual(pi.call_args.args[1:], (agent, 'update'))
            plugins.assert_not_called()

    def test_workflow_sync_recognizes_only_own_versioned_codegraph(self):
        (self.ctx.codex / 'AGENTS.md').write_text(update.manage.policy_text('rigorous'))
        self.ctx.codegraph_bin_dir = self.root
        self.ctx.codegraph_bin.touch()
        self.ctx.rtk_bin = self.root / 'rtk'
        self.ctx.codegraph_install = self.root / 'runtime'
        with patch.object(update.manage, 'plugin_state', return_value={'codex': {}}), \
                patch.object(update.manage, 'configure_startup'), patch.object(update.manage, 'write_policy'), \
                patch.object(update.manage, 'reconcile_codegraph') as reconcile:
            for folder, expected in [('other/versions/v1', 0), ('runtime/versions/..', 0), ('runtime/versions/v1', 1)]:
                with self.subTest(folder=folder):
                    binary = self.root / folder / 'bin/codegraph'
                    self.ctx.codex_config.write_text(f'[mcp_servers.codegraph]\ncommand="{binary}"\n')
                    update_agent_tool.sync_codex(update, self.ctx)
                    self.assertEqual(reconcile.call_count, expected)

    def test_default_and_scoped_runs_cover_installed_extensions_and_workflows(self):
        policy = self.ctx.codex / 'AGENTS.md'
        policy.write_text(update.manage.policy_text('rigorous'))
        actions = []
        with patch.object(update.manage.Context, 'from_env', return_value=self.ctx), \
                patch.object(update.manage.extensions, 'managed_evidence', return_value=True), \
                patch.object(update.manage, 'verify', return_value=[]), \
                patch.object(update_agent_tool.shutil, 'which', return_value=None), \
                patch('extension_updates.update_extensions', side_effect=lambda ctx, **kwargs: actions.append('extensions')), \
                patch.object(update_agent_tool, 'sync_codex', side_effect=lambda native, ctx: actions.append('workflows')):
            self.ctx.rtk_bin = self.root / 'rtk'
            self.ctx.codegraph_bin_dir = self.root
            self.assertEqual(self.run_updates(['--codex-only']), 0)
            self.assertEqual(actions, ['workflows', 'extensions'])
            actions.clear()
            self.assertEqual(self.run_updates(['--codex-only', 'extensions']), 0)
            self.assertEqual(actions, ['extensions'])
            actions.clear()
            self.assertEqual(self.run_updates(['--codex-only', 'workflows']), 0)
            self.assertEqual(actions, ['workflows'])

    def test_workflow_policy_requires_review_and_keeps_personal_notes(self):
        policy = self.ctx.codex / 'AGENTS.md'
        expected = 'Personal note\n' + update.manage.policy_text('minimal')
        policy.write_text(expected.replace('- Use Superpowers', '* Use Superpowers'))
        (self.ctx.codex / 'RTK.md').write_text('Local guidance\n')
        self.ctx.rtk_bin = self.root / 'missing'
        before = policy.read_bytes()
        with patch.object(update.manage.Context, 'from_env', return_value=self.ctx), \
                patch.object(update_agent_tool.shutil, 'which', return_value=None), \
                patch.object(update.manage, 'verify', return_value=[]), \
                patch.object(update.manage, 'plugin_state', return_value={'codex': {}}), \
                patch.object(update.manage, 'configure_startup'), \
                patch('builtins.input', side_effect=['no', 'yes']):
            self.assertEqual(self.run_updates(['--codex-only', 'workflows']), 1)
            self.assertEqual(policy.read_bytes(), before)
            self.assertEqual(self.run_updates(['--codex-only', 'workflows']), 0)
            result = policy.read_text()
            self.assertEqual(result, expected)
            self.assertEqual((self.ctx.codex / 'RTK.md').read_text().count('Local guidance\n'), 1)
            self.assertEqual(update.manage.policy_mode(result), 'minimal')
            self.assertEqual(self.run_updates(['--codex-only', 'workflows']), 0)
            self.assertEqual(policy.read_text(), result)

    def test_combined_updates_reuse_startup_until_plugin_or_hook_changes(self):
        (self.ctx.codex / 'AGENTS.md').write_text(update.manage.policy_text('minimal'))
        self.ctx.rtk_bin = self.root / 'rtk'
        self.ctx.codegraph_bin_dir = self.root
        plugin = 'ponytail@ponytail'
        state = {'codex': {plugin: {'enabled': True, 'version': '1.0.0'}}}
        cache = update.manage.plugin_cache_root(self.ctx, plugin)
        for version in ('1.0.0', '2.0.0'):
            release = cache / version
            (release / '.codex-plugin').mkdir(parents=True)
            (release / '.codex-plugin/plugin.json').write_text('{"hooks":"hooks/start.json"}')
            (release / 'hooks').mkdir()
            (release / 'hooks/start.json').write_text('{"hooks":{}}')
        (self.root / 'hooks.json').write_text('{}')
        (self.ctx.codex / 'hooks.json').symlink_to(self.root / 'hooks.json')
        events = []

        def catalog(ctx, name):
            if change == 'hooks':
                (ctx.codex / 'hooks.json').write_text('{"hooks":{"SessionStart":[]}}')
            if change == 'release':
                (cache / '1.0.0/hooks/start.json').write_text('{"hooks":{"SessionStart":[{"hooks":[{}]}]}}')
            return {'enabled': True, 'version': '2.0.0' if change == 'selection' else '1.0.0'}

        def publish(ctx, name):
            events.append('publish')
            return change == 'upgrade'

        with patch.object(update.manage.Context, 'from_env', return_value=self.ctx), \
                patch.object(update.manage, 'CODEX_PLUGINS', (plugin,)), \
                patch.object(update.manage, 'plugin_state', return_value=state), \
                patch.object(update.manage, 'write_startup_registration', side_effect=lambda *a: events.append('startup')), \
                patch.object(update.manage, 'verify', return_value=[]), patch.object(update, 'native'), \
                patch.object(update, 'catalog_plugin', side_effect=catalog), \
                patch.object(update, 'update_plugin', side_effect=publish):
            for change, expected in [('none', ['startup', 'publish']),
                                     ('selection', ['startup', 'startup', 'publish']),
                                     ('upgrade', ['startup', 'publish', 'startup']),
                                     ('hooks', ['startup', 'startup', 'publish']),
                                     ('release', ['startup', 'startup', 'publish'])]:
                with self.subTest(change=change):
                    events.clear()
                    self.assertEqual(self.run_updates(['--codex-only', 'workflows', 'codex-plugins']), 0)
                    self.assertEqual(events, expected)
        self.assertFalse(update.manage.active_ponytail_startup(self.ctx, ['ponytail@ponytail:hooks/start.json:session_start:0:0']))

    def test_partial_marketplace_failure_keeps_first_publication_restartable(self):
        events = []
        self.plugin = update.manage.CODEX_SUPERPOWERS
        self.item = {'enabled': True, 'version': '1.0.0'}
        (self.ctx.codex / 'plugins').mkdir()
        def publish(ctx, plugin):
            events.append(plugin)
            if plugin == 'ponytail@ponytail':
                raise RuntimeError('marketplace unavailable')
        with patch.object(update.manage, 'maintenance_mode', return_value='rigorous'), \
                patch.object(update.manage, 'configure_startup', side_effect=lambda *a: events.append('bridge')), \
                patch.object(update, 'native'), patch.object(update, 'catalog_plugin', return_value=self.item), \
                patch.object(update, 'update_plugin', side_effect=publish):
            with self.assertRaisesRegex(RuntimeError, 'unavailable'):
                update_agent_tool.update_codex_plugins(update, self.ctx, None, None)
        self.assertLess(events.index('bridge'), events.index(self.plugin))
