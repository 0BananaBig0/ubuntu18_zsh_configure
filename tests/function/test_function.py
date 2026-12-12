"""Run the shell helper tests with python3 tests/function/test_function.py."""

from pathlib import Path
import subprocess
import tempfile
import unittest


FUNCTIONS = Path(__file__).resolve().parents[2] / "function/function.zsh"


class ZshTestCase(unittest.TestCase):
    def run_zsh(self, code, *args, cwd=None):
        result = subprocess.run(
            ["zsh", "-f", "-c", 'source "$1"; shift; ' + code,
             "function-test", str(FUNCTIONS), *map(str, args)],
            cwd=cwd, capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        self.assertEqual(result.stderr, "")
        return result.stdout.strip()


class FunctionTests(ZshTestCase):
    def test_duplicate_path_is_unchanged_and_exported(self):
        output = self.run_zsh('''
            PLUGIN_TEST_ENV=/usr/bin
            repeat 1000 { add_to_env_var PLUGIN_TEST_ENV /usr/bin || exit; }
            command zsh -f -c 'print -r -- "$PLUGIN_TEST_ENV"'
        ''')
        self.assertEqual(output, "/usr/bin")

    def test_path_order_and_literal_matching(self):
        with tempfile.TemporaryDirectory(prefix="zinit paths ") as scratch:
            root = Path(scratch)
            for name in ("a", "b", "a*", "ab"):
                (root / name).mkdir()
            output = self.run_zsh('''
                PLUGIN_TEST_ENV="$1/a"
                add_to_env_var PLUGIN_TEST_ENV "$1/b" 后 || exit
                add_to_env_var PLUGIN_TEST_ENV "$1/ab" 前 || exit
                add_to_env_var PLUGIN_TEST_ENV "$1/a*" before || exit
                print -r -- "$PLUGIN_TEST_ENV"
            ''', root)
            self.assertEqual(output, ":".join(str(root / n) for n in ("a*", "ab", "a", "b")))

    def test_path_helper_does_not_shadow_target_names(self):
        for name in ("current_value", "position", "new_path", "var_name"):
            with self.subTest(name=name):
                output = self.run_zsh('''
                    typeset "$1=/usr/bin"
                    add_to_env_var "$1" /tmp after || exit 1
                    add_to_env_var "$1" /tmp before || exit 2
                    command zsh -fc 'print -r -- "${(P)1-unset}"' child "$1"
                ''', name)
                self.assertEqual(output, "/usr/bin:/tmp")

    def test_invalid_position_does_not_change_empty_variable(self):
        self.run_zsh('''
            unset PLUGIN_TEST_ENV
            add_to_env_var PLUGIN_TEST_ENV /usr/bin invalid && exit 1
            [[ -z ${PLUGIN_TEST_ENV+x} ]]
        ''')

    def test_missing_directory_does_not_change_variable(self):
        with tempfile.TemporaryDirectory() as scratch:
            self.run_zsh('''
                PLUGIN_TEST_ENV=/usr/bin
                add_to_env_var PLUGIN_TEST_ENV "$1/missing" && exit 1
                [[ $PLUGIN_TEST_ENV == /usr/bin ]]
            ''', scratch)

    def test_colon_in_directory_cannot_split_path_entries(self):
        with tempfile.TemporaryDirectory() as scratch:
            prefix = Path(scratch) / "tool:relative"
            (prefix / "bin").mkdir(parents=True)
            self.run_zsh('''
                original=$PATH
                add_to_env_var PATH "$1" && exit 1
                [[ $PATH == "$original" ]] || exit 2
                add_to_multiple_env_vars "$1" && exit 3
                [[ $PATH == "$original" ]]
            ''', prefix)

    def test_partial_prefix_under_errexit(self):
        for directory in ("bin", "include"):
            with self.subTest(directory=directory), tempfile.TemporaryDirectory() as scratch:
                (Path(scratch) / directory).mkdir()
                self.run_zsh('''
                    setopt errexit nounset
                    unset C_INCLUDE_PATH CPLUS_INCLUDE_PATH
                    original=$PATH
                    add_to_multiple_env_vars "$1" after
                    if [[ -d "$1/bin" ]]; then
                        [[ $PATH == "$original:$1/bin" && -z ${C_INCLUDE_PATH+x} ]]
                    else
                        [[ $PATH == "$original" && $C_INCLUDE_PATH == "$1/include" &&
                           $CPLUS_INCLUDE_PATH == "$1/include" ]]
                    fi
                    add_to_multiple_env_vars "$1" invalid && exit 1
                    exit 0
                ''', scratch)

    def test_empty_prefix_still_rejects_invalid_position(self):
        with tempfile.TemporaryDirectory() as scratch:
            self.run_zsh('! add_to_multiple_env_vars "$1" invalid', scratch)

    def test_root_discovery_needs_no_external_commands(self):
        with tempfile.TemporaryDirectory(prefix="zinit root ") as scratch:
            root = Path(scratch)
            (root / ".root").touch()
            nested = root / "a/b/c"
            nested.mkdir(parents=True)
            output = self.run_zsh('PATH=""; dirname() { print -r -- /; }; find_root_path', cwd=nested)
            self.assertEqual(output, str(root))
            (root / "a/.git").write_text("gitdir: elsewhere\n")
            self.assertEqual(self.run_zsh("find_root_path", cwd=nested), str(root / "a"))

    def test_root_discovery_preserves_pattern(self):
        with tempfile.TemporaryDirectory() as scratch:
            (Path(scratch) / ".root").touch()
            result = self.run_zsh('pattern=original; find_root_path >/dev/null; print -r -- "$pattern"', cwd=scratch)
            self.assertEqual(result, "original")

    def test_helpers_tolerate_unset_variables(self):
        with tempfile.TemporaryDirectory() as scratch:
            (Path(scratch) / ".root").touch()
            result = self.run_zsh('''
                unset SUDO_USER PLUGIN_TEST_ENV
                setopt nounset errexit
                add_to_env_var PLUGIN_TEST_ENV "$PWD"
                find_root_path
                print -r -- "$PLUGIN_TEST_ENV"
            ''', cwd=scratch)
            self.assertEqual(result.splitlines(), [scratch, scratch])

    def test_root_fallback_returns_current_directory_and_failure(self):
        output = self.run_zsh('''
            cd / || exit
            result=$(find_root_path 2>/dev/null)
            [[ $? == 1 && $result == / ]]
            print -r -- "$result"
        ''')
        self.assertEqual(output, "/")

    def test_root_paths_keep_literal_backslashes(self):
        with tempfile.TemporaryDirectory() as scratch:
            project = Path(scratch) / r"project\test"
            project.mkdir()
            with self.subTest(marker=False):
                output = self.run_zsh('HOME=$PWD:h; find_root_path 2>/dev/null; [[ $? == 1 ]]', cwd=project)
                self.assertEqual(output, str(project))
            (project / ".root").touch()
            with self.subTest(marker=True):
                self.assertEqual(self.run_zsh("find_root_path", cwd=project), str(project))

    def test_package_libraries_skip_javascript_only_directories(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            for name, file in (("a", "liba.a"), ("b", "libb.so.1.2"), ("c", "index.js"),
                               ("d", "parser.so.js"), ("e", "parser.so.1.js")):
                (root / name / "lib").mkdir(parents=True)
                (root / name / "lib" / file).touch()
            result = self.run_zsh('''
                unset LIBRARY_PATH LD_LIBRARY_PATH
                _prepend_package_paths "$1"/*(-/NOn)
                print -rl -- "$LIBRARY_PATH" "$LD_LIBRARY_PATH"
            ''', root)
            self.assertEqual(result.splitlines(), [f"{root}/b/lib:{root}/a/lib"] * 2)

    def test_package_batch_preserves_literal_paths_and_one_entry_per_library_directory(self):
        with tempfile.TemporaryDirectory(prefix="node paths ") as scratch:
            root = Path(scratch)
            for name in ("a[1]", "a1", "b*", "bad:path"):
                (root / name / "lib").mkdir(parents=True)
                (root / name / "lib/first.so").touch()
                (root / name / "lib/second.a").touch()
                (root / name / "bin").mkdir()
            (root / "linked").symlink_to(root / "b*", target_is_directory=True)
            output = self.run_zsh('''
                PATH=/usr/bin
                unset LIBRARY_PATH
                _prepend_package_paths "$1/linked" "$1/a[1]" "$1/b*" "$1/bad:path"
                print -rl -- "$PATH" "$LIBRARY_PATH"
            ''', root)
            order = ("linked", "a[1]", "b*")
            self.assertEqual(output.splitlines(), [
                ":".join(str(root / name / "bin") for name in order) + ":/usr/bin",
                ":".join(str(root / name / "lib") for name in order),
            ])

    def test_empty_or_rejected_package_lists_do_not_add_system_directories(self):
        self.run_zsh('''
            PATH=/usr/bin
            unset LIBRARY_PATH XDG_DATA_DIRS C_INCLUDE_PATH
            _prepend_package_paths || exit 1
            _prepend_package_paths "a:b" || exit 2
            [[ $PATH == /usr/bin && -z ${LIBRARY_PATH+x}${XDG_DATA_DIRS+x}${C_INCLUDE_PATH+x} ]]
        ''')

    def test_oversized_package_export_keeps_external_commands_working(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            for index in range(600):
                (root / ("p" * 200 + str(index)) / "lib").mkdir(parents=True)
                (root / ("p" * 200 + str(index)) / "lib/libexample.so").touch()
            result = self.run_zsh('''
                export LIBRARY_PATH=initial LD_LIBRARY_PATH=initial
                _prepend_package_paths "$1"/*(-/NOn) 2>"$1/warnings"
                /usr/bin/true || exit 1
                print -rl -- "$LIBRARY_PATH" "$LD_LIBRARY_PATH"
            ''', root)
            self.assertEqual(result.splitlines(), ["initial", "initial"])
            self.assertIn("LIBRARY_PATH", (root / "warnings").read_text())


if __name__ == "__main__":
    unittest.main()
