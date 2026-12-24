import subprocess
import unittest
from pathlib import Path


HELPER = Path(__file__).resolve().parents[2] / "function/eda.zsh"
MOUNTS = """fuse.sshfs lianghuaxiao@192.168.6.20:/data/workspaces/lianghuaxiao /home/banana/remote_eda/lianghuaxiao
fuse.sshfs test@192.168.6.20:/data/bak /home/banana/remote_eda/test/bak
fuse.sshfs test@192.168.6.20:/data/test_cases /home/banana/remote_eda/test/test_cases
fuse.sshfs test@192.168.6.20:/data/workspaces/test /home/banana/remote_eda/test/workspaces"""


class EdaTests(unittest.TestCase):
    def run_helper(self, action, mounts="", online=True, busy=False, before="", unit_files="", rc=0):
        self.assertTrue(HELPER.exists(), "missing EDA commands")
        result = subprocess.run(["zsh", "-fc", """
            exec 3>&2
            timeout() { print -u3 probe; return "$probe_rc" }
            systemctl() {
                started=yes
                print -u2 -- "$@"
                [[ $2 == list-unit-files ]] && print -r -- "$unit_files"
                return "$mock_rc"
            }
            unit_files=$7
            mock_rc=$8
            findmnt() {
                if [[ $action_name == eda-on && $started == no ]]; then
                    print -r -- "$before"
                else
                    print -r -- "$fixture"
                fi
            }
            fusermount3() { print -u2 -- "$@"; return "$busy" }
            started=no
            action_name=$5
            before=$6
            fixture=$2
            probe_rc=$3
            busy=$4
            source "$1" || exit 1
            "$5"
        """, "test", str(HELPER), mounts,
            str(int(not online)), str(int(busy)), action, before, unit_files, str(rc)],
            env={"HOME": "/home/banana", "PATH": "/nonexistent"},
            executable="/usr/bin/zsh", capture_output=True, text=True, timeout=3)
        return result

    def test_source_has_no_side_effects(self):
        result = self.run_helper("true")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_offline_skips_start_and_status_lists_mounts(self):
        result = self.run_helper("eda-on", online=False)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("--user start", result.stderr)
        result = self.run_helper("eda-status", MOUNTS, online=False)
        self.assertIn("offline", result.stdout)
        self.assertIn("test/workspaces", result.stdout)

    def test_start_requires_all_four_sources(self):
        result = self.run_helper("eda-on", MOUNTS)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--user start sshfs-remote-eda-lianghuaxiao.service", result.stderr)
        self.assertEqual(result.stderr.count("sshfs-remote-eda-"), 4)
        self.assertNotEqual(self.run_helper("eda-on", MOUNTS.replace("/data/bak", "/other")).returncode, 0)

    def test_busy_and_foreign_mounts_are_protected(self):
        result = self.run_helper("eda-off", MOUNTS.splitlines()[0], busy=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("lianghuaxiao.service", result.stderr)
        result = self.run_helper("eda-off", MOUNTS.splitlines()[1].replace("/data/bak", "/other"))
        self.assertNotIn("-u /home/banana/remote_eda/test/bak", result.stderr)
        self.assertNotIn("test-bak.service", result.stderr)
        self.assertNotEqual(result.returncode, 0)

    def test_off_without_mounts_stops_retries_without_network(self):
        result = self.run_helper("eda-off")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--user stop", result.stderr)
        self.assertNotIn("probe", result.stderr)

    def test_occupied_target_prevents_start_and_stacked_mount_prevents_stop(self):
        own = MOUNTS.splitlines()[1]
        foreign = own.replace("/data/bak", "/other")
        result = self.run_helper("eda-on", MOUNTS, before=foreign)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("--user start", result.stderr)
        result = self.run_helper("eda-off", foreign + "\n" + own)
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("-u /home/banana/remote_eda/test/bak", result.stderr)

    def test_already_mounted_skips_start(self):
        result = self.run_helper("eda-on", MOUNTS, before=MOUNTS)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("--user start", result.stderr)

    def test_startup_changes_only_the_four_units_without_network(self):
        for action in ("enable", "disable"):
            with self.subTest(action=action):
                result = self.run_helper("eda-" + action, MOUNTS, online=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stderr.split(), [
                    "--user", action, "sshfs-remote-eda-lianghuaxiao.service",
                    "sshfs-remote-eda-test-bak.service", "sshfs-remote-eda-test-test_cases.service",
                    "sshfs-remote-eda-test-workspaces.service"])
                self.assertEqual(self.run_helper("eda-" + action, rc=5).returncode, 5)

    def test_status_matches_startup_by_unit_even_when_offline(self):
        files = """sshfs-remote-eda-test-workspaces.service disabled enabled
sshfs-remote-eda-lianghuaxiao.service enabled disabled
sshfs-remote-eda-test-bak.service masked enabled"""
        result = self.run_helper("eda-status", MOUNTS, online=False, unit_files=files)
        self.assertIn("lianghuaxiao mounted (startup enabled)", result.stdout)
        self.assertIn("test/bak mounted (startup masked)", result.stdout)
        self.assertIn("test/test_cases mounted (startup unknown)", result.stdout)
        self.assertIn("test/workspaces mounted (startup disabled)", result.stdout)

    def test_status_preserves_mount_info_when_systemctl_fails(self):
        result = self.run_helper("eda-status", MOUNTS, rc=1)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout.count("mounted (startup unknown)"), 4)
