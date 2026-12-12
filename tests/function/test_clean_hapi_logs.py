"""Exercise HAPI log cleanup without touching a real HAPI installation."""

import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest


REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "function/clean_hapi_logs.zsh"
PLUGIN = REPO / "ubuntu18_zsh_configure.plugin.zsh"
DEAD_LOG = "2020-01-02-03-04-05-pid-99999999-runner.log"  # Above Linux's PID limit.
WAIT_FOR_WORKER = '''
    wait_for_worker() {
        while [[ "$1" == <1-> ]] && kill -0 "$1" 2>/dev/null; do sleep 0.01; done
    }
'''


class CleanHapiLogsTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="hapi cleanup ")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.home = self.root / "custom hapi [1]"
        self.logs = self.home / "logs"
        self.logs.mkdir(parents=True)
        self.stamp = self.logs / ".hapi-log-cleanup"
        self.env = dict(os.environ, HOME=str(self.root), HAPI_HOME=str(self.home),
                        XDG_STATE_HOME=str(self.root / "state"))

    @staticmethod
    def set_age(path, days):
        timestamp = time.time() - days * 86400
        os.utime(path, (timestamp, timestamp))

    def log(self, name=DEAD_LOG, age=40, directory=None):
        path = (directory or self.logs) / name
        path.write_text("test log\n")
        self.set_age(path, age)
        return path

    def run_zsh(self, code, *args, script=SCRIPT, interactive=False, env=None):
        return subprocess.run(
            ["zsh", "-fic" if interactive else "-fc", 'source "$1" || exit; shift\n' + code,
             "hapi-test", str(script), *map(str, args)], cwd=self.root,
            env=self.env if env is None else env, capture_output=True, text=True, timeout=8,
        )

    def assert_success(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")

    def run_weekly(self, before="", env=None):
        self.assert_success(self.run_zsh(
            WAIT_FOR_WORKER + before + '\n_clean_hapi_logs_weekly || exit; wait_for_worker "$!"',
            interactive=True, env=env,
        ))

    def test_manual_cleanup_selects_only_old_hapi_logs(self):
        old_runner = self.log(age=30.01)
        old_cli = self.log(DEAD_LOG.replace("-runner", ""))
        recent = self.log(DEAD_LOG.replace("03-04-05", "03-04-06"), age=29.99)
        active = self.log(DEAD_LOG.replace("99999999", str(os.getpid())))
        pid_zero = self.log(DEAD_LOG.replace("99999999", "0"))
        unrelated = self.log("notes.log")
        malformed_date = self.log(DEAD_LOG.replace("2020", "abcd"))
        nested = self.logs / DEAD_LOG.replace("03-04-05", "03-04-07")
        nested.mkdir()
        nested_log = self.log(directory=nested)
        self.set_age(nested, 40)
        outside = self.log(directory=self.home)
        link = self.logs / DEAD_LOG.replace("03-04-05", "03-04-08")
        link.symlink_to(outside)
        old_mtime = outside.stat().st_mtime
        os.utime(link, (old_mtime, old_mtime), follow_symlinks=False)
        lookalike = self.root / "custom hapi 1" / "logs"
        lookalike.mkdir(parents=True)
        lookalike_log = self.log(directory=lookalike)

        self.assert_success(self.run_zsh("clean_hapi_logs"))
        self.assertFalse(old_runner.exists())
        self.assertFalse(old_cli.exists())
        for path in (recent, active, pid_zero, unrelated, malformed_date, nested_log,
                     outside, lookalike_log):
            self.assertTrue(path.is_file(), path)
        self.assertTrue(link.is_symlink())
        self.assertFalse(self.stamp.exists())

    def test_unset_home_or_missing_logs_is_a_noop(self):
        old = self.log()
        for setting in ('unset HAPI_HOME', 'HAPI_HOME=""', 'HAPI_HOME="$PWD/missing"'):
            with self.subTest(setting=setting):
                self.assert_success(self.run_zsh(setting + "; clean_hapi_logs"))
                self.assertTrue(old.exists())
                self.assertFalse((self.root / "missing").exists())

    def test_unsafe_home_is_rejected(self):
        old = self.log()
        for home in (self.home.name, "/", self.root.anchor + "tmp/.."):
            with self.subTest(home=home):
                result = self.run_zsh('HAPI_HOME="$1"; clean_hapi_logs', home)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("HAPI_HOME", result.stderr)
                self.assertTrue(old.exists())

    def test_symlinked_log_directory_is_not_cleaned(self):
        old = self.log()
        other = self.root / "other install"
        other.mkdir()
        (other / "logs").symlink_to(self.logs, target_is_directory=True)
        env = dict(self.env, HAPI_HOME=str(other))

        result = self.run_zsh("clean_hapi_logs", env=env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("symlink", result.stderr)
        self.run_weekly(env=env)
        self.assertTrue(old.exists())
        self.assertFalse(self.stamp.exists())

    def test_parent_after_link_or_missing_component_never_cleans_lexical_parent(self):
        for weekly in (False, True):
            for linked in (False, True):
                with self.subTest(weekly=weekly, linked=linked):
                    base = self.root / f"home-{weekly}-{linked}"
                    (base / "logs").mkdir(parents=True)
                    protected = self.log(directory=base / "logs")
                    actual = self.log()
                    child = base / "child"
                    if linked:
                        child.symlink_to(self.logs, target_is_directory=True)
                    env = dict(self.env, HAPI_HOME=str(child / ".."))
                    if weekly:
                        self.run_weekly(env=env)
                    else:
                        self.assert_success(self.run_zsh("clean_hapi_logs", env=env))
                    self.assertTrue(protected.exists())
                    self.assertFalse((base / "logs" / self.stamp.name).exists())
                    self.assertEqual(actual.exists(), not linked)
                    self.assertEqual(self.stamp.exists(), weekly and linked)

    def test_replaced_log_directory_cannot_redirect_cleanup(self):
        swap = '''
            logs="$1" moved="$2" other="$3"
            zmodload() {
                if [[ "$1 $2" == '-F zsh/files' ]]; then
                    command mv -- "$logs" "$moved" || return 1
                    command ln -s -- "$other" "$logs" || return 1
                fi
                builtin zmodload "$@"
            }
        '''
        for weekly in (False, True):
            with self.subTest(weekly=weekly):
                home = self.root / f"home-{weekly}"
                logs, moved, other = (home / name for name in ("logs", "moved", "other"))
                logs.mkdir(parents=True)
                other.mkdir()
                self.log(directory=logs)
                fresh = self.log(age=1, directory=other)
                command = '_clean_hapi_logs_weekly; wait_for_worker "$!"' if weekly else 'clean_hapi_logs'
                result = self.run_zsh(WAIT_FOR_WORKER + swap + command, logs, moved, other,
                                      interactive=weekly, env=dict(self.env, HAPI_HOME=str(home)))
                self.assert_success(result)
                self.assertTrue(logs.is_symlink(), "the swap must occur after candidate selection")
                self.assertTrue(fresh.is_file())
                self.assertFalse((moved / DEAD_LOG).exists())
                self.assertFalse((other / self.stamp.name).exists())
                self.assertEqual((moved / self.stamp.name).exists(), weekly)

    def test_interactive_plugin_startup_respects_hapi_home(self):
        old = self.log()
        default_logs = self.root / ".local/.codex_home/hapi/logs"
        default_logs.mkdir(parents=True)
        default_old = self.log(directory=default_logs)
        wait = WAIT_FOR_WORKER + 'wait_for_worker "$!"'
        result = self.run_zsh(wait, script=PLUGIN, interactive=True)
        self.assert_success(result)
        self.assertEqual(result.stdout, "")
        self.assertFalse(old.exists())
        self.assertTrue(self.stamp.is_file())
        self.assertTrue(default_old.exists())

        env = dict(self.env)
        del env["HAPI_HOME"]
        self.assert_success(self.run_zsh(wait, script=PLUGIN, interactive=True, env=env))
        self.assertFalse(default_old.exists(), "default is eligible despite the custom home's stamp")

    def test_noninteractive_plugin_startup_does_not_clean(self):
        old = self.log()
        self.assert_success(self.run_zsh(WAIT_FOR_WORKER + 'wait_for_worker "$!"', script=PLUGIN))
        self.assertTrue(old.exists())
        self.assertFalse(self.stamp.exists())

    def test_weekly_waits_seven_elapsed_days_since_success(self):
        self.stamp.touch()
        old = self.log()
        self.set_age(self.stamp, 6.999)
        self.run_weekly()
        self.assertTrue(old.exists())
        self.set_age(self.stamp, 7.001)
        self.run_weekly()
        self.assertFalse(old.exists())
        self.assertLess(time.time() - self.stamp.stat().st_mtime, 60)

    def test_failed_cleanup_does_not_advance_stamp_and_can_retry(self):
        self.stamp.touch()
        self.set_age(self.stamp, 8)
        last_success = self.stamp.stat().st_mtime_ns
        old = self.log()
        self.run_weekly("_hapi_clean_logs_here() { return 1; }")
        self.assertEqual(self.stamp.stat().st_mtime_ns, last_success)
        self.run_weekly()
        self.assertFalse(old.exists())
        self.assertGreater(self.stamp.stat().st_mtime_ns, last_success)

    def test_scheduler_does_not_follow_symlinked_state_files(self):
        old = self.log()
        outside = self.root / "outside"
        outside.write_text("keep me\n")
        self.set_age(outside, 8)
        for path in (self.stamp, self.logs / ".hapi-log-cleanup.lock"):
            with self.subTest(path=path.name):
                path.symlink_to(outside)
                self.run_weekly()
                self.assertTrue(old.exists())
                self.assertEqual(outside.read_text(), "keep me\n")
                self.assertTrue(path.is_symlink())
                path.unlink()

    def test_concurrent_workers_run_once_without_blocking_the_caller(self):
        calls = self.root / "calls"
        result = self.run_zsh(WAIT_FOR_WORKER + '''
            calls="$1"
            release="$2"
            _hapi_clean_logs_here() {
                print -r -- "$attempt" >> "$calls"
                if [[ "$attempt" == first ]]; then
                    repeat 200 {
                        [[ -f "$release" ]] && return 0
                        sleep 0.01
                    }
                    return 1
                fi
            }
            attempt=first
            _clean_hapi_logs_weekly || exit
            first=$!
            [[ "$first" == <1-> ]] || exit 1
            while kill -0 "$first" 2>/dev/null && [[ ! -s "$calls" ]]; do sleep 0.01; done
            attempt=second
            _clean_hapi_logs_weekly || exit
            wait_for_worker "$!"
            : > "$release"
            wait_for_worker "$first"
        ''', calls, self.root / "release", interactive=True)
        self.assert_success(result)
        self.assertEqual(calls.read_text().splitlines(), ["first"])
        self.assertTrue(self.stamp.is_file())


if __name__ == "__main__":
    unittest.main()
