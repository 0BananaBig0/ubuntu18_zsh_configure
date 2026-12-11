# ubuntu18_zsh_configure
ubuntu18_zsh_configure
a personal zsh configure only for using zinit to execute the source commands.

The plugin and its functions require Zsh. Exported environment variables carry
over when starting Bash, but functions and aliases do not.

`add_to_env_var` adds existing directories once, preserving the position of any
entry already present. It accepts `before` (default), `after`, and the existing
Chinese equivalents. Invalid positions and missing directories return failure.

`clean_vim_undo` sources `~/.vim/vimrc` in headless Vim and deletes regular files
last modified more than 30 days ago from every configured undo directory. It
prints the number deleted, keeps newer files, symlinks and subdirectories, and
does not scan subdirectories. Missing directories are skipped. Configuration
errors, relative paths (including `.`), `/`, and the home directory cause failure
before cleanup. Use absolute paths; `:set undodir=...` expands `~` and environment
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

Interactive startup checks in the background on the first launch and again
on the first launch at least seven days after a successful check. Each log
folder has its own `.hapi-log-cleanup` timestamp and lock. No cleanup runs
when no interactive shell starts; use `clean_hapi_logs` to run it immediately.

Use `status_codex_skills` to inspect the skills checkout, including new files.
`update_codex_skills ''` pulls. Supplying a commit message also publishes local
changes. After a failed push, rerun the upload with a message to publish the
existing commit.

Run the regression checks with Zsh and Python 3:

```sh
python3 tests/test_plugin.py
python3 tests/test_java.py
python3 tests/function/test_clean_vim_undo.py
python3 tests/function/test_clean_vim_undo_weekly.py
python3 tests/function/test_clean_hapi_logs.py
python3 tests/function/test_codex_profile_hooks.py
python3 tests/function/test_hapi_codex.py
python3 tests/function/test_update_codex_skills.py
zsh -n ubuntu18_zsh_configure.plugin.zsh
zsh -n function/function.zsh
zsh -n function/clean_vim_undo.zsh
zsh -n function/clean_hapi_logs.zsh
```

The tests exercise environment updates, project-root discovery, and optional
startup sections using temporary installation layouts.

Java discovery retains the existing `/usr/lib/jvm` search, preference for real
directories containing `latest`, `bin/java` and `jre/bin/java` support, and
returned alias paths. Versions come from `java -version`, retaining update and
build suffixes for `sort -V`; repeated aliases of one executable are queried
once per call. `_check_java_version` checks the active Java on `PATH` against
the existing Java 11 threshold, including legacy `1.8` version syntax.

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
python3 tests/benchmark_root.py /tmp/zinit-original-functions.zsh function/function.zsh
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
