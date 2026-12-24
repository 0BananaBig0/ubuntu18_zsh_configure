import subprocess
import unittest
from pathlib import Path


HELPER = Path(__file__).resolve().parents[2] / "function/eda.zsh"
MOUNTS = """fuse.sshfs lianghuaxiao@192.168.6.20:/data/workspaces/lianghuaxiao /home/banana/remote_eda/lianghuaxiao
fuse.sshfs test@192.168.6.20:/data/bak /home/banana/remote_eda/test/bak
fuse.sshfs test@192.168.6.20:/data/test_cases /home/banana/remote_eda/test/test_cases
fuse.sshfs test@192.168.6.20:/data/workspaces/test /home/banana/remote_eda/test/workspaces"""


class EdaTests(unittest.TestCase):
    def run_helper(self, action, mounts="", online=True, busy=False):
        self.assertTrue(HELPER.exists(), "missing EDA commands")
        result = subprocess.run(["zsh", "-fc", """
            timeout() { print -u2 probe; return "$probe_rc" }
            systemctl() { print -u2 -- "$@" }
            findmnt() { print -r -- "$fixture" }
            fusermount3() { print -u2 -- "$@"; return "$busy" }
            fixture=$2
            probe_rc=$3
            busy=$4
            source "$1" || exit 1
            "$5"
        """, "test", str(HELPER), mounts,
            str(int(not online)), str(int(busy)), action],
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
