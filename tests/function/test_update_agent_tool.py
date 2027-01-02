import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'function'))
import update_agent_tool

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

    def test_new_and_legacy_commands_select_the_same_manager(self):
        plugin = Path(__file__).resolve().parents[2]
        (self.root / 'ubuntu18_zsh_configure').symlink_to(plugin)
        (self.ctx.codex / 'skills').symlink_to(SKILLS.resolve())
        env = {'HOME': str(self.root), 'CODEX_HOME': str(self.ctx.codex), 'PATH': os.defpath}
        for command in (plugin / 'function/update_agent_tool.py', CODEX / 'update.py'):
            with self.subTest(command=command):
                result = subprocess.run([sys.executable, '-B', str(command), '--agent-dir', 'absent', 'pi-packages'],
                                        env=env, cwd=self.root, capture_output=True, text=True)
                self.assertEqual(result.returncode, 1, result.stderr)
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
                patch.object(update, 'update_plugins', side_effect=lambda ctx, verify, startup: verify()), \
                patch.object(update.manage.extensions, 'managed_evidence', return_value=True), \
                patch('extension_updates.update_extensions', side_effect=extensions), \
                patch.object(update.manage, 'verify', side_effect=lambda *a, **kw: sorted(stale)), \
                patch.object(update_agent_tool, 'pi_action', side_effect=pi), patch.object(update, 'sync_workflows'):
            self.assertEqual(self.run_updates(['--agent-dir', str(agent)]), 0)
        self.assertFalse(stale)

    def test_workflow_package_verification_runs_once_even_when_packages_are_skipped(self):
        (self.ctx.codex / 'AGENTS.md').write_text(update.manage.policy_text('rigorous'))
        agent = self.root / 'pi'
        agent.mkdir()
        (agent / 'AGENTS.md').write_text(restore.BEGIN)
        settings = {'packages': [restore.pinned_source(repo) for repo in restore.PACKAGES]}
        events = []
        run = restore.run

        def dispatch(args):
            if args.action == 'workflows':
                return 0
            if args.action == 'verify':
                events.append('verify')
                return failure
            return run(args)

        def launch(command, *, cwd, check):
            self.assertEqual(command[2], str(self.ctx.codex / 'skills/manage-pi-workflows/scripts/restore.py'))
            if 'workflows' not in command:
                self.assertIsNone(cwd)
            with patch.object(sys, 'argv', command[2:]):
                if status := restore.main():
                    raise subprocess.CalledProcessError(status, command)

        self.enterContext(patch.object(update.manage.Context, 'from_env', return_value=self.ctx))
        self.enterContext(patch.object(update_agent_tool.shutil, 'which', return_value='/bin/pi'))
        self.enterContext(patch.object(update, 'sync_workflows'))
        self.enterContext(patch.object(subprocess, 'run', side_effect=launch))
        self.enterContext(patch.object(restore, 'run', side_effect=dispatch))
        self.enterContext(patch.object(restore, 'checkout_revision', return_value='current'))
        self.enterContext(patch.object(restore, 'latest_release', side_effect=lambda key, pin: (pin, [])))
        self.enterContext(patch.object(restore, 'package_plan', return_value=[]))
        self.enterContext(patch.object(restore, 'validate_checkouts',
                                      side_effect=lambda a, s, data, entries, *rest: (data, entries, b'', None)))
        self.enterContext(patch.object(restore, 'publish_config', side_effect=AssertionError('unexpected write')))
        self.enterContext(patch.object(restore, 'prune_packages', side_effect=lambda *a: events.append('prune')))
        settings[restore.PIN_KEY] = {repo: {'version': version, 'commit': pin}
                                     for repo, (version, pin) in restore.PACKAGES.items()}
        settings['packages'] = restore.package_entries(settings, restore.PACKAGES, restore.PACKAGES)
        for declared, failure in ((True, 0), (False, 0), (True, 1), (False, 1)):
            with self.subTest(declared=declared, failure=failure), \
                    patch.object(update.manage, 'verify', return_value=[]) as codex:
                (agent / 'settings.json').write_text(json.dumps(settings if declared else {}))
                events.clear()
                result = self.run_updates(['--agent-dir', str(agent), 'workflows', 'pi-packages'])
                self.assertEqual(result, failure)
                prunes = len(restore.PACKAGES) if declared and not failure else 0
                self.assertEqual(events, ['verify'] + ['prune'] * prunes)
                if not failure:
                    codex.assert_called_once()

    def test_workflows_combined_with_pi_still_verifies_codex(self):
        (self.ctx.codex / 'AGENTS.md').write_text(update.manage.policy_text('rigorous'))
        agent = self.root / 'pi'
        agent.mkdir()
        (agent / 'AGENTS.md').write_text('<!-- begin managed Pi workflow -->')
        with patch.object(update.manage.Context, 'from_env', return_value=self.ctx), \
                patch.object(update_agent_tool.shutil, 'which', return_value='/bin/pi'), \
                patch.object(update.manage, 'verify', return_value=[]) as verify, \
                patch.object(update_agent_tool, 'pi_action') as pi, patch.object(update, 'sync_workflows'):
            self.assertEqual(self.run_updates(['--agent-dir', str(agent), 'workflows', 'pi-reviewer']), 0)
            verify.assert_called_once()
            self.assertEqual([x.args[2] for x in pi.call_args_list], ['workflows', 'reviewer', 'verify'])

    def test_codex_only_does_not_probe_or_update_the_sibling(self):
        (self.ctx.codex / 'AGENTS.md').write_text(update.manage.policy_text('rigorous'))
        with patch.object(update.manage.Context, 'from_env', return_value=self.ctx), \
                patch.object(update_agent_tool, 'agent_directory', side_effect=AssertionError), \
                patch.object(update_agent_tool, 'pi_action', side_effect=AssertionError), \
                patch.object(update, 'sync_workflows') as sync, \
                patch.object(update.manage, 'verify', return_value=[]) as verify:
            self.assertEqual(self.run_updates(['--codex-only', 'workflows']), 0)
            sync.assert_called_once_with(self.ctx)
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
                patch('tool_updates.prune_codegraph') as prune:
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
