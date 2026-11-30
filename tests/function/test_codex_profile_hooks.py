import os
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest


FUNCTIONS = Path(__file__).resolve().parents[2] / "function/function.zsh"
HOOKS = """# BEGIN managed workflow startup
[[hooks.SessionStart]]
[[hooks.SessionStart.hooks]]
type = "command"
command = "startup"
# END managed workflow startup
# BEGIN managed RTK hook
[[hooks.PreToolUse]]
matcher = "Bash"
[[hooks.PreToolUse.hooks]]
type = "command"
command = "rtk"
# END managed RTK hook
"""
LOCAL = """[[hooks.PreToolUse]]
matcher = "Bash"
[[hooks.PreToolUse.hooks]]
type = "command"
command = "local"
[hooks.state."profile-specific-key"]
enabled = false
"""


class CodexProfileHookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.config = self.home / "config.toml"
        self.config.write_text('model_provider = "custom"\n' + HOOKS)
        stub = self.home / "codex"
        stub.write_text("#!/bin/sh\nexit 0\n")
        stub.chmod(0o755)

    def launch(self, command):
        result = subprocess.run(["zsh", "-f", "-c", 'source "$1"; "$2"', "_",
                                 str(FUNCTIONS), command],
                                env={**os.environ, "CODEX_HOME": str(self.home),
                                     "PATH": str(self.home) + os.pathsep + os.environ["PATH"]},
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_fresh_profiles_inherit_hook_groups_from_base(self):
        original = self.config.read_bytes()
        for command, profile in (("acodex", "account"), ("tcodex", "token"), ("dcodex", "token")):
            with self.subTest(command=command):
                self.launch(command)
                cfg = (self.home / (profile + ".config.toml")).read_text()
                self.assertNotIn("SessionStart", tomllib.loads(cfg).get("hooks", {}))
                self.assertNotIn("PreToolUse", tomllib.loads(cfg).get("hooks", {}))
                self.assertNotIn("# BEGIN managed", cfg)
        self.assertEqual(self.config.read_bytes(), original)

    def test_cached_profile_keeps_local_hook_index_state_and_settings(self):
        profile = self.home / "token.config.toml"
        profile.write_text('model_provider = "custom"\ncustom_setting = true\n' + HOOKS + LOCAL)
        self.launch("tcodex")
        doc = tomllib.loads(profile.read_text())
        self.assertTrue(doc["custom_setting"])
        self.assertEqual(doc["hooks"]["state"]["profile-specific-key"], {"enabled": False})
        self.assertNotIn("SessionStart", doc["hooks"])
        groups = doc["hooks"]["PreToolUse"]
        self.assertEqual([g["hooks"] for g in groups],
                         [[], [{"type": "command", "command": "local"}]])
        mtime = profile.stat().st_mtime_ns
        self.launch("dcodex")
        self.assertEqual(profile.stat().st_mtime_ns, mtime)

    def test_enabled_cached_hook_survives_when_inherited_hook_is_disabled(self):
        key = f'{self.config}:pre_tool_use:0:0'
        base = HOOKS + f'[hooks.state."{key}"]\nenabled = false\n'
        self.config.write_text(base)
        profile = self.home / "token.config.toml"
        profile.write_text(base)
        self.launch("tcodex")
        hooks = tomllib.loads(profile.read_text())["hooks"]
        self.assertEqual(hooks["PreToolUse"][0]["hooks"][0]["command"], "rtk")
        self.assertFalse(hooks["state"][key]["enabled"])

    def test_mixed_group_keeps_local_handler_at_its_original_native_key(self):
        profile = self.home / "token.config.toml"
        local_key = f"{profile}:pre_tool_use:0:1"
        copied_key = f"{profile}:pre_tool_use:0:0"
        profile.write_text(HOOKS + '[[hooks.PreToolUse.hooks]]\ntype = "command"\ncommand = "local"\n'
                           + f'[hooks.state."{local_key}"]\nenabled = false\n')
        self.launch("tcodex")
        hooks = tomllib.loads(profile.read_text())["hooks"]
        self.assertEqual(hooks["PreToolUse"][0]["hooks"][1]["command"], "local")
        self.assertFalse(hooks["state"][local_key]["enabled"])
        self.assertFalse(hooks["state"].get(copied_key, {}).get("enabled", True))
        self.assertNotIn("# BEGIN managed RTK hook", profile.read_text())

    def test_removing_startup_keeps_the_neighboring_profile_owned_rtk_block(self):
        profile = self.home / "account.config.toml"
        local_rtk = HOOKS[HOOKS.index("# BEGIN managed RTK hook"):].replace('"rtk"', '"local-rtk"')
        profile.write_text(HOOKS[:HOOKS.index("# BEGIN managed RTK hook")] +
                           "# local RTK commands below\n" + local_rtk)
        self.launch("acodex")
        self.assertIn("# local RTK commands below\n" + local_rtk, profile.read_text())
        self.assertNotIn("SessionStart", tomllib.loads(profile.read_text())["hooks"])

    def test_deduplicating_a_later_handler_keeps_the_first_handlers_markers(self):
        extra = '[[hooks.PreToolUse.hooks]]\ntype = "command"\ncommand = "helper"\n'
        self.config.write_text(HOOKS + extra)
        profile = self.home / "token.config.toml"
        profile.write_text((HOOKS + extra).replace('"rtk"', '"local-rtk"'))
        self.launch("tcodex")
        text = profile.read_text()
        self.assertIn("# BEGIN managed RTK hook", text)
        self.assertIn("# END managed RTK hook", text)
        self.assertEqual(tomllib.loads(text)["hooks"]["PreToolUse"][0]["hooks"],
                         [{"type": "command", "command": "local-rtk"}])

    def test_unmarked_base_hook_is_inherited(self):
        self.config.write_text('[[hooks.SessionStart]]\nhooks = [{type="command",command="hello"}]\n')
        self.launch("acodex")
        profile = tomllib.loads((self.home / "account.config.toml").read_text())
        self.assertFalse(profile.get("hooks", {}).get("SessionStart"))


if __name__ == "__main__":
    unittest.main()
