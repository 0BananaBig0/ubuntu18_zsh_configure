"""Run with python3 tests/test_plugin.py; requires Zsh, no Python packages."""

from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
FUNCTIONS = REPO / "function/function.zsh"
PLUGIN = REPO / "ubuntu18_zsh_configure.plugin.zsh"


class PluginTests(unittest.TestCase):
    def run_zsh(self, code, *args, cwd=None):
        result = subprocess.run(
            ["zsh", "-f", "-c", 'source "$1"; shift; ' + code,
             "plugin-test", str(FUNCTIONS), *map(str, args)],
            cwd=cwd, capture_output=True, text=True, timeout=5,
        )
        self.assertEqual(result.returncode, 0, result.stderr or result.stdout)
        self.assertEqual(result.stderr, "")
        return result.stdout.strip()

    def startup_sections(self, only=None):
        # Execute actual optional-installation blocks, redirecting their paths
        # into a temporary layout rather than sourcing personal startup files.
        text = PLUGIN.read_text()
        sections = []
        for start, end in (
            ("# Set ROS melodic\n", "# Set MATLAB\n"),
            ("# Set MATLAB\n", "# Set CUDA\n"),
            ("# Support wsl2 gui applications\n", "# Perl settings\n"),
            ("# Qt6 settings\n", "# Mentor  settings\n"),
            ("# Mentor  settings\n", "# Synopsys settings\n"),
            ("# Synopsys settings\n", "# Alias pip3\n"),
            ("# Alias pip3\n", "# Ruby and rbenv configuration\n"),
            ("# Set env for eda-rocky8\n", "# Clean Vim undo files"),
        ):
            if only and start != only:
                continue
            section = text.split(start, 1)[1]
            sections.append(section.split(end, 1)[0])
        return "\n".join(sections).replace(
            "${HOME}", "${TEST_PREFIX}/home"
        ).replace("/opt/ros/", "${TEST_PREFIX}/opt/ros/").replace("/EDA/", "${TEST_PREFIX}/EDA/").replace(
            "/data/", "${TEST_PREFIX}/data/"
        )

    def test_zinit_can_compile_plugin_and_helpers(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "function").mkdir()
            for source in [PLUGIN, *REPO.glob("function/*.zsh")]:
                shutil.copyfile(source, root / source.relative_to(REPO))
            result = subprocess.run(["zsh", "-fc", '''
                setopt extendedglob warncreateglobal typesetsilent noshortloops rcquotes
                for file in *.plugin.zsh function/*.zsh; do
                    zcompile -Uz -- "$file" && zcompile -t "$file.zwc" || exit 1
                done
            '''], cwd=root, capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)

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

    def test_startup_keeps_spaced_home_with_word_splitting(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            home = root / "My Home"
            (home / ".Qt6").mkdir(parents=True)
            result = subprocess.run(["zsh", "-fc", '''
                go() { :; }
                perl() { :; }
                rbenv() { :; }
                setopt shwordsplit
                source "$1" || exit 1
                [[ -o shwordsplit && $Qt6_DIR == "$HOME/.Qt6" ]] || exit 2
            ''', "plugin-test", str(PLUGIN)], cwd=root, capture_output=True, text=True, timeout=5,
                env={"HOME": str(home), "PATH": "/usr/bin:/bin", "XDG_CURRENT_DESKTOP": "XFCE"})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            for name in (".local/.go", ".local/perl5", ".rbenv/bin"):
                self.assertTrue((home / name).is_dir())
            self.assertEqual(list(root.iterdir()), [home])

    def test_strict_startup_preserves_options_and_loop_variables(self):
        with tempfile.TemporaryDirectory() as scratch:
            setup = Path(scratch) / "catkin_ws/devel/setup.zsh"
            setup.parent.mkdir(parents=True)
            setup.write_text("export CATKIN_SETUP_LOADED=yes\n")
            for options in ("nounset", "errexit", "nounset errexit", "nounset errexit errreturn pipefail",
                            "nobareglobqual", "nobareglobqual ksharrays", "ignorebraces", "noglob"):
                with self.subTest(options=options):
                    result = subprocess.run(
                        ["zsh", "-fc", '''
                            script=original dir=original
                            unsetopt extended_glob
                            setopt ${=2}
                            source "$1"
                            whence -w configure is_remote_ssh >/dev/null || exit 4
                            [[ ${CATKIN_SETUP_LOADED-} == yes ]] || exit 5
                            [[ ! -o extended_glob && "$script" == original && "$dir" == original ]] || exit 2
                            for option in ${=2}; do [[ -o $option ]] || exit 3; done
                            print -rl -- "$PI_HOME" "$CARGO_HOME" "$XDG_CURRENT_DESKTOP"
                        ''', "strict", str(PLUGIN), options],
                        env={"HOME": scratch, "PATH": "/usr/bin:/bin", "XDG_CURRENT_DESKTOP": "KDE"}, cwd=scratch,
                        capture_output=True, text=True, timeout=5,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stderr, "")
                    self.assertEqual(result.stdout.splitlines(), [scratch + "/.local/.codex_home/pi", scratch + "/.cargo", "KDE"])

    def test_markdirs_does_not_duplicate_package_paths(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            modules = root / "data/bosios/node_modules"
            (modules / "pkg/bin").mkdir(parents=True)
            (modules / "@scope/pkg/include").mkdir(parents=True)
            script = root / PLUGIN.name
            (root / "function").symlink_to(FUNCTIONS.parent)
            script.write_text(PLUGIN.read_text().replace("/data/bosios", str(root / "data/bosios")))
            result = subprocess.run(["zsh", "-fc", '''
                setopt markdirs
                source "$1" || exit 1
                [[ -o markdirs ]] || exit 2
                print -rl -- "$PATH" "$C_INCLUDE_PATH"
            ''', "plugin-test", str(script)], cwd=root, capture_output=True, text=True, timeout=5,
                env={"HOME": scratch, "PATH": f"{modules}/pkg/bin:/usr/bin:/bin", "XDG_CURRENT_DESKTOP": "XFCE"})
            self.assertEqual(result.returncode, 0, result.stderr)
            path, includes = result.stdout.splitlines()
            self.assertNotIn("//bin", path)
            self.assertEqual(path.split(":").count(str(modules / "pkg/bin")), 1)
            self.assertIn(str(modules / "@scope/pkg/include"), includes.split(":"))

    def test_readable_ros_setups_do_not_need_execute_permission(self):
        with tempfile.TemporaryDirectory(prefix="ros paths ") as scratch:
            root = Path(scratch)
            for name in ("opt/ros/melodic", "home/catkin_ws/devel", "home/study_ws/devel"):
                script = root / name / "setup.zsh"
                script.parent.mkdir(parents=True)
                script.write_text(f'print -r -- "{name}"\n')
                script.chmod(0o644)
            result = self.run_zsh('TEST_PREFIX="$1"; hostname() { print 127.0.0.1; }\n' +
                                  self.startup_sections(only="# Set ROS melodic\n"), root)
            self.assertEqual(result.splitlines(), ["opt/ros/melodic", "home/catkin_ws/devel", "home/study_ws/devel"])

    def test_ros_updates_both_variables_only_on_success(self):
        section = self.startup_sections(only="# Set ROS melodic\n")
        with tempfile.TemporaryDirectory() as scratch:
            setup = Path(scratch) / "opt/ros/melodic/setup.zsh"
            setup.parent.mkdir(parents=True)
            for setup_status, address, status, expected in (
                (1, "192.0.2.1", 0, None),
                (0, "192.0.2.1", 1, None),
                (0, "  ", 0, None),
                (0, "bad-address", 0, None),
                (0, "  192.0.2.1 192.0.2.2 ", 0, ("192.0.2.1", "http://192.0.2.1:11311")),
                (0, "2001:db8::1", 0, ("2001:db8::1", "http://[2001:db8::1]:11311")),
            ):
                with self.subTest(setup=setup_status, address=address, status=status):
                    setup.write_text("export ROS_MASTER_URI=temporary ROS_HOSTNAME=temporary\n"
                                     f"return {setup_status}\n")
                    result = self.run_zsh('''
                        TEST_PREFIX="$1" input="$2" rc="$3"
                        export ROS_HOSTNAME=robot ROS_MASTER_URI=http://robot:11311
                        hostname() { print -r -- "$input"; return "$rc"; }
                    ''' + section + '''
                        command zsh -fc 'print -rl -- "$ROS_HOSTNAME" "$ROS_MASTER_URI"'
                    ''', scratch, address, status)
                    self.assertEqual(tuple(result.splitlines()), expected or ("robot", "http://robot:11311"))

    def test_background_launchers_keep_argument_boundaries(self):
        with tempfile.TemporaryDirectory(prefix="tool paths ") as scratch:
            root = Path(scratch)
            (root / "EDA/Synopsys/verdi/verdi").mkdir(parents=True)
            for name in ("home/Polyspace/R2021a/bin/matlab", "bin/verdi"):
                executable = root / name
                executable.parent.mkdir(parents=True)
                executable.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$OUT/${0##*/}.args"\n')
                executable.chmod(0o755)
            self.run_zsh('''TEST_PREFIX="$1"; export OUT="$1" PATH="$1/bin:$PATH"; setopt extended_glob
                         alias matlab='${TEST_PREFIX}/home/Polyspace/R2021a/bin/matlab >/dev/null 2>&1 &'
                         alias verdi="verdi -full64 &"
                         '''
                         + self.startup_sections(only="# Set MATLAB\n")
                         + self.startup_sections(only="# Synopsys settings\n") + '''
                eval 'matlab -batch "disp(1 + 2)"'
                eval 'verdi -ssf "my trace.fsdb"'
                wait
            ''', root)
            self.assertEqual((root / "matlab.args").read_text().splitlines(), ["-batch", "disp(1 + 2)"])
            self.assertEqual((root / "verdi.args").read_text().splitlines(), ["-full64", "-ssf", "my trace.fsdb"])

    def test_desktop_selection_preserves_preset_and_recognizes_sessions(self):
        with tempfile.TemporaryDirectory() as scratch:
            for preset, process, expected in (
                ("KDE", "gnome-shell", "KDE"),
                ("", "gnome-shell", "GNOME"),
                ("", "gnome-session-b", "GNOME"),
                ("", "xfce4-session", "XFCE"),
            ):
                with self.subTest(preset=preset, process=process):
                    output = self.run_zsh('''
                        HOME="$1" XDG_CURRENT_DESKTOP="$2" session="$3"
                        ps() {
                            print -r -- scanned > "$HOME/scanned"
                            print -r -- "$session"
                        }
                        source "$4"
                        print -r -- "$XDG_CURRENT_DESKTOP"
                    ''', scratch, preset, process, PLUGIN)
                    self.assertEqual(output, expected)
                    if preset:
                        self.assertFalse((Path(scratch) / "scanned").exists())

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

    def test_wsl_preserves_display_and_fills_missing_defaults(self):
        section = self.startup_sections(only="# Support wsl2 gui applications\n")
        remote = "192.0.2.1 1234 192.0.2.2 22"
        section = section.replace("/proc/version", "$3/version")
        for kernel, ssh, display, expected in (
            ("WSL2", remote, "localhost:11.0", "localhost:11.0"),
            ("WSL2", "", ":1", ":1"),
            ("WSL2", remote, "", "localhost:10.0"),
            ("WSL2", "", "", ":0"),
            ("Linux", "", "", ""),
            (None, "", "", ""),
        ):
            with self.subTest(kernel=kernel, ssh=ssh, display=display), tempfile.TemporaryDirectory() as tmp:
                if kernel:
                    (Path(tmp) / "version").write_text(f"Linux version 6.1-{kernel} build\n")
                result = self.run_zsh(
                    'grep() { exit 99; }\nSSH_CONNECTION="$1" DISPLAY="$2"\n'
                    + section + '\nprint -r -- "$DISPLAY"', ssh, display, tmp,
                )
                self.assertEqual(result, expected)

    def test_optional_installations_can_have_no_matching_directories(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            for name in ("home/.Qt6", "EDA/Mentor", "EDA/Synopsys", "data/bosios/nvm", "data/bosios/node_modules"):
                (root / name).mkdir(parents=True)
            for heading in ("# Qt6 settings\n", "# Mentor  settings\n", "# Synopsys settings\n", "# Alias pip3\n", "# Set env for eda-rocky8\n"):
                with self.subTest(section=heading.strip()):
                    output = self.run_zsh('TEST_PREFIX="$1"; setopt extended_glob\n' + self.startup_sections(only=heading) + '\nprint -r -- loaded', root)
                    self.assertEqual(output, "loaded")

    def test_vendor_licenses_use_separate_settings(self):
        with tempfile.TemporaryDirectory(prefix="zinit license ") as scratch:
            root = Path(scratch)
            for vendor in ("Mentor", "Synopsys"):
                (root / "EDA" / vendor).mkdir(parents=True)
            mentor = str(root / "EDA/Mentor/license/license.dat")
            synopsys = str(root / "EDA/Synopsys/license/Synopsys.dat")
            blocks = self.startup_sections(only="# Mentor  settings\n") + "\n" + self.startup_sections(
                only="# Synopsys settings\n"
            )
            code = r"""
                TEST_PREFIX="$1"
                setopt extended_glob
                unset LM_LICENSE_FILE SALT_LICENSE_SERVER
                [[ -z "$2" ]] || export LM_LICENSE_FILE="$2"
                [[ -z "$3" ]] || export SALT_LICENSE_SERVER="$3"
            """ + blocks + r"""
                command zsh -f -c 'print -rl -- "${LM_LICENSE_FILE-unset}" "$SALT_LICENSE_SERVER" \
                    "$MGLS_LICENSE_FILE" "$MGC_LICENSE_FILE" "$SNPSLMD_LICENSE_FILE"'
            """
            for shared, salt in (("", ""), ("1234@shared.example", "29000@siemens.example")):
                with self.subTest(shared_license=shared, salt_server=salt):
                    output = self.run_zsh(code, root, shared, salt).splitlines()
                    self.assertEqual(output, [shared or "unset", salt or mentor, mentor, mentor, synopsys])

    def test_verdi_library_path_is_optional_and_added_once(self):
        section = self.startup_sections(only="# Synopsys settings\n")
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            verdi = root / "EDA/Synopsys/verdi/verdi"
            verdi.mkdir(parents=True)
            code = 'TEST_PREFIX="$1"; setopt extended_glob; unset LD_LIBRARY_PATH\n'
            code += section + section + '\nprint -r -- "${LD_LIBRARY_PATH-}"'
            self.assertEqual(self.run_zsh(code, root), "")
            lib = verdi / "share/PLI/lib/LINUX64"
            lib.mkdir(parents=True)
            self.assertEqual(self.run_zsh(code, root), str(lib))

    def test_bosios_python_overrides_require_python312(self):
        section = self.startup_sections(only="# Set env for eda-rocky8\n")
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            packages = root / "data/bosios/python/lib/python3.12/site-packages"
            packages.mkdir(parents=True)
            code = ('TEST_PREFIX="$1"; PATH="$1"; PYTHONPATH=previous; setopt extended_glob\n'
                    'alias python3=previous pip=previous pip3=previous\n' + section +
                    '\nprint -rl -- "$aliases[python3]" "$aliases[pip]" "$aliases[pip3]" "$PYTHONPATH"')
            self.assertEqual(self.run_zsh(code, root).splitlines(), ["previous"] * 4)
            (root / "python3.12").touch(mode=0o755)
            self.assertEqual(self.run_zsh(code, root).splitlines(), [
                "python3.12", "python3.12 -m pip", "python3.12 -m pip", f"{packages}:previous"])

    def test_node_selection_uses_numeric_order_and_real_installation_path(self):
        with tempfile.TemporaryDirectory(prefix="zinit node ") as scratch:
            root = Path(scratch)
            versions = root / "data/bosios/nvm/versions/node"
            for version in ("v9.0.0", "v22.2.0", "v22.12.0"):
                (versions / version / "bin").mkdir(parents=True)
                (versions / version / "bin/node").touch(mode=0o755)
            (versions / "v23/bin").mkdir(parents=True)
            (versions / "v23/bin/node").touch(mode=0o644)
            (versions / "v24").mkdir()
            output = self.run_zsh(
                'TEST_PREFIX="$1"; setopt extended_glob\n' + self.startup_sections(only="# Set env for eda-rocky8\n")
                + '\n[[ ":$PATH:" == *":$NODE_PATH/bin:"* ]] || exit 1\nprint -r -- "$NODE_PATH"',
                root,
            )
            self.assertEqual(output, str(versions / "v22.12.0"))

    def test_package_paths_are_batched_with_existing_precedence(self):
        section = self.startup_sections(only="# Set env for eda-rocky8\n")
        with tempfile.TemporaryDirectory(prefix="node paths ") as scratch:
            root = Path(scratch)
            modules = root / "data/bosios/node_modules"
            for name in ("a", "b", "c", "d", "e", "x:y", "@scope/p", "@scope/q"):
                for subdir in ("bin", "lib", "include", "share"):
                    (modules / name / subdir).mkdir(parents=True)
                (modules / name / "lib/libexample.so").touch()
            (modules / ".bin").mkdir()
            output = self.run_zsh('''
                export LC_ALL=C
                TEST_PREFIX="$1"; setopt extended_glob
                base="$1/data/bosios/node_modules"
                functions[original_add]=$functions[add_to_multiple_env_vars]
                add_to_multiple_env_vars() {
                    [[ $1 != "$base/"* ]] || exit 21
                    original_add "$@"
                }
                PATH="/usr/bin:$base/b/bin:/bin"
                unset LIBRARY_PATH LD_LIBRARY_PATH XDG_DATA_DIRS C_INCLUDE_PATH CPLUS_INCLUDE_PATH
            ''' + section + section + '''
                command zsh -fc 'print -rl -- "$PATH" "$LIBRARY_PATH" "$LD_LIBRARY_PATH" \
                    "$XDG_DATA_DIRS" "$C_INCLUDE_PATH" "$CPLUS_INCLUDE_PATH"'
            ''', root).splitlines()
            added = ["e", "d", "c", "a", "@scope/q", "@scope/p"]
            paths = [str(modules / ".bin"), *(str(modules / n / "bin") for n in added),
                     "/usr/bin", str(modules / "b/bin"), "/bin"]
            expected = [":".join(paths)]
            for subdir in ("lib", "lib", "share", "include", "include"):
                order = ["e", "d", "c", "b", "a", "@scope/q", "@scope/p"]
                expected.append(":".join(str(modules / n / subdir) for n in order))
            self.assertEqual(output, expected)

    def test_scoped_and_regular_packages_keep_numeric_glob_order(self):
        section = self.startup_sections(only="# Set env for eda-rocky8\n")
        with tempfile.TemporaryDirectory() as scratch:
            modules = Path(scratch) / "data/bosios/node_modules"
            for name in ("a10", "a2", "@scope/a10", "@scope/a2"):
                (modules / name / "include").mkdir(parents=True)
            result = self.run_zsh('''
                TEST_PREFIX="$1"
                export LC_ALL=C
                unset C_INCLUDE_PATH
                setopt extended_glob numericglobsort
            ''' + section + '\nprint -r -- "$C_INCLUDE_PATH"', scratch)
            order = ("a10", "a2", "@scope/a10", "@scope/a2")
            self.assertEqual(result.split(":"), [str(modules / n / "include") for n in order])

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

    def test_populated_startup_sections_keep_tools_without_duplicate_paths(self):
        with tempfile.TemporaryDirectory(prefix="zinit tools ") as scratch:
            root = Path(scratch)
            tool_dirs = (
                "home/.Qt6/6.8.3/gcc_64/bin",
                "EDA/Mentor/calibre/bin",
                "EDA/Synopsys/vcs/vcs/bin",
                "data/bosios/tools/bin",
                "data/bosios/node_modules/example/bin",
                "data/bosios/node_modules/.bin",
            )
            for name in (*tool_dirs, "home/.local/lib/python3.12/site-packages/pip"):
                (root / name).mkdir(parents=True)
            code = self.startup_sections()
            output = self.run_zsh(
                'TEST_PREFIX="$1"; setopt extended_glob\n' + code + code
                + '\nprint -r -- "$PATH"', root,
            )
            entries = output.split(":")
            for name in tool_dirs:
                self.assertEqual(entries.count(str(root / name)), 1, name)

    def test_startup_follows_symlinked_installation_directories(self):
        with tempfile.TemporaryDirectory(prefix="zinit symlinks ") as scratch:
            root = Path(scratch)
            links = (
                "home/.Qt6/6.8.3/gcc_64",
                "EDA/Mentor/calibre/bin",
                "EDA/Synopsys/vcs/vcs/bin",
                "home/.local/lib/python3.12/site-packages",
                "data/bosios/tools",
                "data/bosios/node_modules/example",
                "data/bosios/nvm/versions/node/v22.12.0",
            )
            for index, name in enumerate(links):
                target = root / "targets" / str(index)
                (target / "bin").mkdir(parents=True)
                (target / "bin/node").touch(mode=0o755)
                (target / "pip").mkdir()
                link = root / name
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(target, target_is_directory=True)
            output = self.run_zsh(
                'TEST_PREFIX="$1"; setopt extended_glob\n' + self.startup_sections()
                + '\nprint -r -- "$PATH"\nprint -r -- "$NODE_PATH"', root,
            ).splitlines()
            self.assertEqual(len(output), 2, "Node installation was not selected")
            entries = output[0].split(":")
            for name in (links[0] + "/bin", links[1], links[2], links[4] + "/bin", links[5] + "/bin", links[6] + "/bin"):
                with self.subTest(directory=name):
                    self.assertIn(str(root / name), entries)
            self.assertEqual(output[1], str(root / links[6]))
            self.run_zsh(
                'TEST_PREFIX="$1"; ' + self.startup_sections(only="# Alias pip3\n")
                + '\n(( $+aliases[pip] ))', root,
            )


if __name__ == "__main__":
    unittest.main()
