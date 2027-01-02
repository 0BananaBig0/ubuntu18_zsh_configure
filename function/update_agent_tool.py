"""Update installed Codex and Pi workflows and shared tools."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys


PI_COMPONENTS = ('pi-packages', 'pi-reviewer')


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
                   cwd=None if action in ('verify', 'update', 'update-and-verify') else agent.anchor, check=True)


def run_updates(native, argv=None):
    manage = native.manage
    choices = (*native.COMPONENTS, *PI_COMPONENTS)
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
    installed = native.installed_components(ctx)
    installed['pi-packages'] = pi_present
    installed['pi-reviewer'] = pi_present and (agent / 'bin/pi-reviewer.ts').is_file()
    pi_managed = pi_present and (agent / 'AGENTS.md').is_file() and (
        '<!-- begin managed Pi workflow -->' in (agent / 'AGENTS.md').read_text())
    components = args.components or [c for c in choices if installed[c]]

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

    def register_graph():
        pi_action(ctx, agent, 'configure-codegraph')

    def apply(component):
        nonlocal startup
        if component == 'pi-reviewer':
            pi_action(ctx, agent, 'reviewer' if args.components else 'refresh-reviewer')
            if 'extensions' not in ordered:
                verify_clients(codex=False)
        elif component == 'pi-packages':
            if pi_managed and 'workflows' in ordered and 'pi' not in checked:
                pi_action(ctx, agent, 'update-and-verify')
                checked.add('pi')
            else:
                pi_action(ctx, agent, 'update')
        else:
            verify = (lambda: verify_clients(pi=False)) if component == 'codex-plugins' else verify_clients
            startup = native.update_component(ctx, component, verify, startup, register_graph if pi_present else None)
            if component == 'workflows' and pi_managed:
                pi_action(ctx, agent, 'workflows')
        if component == ordered[-1] and 'workflows' in ordered:
            verify_clients(codex='codex' not in checked, pi='pi' not in checked)

    return native.run_components(ordered, apply)


if __name__ == '__main__':
    home = Path(os.environ.get('CODEX_HOME') or Path.home() / '.codex').expanduser()
    scripts = home / 'skills/manage-codex-workflows/scripts'
    if not (scripts / 'update.py').is_file():
        sys.exit(f'Missing Codex manager: {scripts / "update.py"}')
    sys.path.insert(0, str(scripts))
    import update
    if not hasattr(update, 'installed_components'):
        # The previous manager still owns the combined entry point.
        sys.exit(update.main())
    sys.exit(run_updates(update))
