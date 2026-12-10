import os
from pathlib import Path
import subprocess
import tempfile
import unittest


FUNCTIONS = Path(__file__).resolve().parents[2] / "function/function.zsh"
CONFIG = """model_provider = "openai"
[hooks.state."ponytail@ponytail:hooks/claude-codex-hooks.json:user_prompt_submit:0:0"]
enabled = true
trusted_content_hash = "sha256:example"
"""


class CodexLauncherTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.codex_dir = root / "Codex home"
        self.codex_dir.mkdir()
        self.config = self.codex_dir / "config.toml"
        self.config.write_text(CONFIG)
        self.bin_dir = root / "bin"
        self.bin_dir.mkdir()
        stub = self.bin_dir / "codex"
        stub.write_text(
            '#!/bin/sh\n'
            'printf "%s\\0" "$CODEX_HOME" "$@"\n'
            'exit "$CODEX_TEST_STATUS"\n'
        )
        stub.chmod(0o755)

    def launch(self, *args, status=0):
        result = subprocess.run(
            ["zsh", "-f", "-u", "-c", 'source "$1" || exit; shift; tcodex "$@"',
             "_", str(FUNCTIONS), *args],
            env={
                **os.environ,
                "CODEX_HOME": str(self.codex_dir),
                "PATH": f"{self.bin_dir}{os.pathsep}{os.environ['PATH']}",
                "CODEX_TEST_STATUS": str(status),
            },
            capture_output=True,
            check=False,
            timeout=10,
        )
        self.assertEqual(result.returncode, status, result.stderr.decode())
        self.assertEqual(self.config.read_text(), CONFIG)
        return result.stdout.decode().split("\0")

    def test_launch_uses_shared_config_without_creating_a_profile(self):
        actual = self.launch()
        self.assertEqual(list(self.codex_dir.iterdir()), [self.config])
        self.assertEqual(actual, [str(self.codex_dir), "-c", 'model_provider="custom"', ""])

    def test_launch_leaves_an_older_token_profile_untouched(self):
        profile = self.codex_dir / "token.config.toml"
        original = '# Existing profile with its own saved approval\n'
        profile.write_text(original)
        os.utime(profile, ns=(0, 0))
        args = ["resume", "native-thread-id", "--", "prompt with spaces", ""]
        actual = self.launch(*args, status=37)
        self.assertEqual(profile.read_text(), original)
        self.assertEqual(actual, [str(self.codex_dir), "-c", 'model_provider="custom"', *args, ""])


if __name__ == "__main__":
    unittest.main()
