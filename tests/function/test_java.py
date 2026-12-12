"""Check Java matching with local fixtures: python3 tests/function/test_java.py."""

import json
from pathlib import Path
import shlex
import subprocess
import tempfile
import unittest


FUNCTIONS = Path(__file__).resolve().parents[2] / "function/function.zsh"


class JavaTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(prefix="zinit java ")
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        self.jvm = self.root / "jvm"
        self.source = FUNCTIONS.read_text(encoding="utf-8").replace(
            "/usr/lib/jvm", shlex.quote(str(self.jvm))
        )

    def java(self, home, output, exit_code=0, nested=False):
        binary = home / ("jre/bin/java" if nested else "bin/java")
        binary.parent.mkdir(parents=True, exist_ok=True)
        binary.write_text(
            "#!/bin/sh\n[ \"$1\" = -version ] || exit 2\n"
            + "printf 'called\\n' >> " + shlex.quote(str(home / "invocations")) + "\n"
            + "printf '%s\\n' " + shlex.quote(output) + " >&2\n"
            + "exit " + str(exit_code) + "\n"
        )
        binary.chmod(0o755)
        return binary

    def run_function(self, function, expected_status=0, java_bin=None):
        code = self.source + "\n"
        if java_bin:
            code += 'PATH="$1:$PATH"\n'
        result = subprocess.run(
            ["zsh", "-f", "-c", code + function, "java-test",
             str(java_bin.parent) if java_bin else ""],
            capture_output=True, universal_newlines=True, timeout=5,
        )
        self.assertEqual(result.returncode, expected_status, result.stderr)
        self.assertEqual(result.stderr, "")
        return result.stdout.strip()

    def test_current_java_version_formats(self):
        for output, status in (
            ('openjdk version "1.8.0_452"\nOpenJDK Runtime Environment', 1),
            ('java version "1.8.0_402"', 1),
            ('openjdk version "11.0.27" 2025-04-15', 0),
            ('openjdk version "17.0.15" 2025-04-15', 0),
            ('openjdk version "21" 2023-09-19', 0),
            ('openjdk version "21.0.7+6-LTS"', 0),
            ('openjdk version "25-ea"', 0),
            ('openjdk version "25-ea+20" 2025-09-16', 0),
            ('openjdk version "24.0.1-ea+5-LTS"', 0),
            ('openjdk version "25+-vendor"', 0),
            ('openjdk version "25-ea-vendor"', 0),
            ('openjdk version "25-.+20"', 1),
            ('openjdk version "25--+20"', 1),
            ('openjdk version "10-ea+21"', 1),
            ('openjdk version "25-ea+"', 1),
            ('openjdk version "25-ea++20"', 1),
            ('openjdk version "25-ea+oops"', 1),
            ('openjdk 25.0.1 2025-10-21', 0),
            ('Picked up JAVA_TOOL_OPTIONS: -Xmx256m\nopenjdk version "25.0.1"', 0),
            ('WARNING: java 21 required\njava version "garbage"', 1),
            ('WARNING: java 8 deprecated\njava version "17.0.15"', 0),
            ('WARNING: blah\nopenjdk version "17 invalid"', 1),
            ('Picked up JAVA_TOOL_OPTIONS: -Xmx256m\njava version "21"bogus', 1),
            ('WARNING: package invalid\njava 21 required\njava version "garbage"', 1),
            ('java version "21', 1),
            ('java 21.0.7 2025-04-15 LTS', 0),
            ('java version "garbage" 2025-04-15', 1),
            ('java version "8.0.1"\nother component 99.0', 1),
        ):
            with self.subTest(output=output):
                binary = self.java(self.root / "active", output)
                self.run_function("_check_java_version", status, binary)

    def test_failed_java_command_is_not_accepted(self):
        binary = self.java(self.root / "active", 'openjdk version "21.0.7"', exit_code=1)
        self.run_function("_check_java_version", 1, binary)

    def test_distribution_layouts_keep_original_alias_paths(self):
        layouts = (
            ("Fedora", "java-17-openjdk", "java-21-openjdk", "jre-openjdk", "jre-openjdk"),
            ("Rocky", "java-1.8.0-openjdk", "java-17-openjdk", "jre-17-openjdk", "jre-17-openjdk"),
            ("Ubuntu", "java-11-openjdk-amd64", "java-21-openjdk-amd64", "default-java", "java-21-openjdk-amd64"),
        )
        for distro, older, newer, alias, expected in layouts:
            with self.subTest(distribution=distro):
                jvm = self.jvm / distro
                self.source = FUNCTIONS.read_text(encoding="utf-8").replace(
                    "/usr/lib/jvm", shlex.quote(str(jvm))
                )
                self.java(jvm / older, 'openjdk version "1.8.0_452"')
                self.java(jvm / newer, 'openjdk version "21.0.7"')
                (jvm / alias).symlink_to(jvm / newer, target_is_directory=True)
                self.assertEqual(self.run_function("_find_latest_jdk"), str(jvm / expected))

    def test_discovery_compares_versions_instead_of_release_dates(self):
        self.java(self.jvm / "java-11", 'openjdk version "11.0.27" 2026-01-01')
        self.java(self.jvm / "java-21", 'openjdk version "21.0.7" 2025-01-01')
        self.assertEqual(self.run_function("_find_latest_jdk"), str(self.jvm / "java-21"))

    def test_latest_real_directory_keeps_priority(self):
        latest = self.jvm / "java-latest"
        latest.mkdir(parents=True)
        self.java(self.jvm / "java-21", 'openjdk version "21.0.7"')
        self.assertEqual(self.run_function("_find_latest_jdk"), str(latest))

    def test_latest_directory_keeps_embedded_newline(self):
        latest = self.jvm / "java-latest\nedition"
        latest.mkdir(parents=True)
        self.assertEqual(self.run_function("_find_latest_jdk"), str(latest))

    def test_latest_directory_lookup_needs_no_external_commands(self):
        latest = self.jvm / ".java-latest"
        latest.mkdir(parents=True)
        self.assertEqual(self.run_function('PATH=""; _find_latest_jdk'), str(latest))

    def test_restore_uses_only_compatible_jdks_even_for_latest(self):
        saved = self.root / "backup/vim/coc-settings.json"
        saved.parent.mkdir(parents=True)
        saved.write_text('{"inlayHint.enable": true, "other": 1}\n')
        old = self.java(self.jvm / "java-latest", 'openjdk version "1.8.0_452"')
        code = 'HOME=' + shlex.quote(str(self.root)) + '; restore_linux_config "$HOME/backup"'
        self.run_function(code, java_bin=old)
        restored = self.root / ".vim/coc-settings.json"
        self.assertEqual(json.loads(restored.read_text()), json.loads(saved.read_text()))
        modern = self.jvm / "java-21"
        self.java(modern, 'openjdk version "21"')
        self.run_function(code, java_bin=old)
        self.assertEqual(json.loads(restored.read_text())["xml.java.home"], str(modern))
        self.run_function(code, java_bin=modern / "bin/java")
        self.assertEqual(json.loads(restored.read_text()), json.loads(saved.read_text()))

    def test_restore_probes_active_java_once_per_call_across_symlinks(self):
        saved = self.root / "backup/vim/coc-settings.json"
        saved.parent.mkdir(parents=True)
        saved.write_text("{}")
        old = self.jvm / "java-latest"
        binary = self.java(old, 'openjdk version "1.8.0_452"')
        (self.jvm / "default-java").symlink_to(old, target_is_directory=True)
        active = self.root / "bin/java"
        active.parent.mkdir()
        active.symlink_to(binary)
        modern = self.jvm / "java-17"
        self.java(modern, 'openjdk version "17"')
        (old / "lib").mkdir()
        (modern / "link").symlink_to(old / "lib", target_is_directory=True)
        for entry in (str(active.parent), "bin", str(modern / "link/../bin")):
            with self.subTest(path_entry=entry):
                code = 'HOME=' + shlex.quote(str(self.root)) + '''
                    cd "$HOME" || exit 1
                    PATH="$1:$HOME/jvm/java-17/bin:$PATH"
                    repeat 2 { restore_linux_config "$HOME/backup" || exit 1; }
                '''
                self.run_function(code, java_bin=Path(entry) / "java")
                restored = json.loads((self.root / ".vim/coc-settings.json").read_text())
                self.assertEqual(restored, {"xml.java.home": str(modern)})
                for home in (old, modern):
                    calls = home / "invocations"
                    self.assertEqual(calls.read_text().splitlines(), ["called", "called"])
                    calls.unlink()

    def test_restore_does_not_confuse_a_java_function_with_the_path_binary(self):
        saved = self.root / "backup/vim/coc-settings.json"
        saved.parent.mkdir(parents=True)
        saved.write_text("{}")
        modern = self.jvm / "java-17"
        binary = self.java(modern, 'openjdk version "17"')
        code = 'HOME=' + shlex.quote(str(self.root)) + '''
            java() { print -r -- 'openjdk version "1.8.0_452"'; }
            restore_linux_config "$HOME/backup"
        '''
        self.run_function(code, java_bin=binary)
        restored = json.loads((self.root / ".vim/coc-settings.json").read_text())
        self.assertEqual(restored["xml.java.home"], str(modern))

    def test_latest_symlink_keeps_original_fallback_behavior(self):
        older = self.jvm / "java-17"
        self.java(older, 'openjdk version "17.0.15"')
        self.java(self.jvm / "java-21", 'openjdk version "21.0.7"')
        (self.jvm / "java-latest").symlink_to(older, target_is_directory=True)
        self.assertEqual(self.run_function("_find_latest_jdk"), str(self.jvm / "java-21"))

    def test_compatible_lookup_keeps_priority_after_an_outdated_latest(self):
        self.java(self.jvm / "a-latest", 'openjdk version "1.8.0_452"')
        self.java(self.jvm / "b-latest", 'openjdk version "11"')
        self.java(self.jvm / "java-21", 'openjdk version "21"')
        self.assertEqual(self.run_function("_find_latest_jdk --compatible"), str(self.jvm / "b-latest"))
        self.assertFalse((self.jvm / "java-21/invocations").exists())

    def test_compatible_latest_avoids_ordinary_jvm_launches(self):
        ordinary = self.jvm / "java-21"
        latest = self.jvm / "java-latest"
        self.java(ordinary, 'openjdk version "21"')
        self.java(latest, 'openjdk version "17"')
        self.assertEqual(self.run_function("_find_latest_jdk --compatible"), str(latest))
        self.assertFalse((ordinary / "invocations").exists())

    def test_single_version_keeps_last_alias_without_sorting(self):
        jdk = self.jvm / "java-21"
        self.java(jdk, 'openjdk version "21"')
        alias = self.jvm / "jre"
        alias.symlink_to(jdk, target_is_directory=True)
        for option in ("", " --compatible"):
            with self.subTest(option=option):
                code = "sort() { return 2; }; tail() { return 2; }; _find_latest_jdk" + option
                self.assertEqual(self.run_function(code), str(alias))

    def test_version_selection_reports_failed_or_invalid_sort_results(self):
        self.java(self.jvm / "java-11", 'openjdk version "11"')
        self.java(self.jvm / "java-21", 'openjdk version "21"')
        for stub in ("sort() { print 11; return 2; }", "tail() { return 1; }",
                     "sort() { return 0; }", "tail() { print 99; }"):
            with self.subTest(stub=stub):
                self.assertEqual(self.run_function(stub + "; _find_latest_jdk --compatible", 2), "")

    def test_restore_preserves_existing_settings_when_java_sort_fails(self):
        self.java(self.jvm / "java-11", 'openjdk version "11"')
        self.java(self.jvm / "java-21", 'openjdk version "21"')
        saved = self.root / "backup/vim/coc-settings.json"
        saved.parent.mkdir(parents=True)
        saved.write_text('{"new":true}')
        live = self.root / ".vim/coc-settings.json"
        live.parent.mkdir()
        live.write_text('{"old":true}')
        code = 'HOME=' + shlex.quote(str(self.root)) + '''
            _check_java_version() { return 1; }
            sort() { return 2; }
            restore_linux_config "$HOME/backup"
        '''
        self.run_function(code, 1)
        self.assertEqual(live.read_text(), '{"old":true}')

    def test_aliases_launch_once_and_keep_last_matching_path(self):
        home = self.jvm / "java-17"
        self.java(home, 'openjdk version "17.0.15"', nested=True)
        for name in ("jre", "jre-17", "jre-openjdk"):
            (self.jvm / name).symlink_to(home, target_is_directory=True)
        self.assertEqual(self.run_function("_find_latest_jdk"), str(self.jvm / "jre-openjdk"))
        self.assertEqual((home / "invocations").read_text().splitlines(), ["called"])

    def test_early_access_build_numbers_survive_discovery(self):
        self.java(self.jvm / "java-21", 'openjdk version "21"')
        self.java(self.jvm / "first", 'openjdk version "25-ea+12"')
        self.java(self.jvm / "second", 'openjdk version "25-ea+9"')
        self.assertEqual(self.run_function("_find_latest_jdk"), str(self.jvm / "first"))

    def test_version_order_retains_update_and_build_suffixes(self):
        for name, version in (
            ("java-8a", "1.8.0_402"), ("java-8b", "1.8.0_452"),
            ("java-21a", "21.0.9+9"), ("java-21b", "21.0.10+6-LTS"),
        ):
            self.java(self.jvm / name, 'openjdk version "' + version + '"')
        self.assertEqual(self.run_function("_find_latest_jdk"), str(self.jvm / "java-21b"))

    def test_release_metadata_does_not_override_java_output(self):
        home = self.jvm / "java-17"
        self.java(home, 'openjdk version "17.0.15"')
        (home / "release").write_text('JAVA_VERSION="99.0.0"\n')
        self.java(self.jvm / "java-21", 'openjdk version "21.0.7"')
        self.assertEqual(self.run_function("_find_latest_jdk"), str(self.jvm / "java-21"))

    def test_missing_or_empty_jvm_directory_returns_failure_without_output(self):
        self.assertEqual(self.run_function("_find_latest_jdk", 1), "")
        self.jvm.mkdir()
        self.assertEqual(self.run_function("_find_latest_jdk", 1), "")

    def test_caller_shell_options_are_preserved(self):
        binary = self.java(self.root / "active", 'openjdk version "21.0.7"')
        self.run_function(
            'setopt bash_rematch shwordsplit; _check_java_version || exit; '
            '[[ -o bash_rematch && -o shwordsplit ]]', java_bin=binary,
        )


if __name__ == "__main__":
    unittest.main()
