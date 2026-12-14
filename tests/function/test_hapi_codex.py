import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


FUNCTIONS = Path(__file__).resolve().parents[2] / "function/function.zsh"


class HapiCodexTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.codex_home = root / "Codex home"
        self.codex_home.mkdir()
        self.config = self.codex_home / "config.toml"
        self.config.write_text('# Existing Codex configuration\n')
        self.bin_dir = root / "bin"
        self.bin_dir.mkdir()
        stub = self.bin_dir / "hapi"
        stub.write_text(
            '#!/bin/sh\n'
            'printf "%s\\0" "$CODEX_HOME" "$@"\n'
            'exit "$HAPI_TEST_STATUS"\n'
        )
        stub.chmod(0o755)

    def check_launch(self, command, args, expected, status=0):
        result = subprocess.run(
            ["zsh", "-f", "-u", "-c", 'source "$1" || exit; shift; "$@"',
             "_", str(FUNCTIONS), command, *args],
            env={
                **os.environ,
                "PATH": f"{self.bin_dir}{os.pathsep}{os.environ['PATH']}",
                "CODEX_HOME": str(self.codex_home),
                "HAPI_TEST_STATUS": str(status),
            },
            capture_output=True,
            check=False,
            timeout=10,
        )
        self.assertEqual(result.returncode, status, result.stderr.decode())
        self.assertEqual(
            result.stdout.decode().split("\0"),
            [str(self.codex_home), "codex", *expected, ""],
        )
        self.assertEqual(list(self.codex_home.iterdir()), [self.config])
        self.assertEqual(self.config.read_text(), '# Existing Codex configuration\n')

    @unittest.skipUnless(shutil.which("node"), "npm launcher requires Node.js")
    def test_npm_launcher_runs_native_hapi_and_falls_back_if_missing(self):
        launcher = self.bin_dir.parent / "npm prefix/@twsxtd/hapi/bin/hapi.cjs"
        launcher.parent.mkdir(parents=True)
        launcher.write_text(
            '#!/usr/bin/env node\n'
            'exports.getBinaryPath = () => __dirname + "/native hapi";\n'
            'if (require.main === module) {\n'
            '  process.stdout.write([process.env.CODEX_HOME, ...process.argv.slice(2), ""].join("\\0"));\n'
            '  process.exitCode = 91;\n'
            '}\n'
        )
        launcher.chmod(0o755)
        hapi = self.bin_dir / "hapi"
        native = hapi.rename(launcher.with_name("native hapi"))
        hapi.symlink_to(launcher)

        args = ["--", "prompt with spaces", ""]
        self.check_launch("c_hapi", args, args, status=37)
        self.check_launch("tc_hapi", args, ["-c", 'model_provider="custom"', *args])
        native.unlink()
        self.check_launch("c_hapi", args, args, status=91)

    def test_default_launch_has_no_provider_override(self):
        self.check_launch("c_hapi", [], [])

    def test_token_launch_selects_the_custom_provider(self):
        self.check_launch("tc_hapi", [], ["-c", 'model_provider="custom"'])

    def test_provider_override_precedes_argument_delimiter(self):
        args = ["--model", "test-model", "--", "prompt with spaces", "", "-p"]
        self.check_launch("tc_hapi", args, ["-c", 'model_provider="custom"', *args])

    def test_resume_keeps_native_thread_id_before_override(self):
        self.check_launch(
            "tc_hapi", ["resume", "native-thread-id", "--model", "test-model"],
            ["resume", "native-thread-id", "-c", 'model_provider="custom"',
             "--model", "test-model"],
        )

    def test_resume_last_keeps_subcommand_first(self):
        self.check_launch(
            "tc_hapi", ["resume", "--last", "--all"],
            ["resume", "-c", 'model_provider="custom"', "--last", "--all"],
        )

    def test_native_only_subcommands_are_forwarded_first(self):
        for subcommand in ("fork", "exec", "review", "login", "logout"):
            with self.subTest(subcommand=subcommand):
                self.check_launch(
                    "tc_hapi", [subcommand],
                    [subcommand, "-c", 'model_provider="custom"'],
                )

    def test_default_launch_propagates_hapi_status_and_arguments(self):
        args = ["--", "prompt with spaces"]
        self.check_launch("c_hapi", args, args, status=37)


if __name__ == "__main__":
    unittest.main()
