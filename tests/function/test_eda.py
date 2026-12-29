import subprocess
import unittest
import tempfile
from pathlib import Path


HELPER = Path(__file__).resolve().parents[2] / "function/eda.zsh"
MOUNTS = """fuse.sshfs lianghuaxiao@192.168.6.20:/data/workspaces/lianghuaxiao /home/banana/remote_eda/lianghuaxiao
fuse.sshfs test@192.168.6.20:/data/bak /home/banana/remote_eda/test/bak
fuse.sshfs test@192.168.6.20:/data/test_cases /home/banana/remote_eda/test/test_cases
fuse.sshfs test@192.168.6.20:/data/workspaces/test /home/banana/remote_eda/test/workspaces"""


class EdaTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.units = self.root / "systemd/user"
        self.units.mkdir(parents=True)
        for row in MOUNTS.splitlines():
            _, source, target = row.split()
            name = target.split("/remote_eda/")[1].replace("/", "-")
            (self.units / f"sshfs-remote-eda-{name}.service").write_text(
                "[Service]\nExecStart=/usr/bin/sshfs -o BatchMode=yes " + chr(92) + "\n  "
                + source + " " + target + "\n")

    def run_helper(self, action, mounts="", online=True, busy=False, before="", unit_files="", rc=0, posix=False,
                   unreachable=""):
        self.assertTrue(HELPER.exists(), "missing EDA commands")
        result = subprocess.run(["zsh", "-fc", """
            exec 3>&2
            timeout() {
                print -u3 -- probe "$@"
                [[ -n $unreachable && $6 == "$unreachable" ]] && return 1
                return "$probe_rc"
            }
            unreachable=$9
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
            str(int(not online)), str(int(busy)), action, before, unit_files, str(rc), unreachable],
            env={"HOME": "/home/banana", "PATH": "/usr/bin", "XDG_CONFIG_HOME": str(self.root),
                 "POSIXLY_CORRECT": "1" if posix else ""},
            executable="/usr/bin/zsh", capture_output=True, text=True, timeout=3)
        return result

    def test_existing_shells_read_mount_paths_without_a_port_suffix(self):
        unit = self.units / "sshfs-remote-eda-test-bak.service"
        unit.write_text(unit.read_text().rstrip() + " -p 2222\n")
        rows = subprocess.check_output(
            ["python3", str(HELPER.with_name("sshfs_create.py")), "list"],
            env={"PATH": "/usr/bin", "XDG_CONFIG_HOME": str(self.root)}, text=True,
        )
        self.assertCountEqual([line.split(maxsplit=1)[1] for line in rows.splitlines()],
                              [line.split(maxsplit=1)[1] for line in MOUNTS.splitlines()])

    def test_source_has_no_side_effects(self):
        result = self.run_helper("true")
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, "", ""))

    def test_independent_ports_share_probes_only_for_equivalent_endpoints(self):
        for name, option in (("test-bak", "-p2222"), ("test-test_cases", "-o Port=02222"),
                             ("test-workspaces", "-p 0022")):
            unit = self.units / f"sshfs-remote-eda-{name}.service"
            unit.write_text(unit.read_text().rstrip() + " " + option + "\n")
        files = "\n".join(f"{f.name} enabled enabled" for f in self.units.glob("*.service"))
        self.assertEqual(self.run_helper("eda-status", MOUNTS, unit_files=files).returncode, 0)
        for action in ("eda-status", "eda-on"):
            with self.subTest(action=action):
                result = self.run_helper(action, MOUNTS, unit_files=files, unreachable="2222")
                self.assertNotEqual(result.returncode, 0)
                probes = [line for line in result.stderr.splitlines() if line.startswith("probe ")]
                self.assertCountEqual(probes, [f"probe 4 ssh-keyscan -T 3 -p {port} 192.168.6.20"
                                               for port in (22, 2222)])
                self.assertIn("192.168.6.20:2222 SSH offline", result.stdout)
                self.assertIn("192.168.6.20 SSH online", result.stdout)
                if action == "eda-on":
                    self.assertIn("--user start", result.stderr)
                    self.assertIn("test-workspaces.service", result.stderr)
                    self.assertIn("lianghuaxiao.service", result.stderr)
                    self.assertNotIn("test-test_cases.service", result.stderr)
                    self.assertNotIn("test-bak.service", result.stderr)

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

    def test_other_host_and_custom_target_are_discovered(self):
        extra = "sshfs-remote-eda-lab.service"
        (self.units / extra).write_text(
            "[Service]\nExecStart=/usr/bin/sshfs lab@192.0.2.3:/work /tmp/lab\n")
        new_mount = MOUNTS + "\nfuse.sshfs lab@192.0.2.3:/work /tmp/lab"
        for action in ("eda-enable", "eda-disable", "eda-on", "eda-off", "eda-status"):
            with self.subTest(action=action):
                result = self.run_helper(action, new_mount)
                self.assertIn(extra, result.stderr)
                if action in ("eda-on", "eda-status"):
                    self.assertIn("192.0.2.3 SSH online", result.stdout)
                    self.assertIn("/tmp/lab mounted", result.stdout)
                if action == "eda-off":
                    self.assertIn("-u /tmp/lab", result.stderr)

    def test_options_around_quoted_mount_operands(self):
        unit = self.units / "sshfs-remote-eda-test-bak.service"
        unit.write_text('[Service]\nExecStart=/usr/bin/sshfs -f "test@192.168.6.20:/data/bak" '
                        '"%h/remote_eda/test/bak" -o reconnect,IdentityFile=%h/.ssh/key -p 2222\n')
        files = "\n".join(f"{f.name} enabled enabled" for f in self.units.glob("*.service"))
        result = self.run_helper("eda-status", MOUNTS, unit_files=files)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("test/bak mounted", result.stdout)

    def test_trailing_port_options_agree_in_posix_mode(self):
        unit = self.units / "sshfs-remote-eda-test-bak.service"
        unit.write_text(unit.read_text().rstrip() + " -p2222 -o reconnect,Port=02222\n")
        result = self.run_helper("eda-enable", posix=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_attached_sshfs_option_values(self):
        unit = self.units / "sshfs-remote-eda-test-bak.service"
        unit.write_text(unit.read_text().replace("sshfs ", "sshfs -f -p2222 -oIdentityFile=%h/.ssh/key "))
        result = self.run_helper("eda-enable")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_misplaced_or_ambiguous_start_cannot_unmount(self):
        unit = self.units / "sshfs-remote-eda-test-bak.service"
        start = "ExecStart=/usr/bin/sshfs test@192.168.6.20:/data/bak /home/banana/remote_eda/test/bak"
        for content in (
            "[Unit]\n" + start,
            "[Service]\n" + start + "\n  ExecStart = /bin/false",
            "[Service]\n" + start.replace("sshfs ", "sshfs extra "),
            "[Service]\n" + start.replace("sshfs ", "sshfs -o "),
            "[Service]\n" + start + " -p",
            "[Service]\n" + start + " -p -f",
            "[Service]\n" + start + " -p 65536",
            "[Service]\n" + start + " -o Port=0",
            "[Service]\n" + start + " -oport=invalid",
            "[Service]\n" + start + " -o reconnect,PORT=65536",
            "[Service]\n" + start + " -p 2222 -oPort=23",
            "[Service]\n" + start + " -oPort=22,port=23",
            "[Service]\n" + start + " -fo IdentityFile=%h/.ssh/key",
            "[Service]\n" + start + " -fp 2222",
            "[Service]\n" + start + " -CfoIdentityFile=%h/.ssh/key",
            "[Service]\n" + start + " -sfp2222",
            "[Service]\n" + start + " -o ''",
            "[Service]\n" + start + " -o $EXTRA",
            "[Service]\n" + start.replace("sshfs ", 'ssh"fs" '),
            "[Service]\n" + start.replace('/test/bak', '/test/"bak"'),
        ):
            with self.subTest(content=content):
                unit.write_text(content)
                result = self.run_helper("eda-off", MOUNTS)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("--user stop", result.stderr)
                self.assertNotIn("-u /home", result.stderr)
        unit.write_text("[Service]\n  " + start.replace("ExecStart=", "ExecStart = "))
        self.assertEqual(self.run_helper("eda-enable").returncode, 0)

    def test_malformed_unit_blocks_changes(self):
        (self.units / "sshfs-remote-eda-invalid.service").write_text("ExecStart=/bin/false")
        result = self.run_helper("eda-enable")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("--user enable", result.stderr)


class CreateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.target = self.home / "remote_eda/lab/projects"
        self.units = self.home / ".config/systemd/user"
        self.log = self.home / "calls"
        stub = self.home / "systemctl"
        stub.write_text('#!/bin/sh\necho "$@" >> "$HOME/calls"\nexit "$RC"\n')
        stub.chmod(0o700)
        self.args = ["--ip", "192.0.2.5", "--user", "lab", "--remote_path", "/projects",
                     "--local_path", str(self.target)]

    def create(self, *args, rc=0):
        return subprocess.run(["zsh", "-fc", 'source "$1"; shift; sshfs-create "$@"',
                               "test", str(HELPER), *args], cwd=self.home,
                              env={"HOME": str(self.home), "PATH": f"{self.home}:/usr/bin",
                                   "RC": str(rc)}, capture_output=True, text=True, timeout=4)

    def test_default_enabled_without_start_and_duplicate_refused(self):
        result = self.create(*self.args)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.target.is_dir())
        unit, = self.units.glob("sshfs-remote-eda-*.service")
        content = unit.read_text()
        self.assertIn("lab@192.0.2.5:/projects", content)
        self.assertIn(str(self.target), content)
        start = content.split("ExecStart=", 1)[1].split("\n\n", 1)[0]
        self.assertIn("-o reconnect", start)
        self.assertIn("ConnectTimeout=4", content)
        self.assertIn("Restart=no", content)
        calls = self.log.read_text().splitlines()
        self.assertIn("--user enable " + unit.name, calls)
        self.assertFalse(any("start" in c or "--now" in c for c in calls))
        for dest in (self.target, self.target / "child", self.target.parent):
            self.assertNotEqual(self.create(*self.args[:-1], str(dest)).returncode, 0)
        self.assertEqual(unit.read_text(), content)
        self.assertEqual(self.log.read_text().splitlines(), calls)

    def test_disenable_and_help(self):
        help_result = self.create("--help")
        self.assertEqual(help_result.returncode, 0)
        self.assertIn("--disenable", help_result.stdout)
        self.assertFalse(self.log.exists())
        result = self.create(*self.args, "--disenable")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.target.is_dir())
        self.assertEqual(self.log.read_text().splitlines(), ["--user daemon-reload"])

    def test_bad_arguments_and_occupied_directory_do_not_write_units(self):
        for index, bad in [(1, "999.0.0.0"), (3, "-oProxyCommand=x"), (5, "/bad\nExecStart=x"),
                           (7, "relative"), (7, str(self.home / "a;echo"))]:
            args = self.args.copy()
            args[index] = bad
            self.assertNotEqual(self.create(*args).returncode, 0)
        self.assertNotEqual(self.create(*self.args[:-2]).returncode, 0)
        self.target.mkdir(parents=True)
        (self.target / ".keep").touch()
        self.assertNotEqual(self.create(*self.args).returncode, 0)
        self.assertFalse(self.log.exists())
        self.assertFalse(list(self.units.glob("*.service")))

    def test_disenable_refuses_a_leftover_startup_link(self):
        unit = self.units / "sshfs-remote-eda-lab-projects.service"
        link = self.units / "default.target.wants" / unit.name
        link.parent.mkdir(parents=True)
        link.symlink_to(unit)
        result = self.create(*self.args, "--disenable")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(unit.exists())
        self.assertTrue(link.is_symlink())
        self.assertFalse(self.log.exists())

    def test_systemctl_error_is_reported(self):
        result = self.create(*self.args, rc=5)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("systemctl", result.stderr)
        self.assertIn("systemctl --user enable sshfs-remote-eda-lab-projects.service", result.stderr)
