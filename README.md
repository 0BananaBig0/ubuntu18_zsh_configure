# ubuntu18_zsh_configure
ubuntu18_zsh_configure
a personal zsh configure only for using zinit to execute the source commands.

The plugin and its functions require Zsh. Exported environment variables carry
over when starting Bash, but functions and aliases do not.

To compile the plugin and its helpers during installation and updates, use
the following Zinit settings in `~/.zshrc`. The explicit compile list includes
the main plugin because it replaces Zinit's default selection.

```zsh
if [[ -o interactive && -z ${ZSH_EXECUTION_STRING-} ]]; then
    zinit ice wait='1' lucid compile'*.plugin.zsh;function/*.zsh'
else
    zinit ice lucid compile'*.plugin.zsh;function/*.zsh'
fi
zinit light 0BananaBig0/ubuntu18_zsh_configure
```

If you maintain a trusted checkout at `~/ubuntu18_zsh_configure`, replace
the final line with `zinit light "$HOME/ubuntu18_zsh_configure"`. Keep one
loader so new shells use your edits. Check `whence -v update_agent_tool`
in a fresh interactive shell. Preserve any work in the old Zinit clone.

`add_to_env_var` adds existing directories once, preserving the position of any
entry already present. It accepts `before` (default), `after`, and the existing
Chinese equivalents. Invalid positions, missing directories and paths containing
a colon return failure. `add_to_multiple_env_vars` skips missing optional
subdirectories, including when `errexit` is enabled.

For packages under `/data/bosios/node_modules`, including `@scope/package`,
startup adds a `lib` directory
only when it contains a native library (`.a`, `.so` or a versioned `.so`).
If adding package paths would grow an individual variable beyond 120 KiB,
startup warns and keeps its previous value. This leaves room below Linux's
128 KiB per-string limit on systems with 4 KiB pages.

ROS Melodic startup updates `ROS_HOSTNAME` and `ROS_MASTER_URI` together
after setup succeeds and `hostname -I` returns a usable first address.
For IPv6, the plugin uses Python 3 to validate the address and brackets it
in the master URI. If validation fails, the previous settings stay in place.

`clean_vim_undo` sources `~/.vim/vimrc` in headless Vim and deletes regular files
last modified more than 30 days ago from every configured undo directory. It
prints the number deleted, keeps newer files, symlinks and subdirectories, and
does not scan subdirectories. Missing directories are skipped. Configuration
errors, relative paths (including `.`), `/`, and the home directory cause failure
before cleanup. Paths resolving to the same directory share one scan.
Use absolute paths; `:set undodir=...` expands `~` and environment
variables using Vim's normal option handling.
This requires Vim with `readdir()` (Vim 8.1.1485 or newer) and a vimrc compatible
with that Vim. Unsupported Vim versions are rejected before loading the vimrc;
sourcing the vimrc runs its normal initialization commands. Deleted files' saved
undo history is lost.

To load and run it without restarting Zsh:

```zsh
source function/clean_vim_undo.zsh
clean_vim_undo
```

After the plugin finishes environment and `PATH` setup in interactive Zsh, it
runs this cleanup in the background on the first launch, then on the first
launch at least seven days after the last
successful cleanup. Zinit's existing `wait` setting still controls when the
plugin loads. The vimrc and timestamp checks also run in the background, using
one detached worker per interactive plugin load. The weekly check uses Zsh's
native file-age qualifier; it needs no cron job or continuously running timer.
A native `zsh/system` file lock prevents
duplicate cleanup from simultaneous terminals. Successful runs are quiet;
failures leave the timestamp unchanged and retry on the next launch.

The timestamp is `${XDG_STATE_HOME:-$HOME/.local/state}/ubuntu18_zsh_configure/vim-undo-cleanup`.
Noninteractive shells and installations without `~/.vim/vimrc` skip the check.

`tcodex` and `tc_hapi` select the `custom` model provider configured in
`$CODEX_HOME/config.toml`. Both share the hook approvals used by plain `codex`.
Use `c_hapi` to launch HAPI with the default Codex provider.

Run `clean_hapi_logs` in Zsh to delete HAPI's timestamped CLI and runner logs
last modified more than 30 days ago. It reads `$HAPI_HOME/logs` at runtime and
skips logs for running local processes, symlinks, and subdirectories. This
leaves HAPI's database and session state untouched. The plugin defaults
`HAPI_HOME` to `$HOME/.local/.codex_home/hapi` unless you already set it.

CodeBuddy stores its configuration and data in `$CODEBUDDY_CONFIG_DIR`. The
plugin defaults it to `$HOME/.local/.codex_home/codebuddy` unless you already set
it, so a preset value is respected. Move an existing `~/.codebuddy` directory to
that path to keep settings, skills, history and session state after a restart.

Interactive startup checks in the background on the first launch and again
on the first launch at least seven days after a successful check. Each log
folder has its own `.hapi-log-cleanup` timestamp and lock. No cleanup runs
when no interactive shell starts; use `clean_hapi_logs` to run it immediately.

Use `update_agent_tool` for combined updates. Its coordinator in
`function/update_agent_tool.py` calls scoped operations in each installed
manager under `$CODEX_HOME/skills`. Both use `manage-codex-workflows/shared`.

- Run `update_agent_tool` for installed components or select targets with
  `update_agent_tool extensions workflows`. Use `--help` for the full list.
- Use `update_agent_tool --codex-only workflows` to skip Pi.
- Review proposed changes before accepting. If a step fails, earlier steps
  can remain applied. Restart affected clients after a successful update.

Use `status_codex_skills` to inspect the skills checkout, including new files.
`update_codex_skills ''` pulls an existing checkout or initializes one without
a second fetch. Supplying a commit message also publishes local changes.
Only staged changes create a commit. Stash metadata and uncommitted changes
inside submodules do not block a retry.
After a failed push, rerun the upload with a message to publish the
existing commit. Uploads require a checked-out branch with a remote upstream
and a resolved index. The helper pushes only that branch to its upstream,
even if the local branch has a different name or Git normally pushes all
matching branches.
Finish or abort any pending merge, rebase, cherry-pick, revert or bisect first.

The font installers use `fc-query` to check downloaded files before copying.
They use `flock` from util-linux to lock the destination directory through
verification and rollback. If another installation holds the lock, the
second installer stops. Retry after the first finishes.
If installation or cache verification fails, they restore the previous files
and remove newly added fonts. If restoration fails, the error reports where
the recovery copies remain.

The test tree mirrors the source tree. `tests/test_plugin.py` covers the plugin
entry point. Tests for scripts in `function/` and the root discovery benchmark
live in `tests/function/`. Run the full suite from the repository root with
Zsh and Python 3.

```sh
python3 -B -m unittest discover -s tests
for file in *.zsh function/*.zsh; do zsh -n "$file" || exit 1; done
```

The tests use temporary layouts, local Git remotes and offline font archives.

`backup_linux_config` skips `~/.gdbinit` and leaves any existing
`others/.gdbinit` template untouched. If the template exists,
`restore_linux_config` replaces `~/.gdbinit` without keeping a backup copy.
It substitutes the local GCC Python path for `__GCC_PYTHON_PATH__` when available.

`backup_linux_config` and `restore_linux_config` use Python 3 when processing
`coc-settings.json`. Backup removes the top-level `xml.java.home` setting.
Restore adds it only if the active Java is missing or too old and discovery
finds Java 11 or newer. Both helpers replace each transformed configuration
file only after that file is ready. A later failure can leave earlier files updated.

Java discovery retains the existing `/usr/lib/jvm` search, preference for real
directories containing `latest`, `bin/java` and `jre/bin/java` support, and
returned alias paths. Versions come from `java -version`, retaining update and
build suffixes for `sort -V`; repeated aliases of one executable are queried
once per call. `_check_java_version` checks the active Java on `PATH` against
the existing Java 11 threshold, including legacy `1.8` version syntax.
During CoC restoration, compatible discovery checks real `latest` directories
first. A single distinct version needs no sorting. If version comparison
fails, restoration stops before replacing the CoC settings.

Java checks use local Fedora/Rocky/Ubuntu-style layouts and sample version
outputs. They do not install packages or run containers.

On Fedora 44/WSL2 with Zsh 5.9 and Java 25, five matching JVM directories
resolve to one Java executable. Discovery took 142.01 ms before and 33.05 ms
after per lookup (five samples, ten lookups each, including shell launch and
sourcing); both returned `/usr/lib/jvm/jre-openjdk`. To reproduce, run each
timing command five times and divide the median wall time by ten:

```sh
git show 4c9acde:function/function.zsh > /tmp/zinit-java-baseline.zsh
/usr/bin/time -p zsh -f -c 'source "$1"; repeat 10 { _find_latest_jdk >/dev/null || exit 1; }' benchmark /tmp/zinit-java-baseline.zsh
/usr/bin/time -p zsh -f -c 'source "$1"; repeat 10 { _find_latest_jdk >/dev/null || exit 1; }' benchmark function/function.zsh
```

To compare root-discovery performance against the committed version before
these optimizations:

```sh
git show 9ff9f1e:function/function.zsh > /tmp/zinit-original-functions.zsh
python3 tests/function/benchmark_root.py /tmp/zinit-original-functions.zsh function/function.zsh
```

The benchmark uses depths of 5, 25, and 100 directory levels, with 20 lookups
per sample and seven samples per version. It reports median wall time, including
shell launch and function sourcing; it does not measure full plugin startup.

Measured on 2026-10-03 with Zsh 5.9 on x86_64 WSL2/Linux
6.18.33.2-microsoft-standard-WSL2:

| Directory depth | Before, ms/lookup | After, ms/lookup |
| --- | ---: | ---: |
| 5 | 6.43 | 0.71 |
| 25 | 31.68 | 1.57 |
| 100 | 131.17 | 6.45 |
