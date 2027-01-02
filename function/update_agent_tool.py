"""Update installed Codex and Pi workflows and shared tools."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys


PI_COMPONENTS = ('pi-packages', 'pi-reviewer')
PI_WORKFLOW = ('restore-policy', 'restore-settings', 'configure-runtime', 'configure-codegraph', 'refresh-sandbox')


def agent_directory(native, value):
    scripts = Path(native.__file__).resolve().parents[2] / 'manage-pi-workflows/scripts'
    if not (scripts / 'pi_paths.py').is_file():
        return None
    sys.path.insert(0, str(scripts))
    from pi_paths import pi_root
    return pi_root(value)


def pi_action(ctx, agent, action):
    script = ctx.codex / 'skills/manage-pi-workflows/scripts/restore.py'
    if not agent.is_dir() or not shutil.which('pi'):
        raise ValueError(f'Pi or its agent directory is missing: {agent}')
    subprocess.run([sys.executable, '-B', str(script), '--codex-home', str(ctx.codex),
                    '--agent-dir', str(agent), action],
                   cwd=None if action in ('verify', 'update') else agent.anchor, check=True)


def startup_inputs(manage, ctx, mode, state, keys):
    return mode, state, keys, manage.hook_layers(ctx), manage.read_json(ctx.codex / 'hooks.json')


def sync_codex(native, ctx):
    manage = native.manage
    from codegraph_mcp import managed_launcher
    current = manage.read_policy(ctx)
    if manage.policy_mode(current) == 'unmanaged':
        raise ValueError('No managed Codex policy. Use manage.py restore-policy for initial setup.')
    if manage.extensions.effective_policy(ctx)[0] != ctx.codex / 'AGENTS.md':
        raise ValueError('Review the active Codex AGENTS.override.md before synchronization')
    mode = manage.maintenance_mode(current)
    manage.write_policy(ctx, review=True)
    server = manage.codex_table(ctx, 'mcp_servers').get('codegraph', {})
    command = server.get('command')
    if ctx.codegraph_bin.is_file() and managed_launcher(command, ctx.codegraph_bin, ctx.codegraph_install):
        manage.reconcile_codegraph(ctx)
    if ctx.rtk_bin.is_file():
        manage.register_rtk_hook(ctx)
        manage.restore_rtk_guidance(ctx)
    state = manage.plugin_state(ctx)
    keys = manage.configure_startup(ctx, mode, state)
    return startup_inputs(manage, ctx, mode, state, keys)


def update_codex_plugins(native, ctx, startup, verify):
    manage = native.manage
    mode = manage.maintenance_mode(manage.read_policy(ctx))

    def prepare(state):
        # Keep the first installed release restartable if a later marketplace fails.
        if startup is None or startup != startup_inputs(
                manage, ctx, mode, state, manage.ponytail_startup_keys(ctx, state)):
            manage.configure_startup(ctx, mode, state)

    def refresh(plugin):
        if plugin == 'ponytail@ponytail':
            manage.configure_startup(ctx, mode)

    native.update_plugins(ctx, verify=verify, before_install=prepare, after_install=refresh)


def run_updates(native, argv=None):
    manage = native.manage
    choices = (*native.COMPONENTS, 'workflows', *PI_COMPONENTS)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('components', nargs='*', metavar='COMPONENT',
                        help='default: all installed workflows; choices: ' + ', '.join(choices))
    parser.add_argument('--agent-dir', type=Path, help='Pi agent directory used by your launcher')
    parser.add_argument('--codex-only', action='store_true', help='limit all actions to Codex and shared binaries')
    args = parser.parse_args(argv)
    if args.codex_only and (args.agent_dir or any(c.startswith('pi-') for c in args.components)):
        parser.error('select a single target')
    for component in args.components:
        if component not in choices:
            parser.error(f'unknown component {component!r}; choose from {", ".join(choices)}')
    ctx = manage.Context.from_env()
    if ctx.codex_profile or ctx.offline:
        parser.error('run the updater online with the base Codex registry')
    agent = None if args.codex_only else agent_directory(native, args.agent_dir)
    pi_present = agent is not None and agent.is_dir() and bool(shutil.which('pi'))
    if (args.agent_dir or set(PI_COMPONENTS).intersection(args.components)) and not pi_present:
        print(f'Pi or its agent directory is missing: {agent}' if agent else 'Missing manage-pi-workflows', file=sys.stderr)
        return 1
    installed = {'codex-plugins': (ctx.codex / 'plugins').is_dir(), 'rtk': ctx.rtk_bin.is_file(),
                 'codegraph': ctx.codegraph_bin.is_file(), 'extensions': manage.extensions.managed_evidence(ctx),
                 'third-party': False, 'workflows': manage.policy_mode(manage.read_policy(ctx)) != 'unmanaged'}
    installed['pi-packages'] = pi_present
    installed['pi-reviewer'] = pi_present and (agent / 'bin/pi-reviewer.ts').is_file()
    pi_managed = pi_present and (agent / 'AGENTS.md').is_file() and (
        '<!-- begin managed Pi workflow -->' in (agent / 'AGENTS.md').read_text())
    components = args.components or [c for c in choices if installed[c] or (c == 'workflows' and pi_managed)]
    if 'workflows' in components and not (installed['workflows'] or pi_managed):
        print('No managed workflow selected. Restore the instructions first.', file=sys.stderr)
        return 1

    checked = set()
    startup = None

    def verify_clients(*, codex=True, pi=True, publishing_extensions=False):
        if codex and installed['workflows']:
            errors = manage.verify(ctx, publishing_extensions=publishing_extensions)
            if errors:
                raise ValueError('\n'.join(errors))
            checked.add('codex')
        if pi and pi_managed:
            pi_action(ctx, agent, 'verify')
            checked.add('pi')

    # Refresh checkout assets before unrelated full-client checks.
    priority = {'workflows': 0, 'pi-reviewer': 1, 'extensions': 2}
    ordered = sorted(dict.fromkeys(components), key=lambda c: priority.get(c, 3))

    def apply(component):
        nonlocal startup
        if component == 'pi-reviewer':
            pi_action(ctx, agent, 'reviewer' if args.components else 'refresh-reviewer')
            if 'extensions' not in ordered:
                verify_clients(codex=False)
        elif component == 'pi-packages':
            pi_action(ctx, agent, 'update')
            if pi_managed:  # Successful update already verifies before pruning.
                checked.add('pi')
        elif component == 'workflows':
            if installed['workflows']:
                startup = sync_codex(native, ctx)
            if pi_managed:
                for action in PI_WORKFLOW:
                    pi_action(ctx, agent, action)
        elif component == 'codex-plugins':
            update_codex_plugins(native, ctx, startup, lambda: verify_clients(pi=False))
        elif component == 'codegraph':
            import tool_updates
            report = tool_updates.update_codegraph(ctx)
            print(report)
            tool_updates.repair_registration(ctx)
            if pi_present:
                pi_action(ctx, agent, 'configure-codegraph')
            verify_clients()
            # An unverified client may still use a versioned executable.
            if {'codex', 'pi'} <= checked:
                tool_updates.prune_codegraph(ctx, report['after'])
        else:
            native.update_component(ctx, component, verify_clients)
        if component == ordered[-1] and 'workflows' in ordered:
            verify_clients(codex='codex' not in checked, pi='pi' not in checked)

    if not ordered:
        print('No managed components installed.')
        return 0
    for component in ordered:
        print(f'Checking {component} ...', flush=True)
        try:
            apply(component)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            print(f'{component}: {error}', file=sys.stderr)
            return 1
    print('Update complete. Restart the affected clients.')
    return 0


if __name__ == '__main__':
    home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex').expanduser()
    scripts = home / 'skills/manage-codex-workflows/scripts'
    if not (scripts / 'update.py').is_file():
        sys.exit(f'Missing Codex manager: {scripts / "update.py"}')
    sys.path.insert(0, str(scripts))
    import update
    if hasattr(update, 'sync_workflows'):
        sys.exit('Update the skills checkout before running this version of update_agent_tool.')
    sys.exit(run_updates(update))
