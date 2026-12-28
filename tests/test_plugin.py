"""Run with python3 tests/test_plugin.py; requires Zsh, no Python packages."""

from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile
import unittest


if __package__:
    from .function.test_function import FUNCTIONS, ZshTestCase
else:
    from function.test_function import FUNCTIONS, ZshTestCase


REPO = Path(__file__).resolve().parents[1]
PLUGIN = REPO / "ubuntu18_zsh_configure.plugin.zsh"


class PluginTests(ZshTestCase):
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

    def test_update_agent_tool_replaces_stale_definitions_on_reload(self):
        with tempfile.TemporaryDirectory(prefix="agent reload ") as home:
            result = subprocess.run(["zsh", "-fc", """
                function update_agent_tool() { return 42; }
                alias update_agent_tool='false'
                source "$1" || exit 1
                (( ! $+aliases[update_agent_tool] )) || exit 2
                python3() { print -rl -- "$@"; return 17; }
                update_agent_tool "pi-reviewer"
            """, "plugin-test", str(PLUGIN)], cwd=home, capture_output=True, text=True, timeout=5,
                env={"HOME": home, "PATH": "/usr/bin:/bin", "XDG_CURRENT_DESKTOP": "XFCE"})
            self.assertEqual(result.returncode, 17, result.stderr)
            self.assertEqual(result.stdout.splitlines(), [
                "-B", f"{home}/.local/.codex_home/codex/skills/manage-codex-workflows/scripts/update.py",
                "pi-reviewer",
            ])

    def test_update_agent_tool_forwards_components_and_exit_status(self):
        with tempfile.TemporaryDirectory(prefix="agent tools ") as home:
            result = subprocess.run(["zsh", "-fs", "--", str(PLUGIN)], input="""
                source "$1" || exit 1
                python3() { print -rl -- "$@"; return 17; }
                update_agent_tool extensions workflows --agent-dir "custom agent"
            """, cwd=home, capture_output=True, text=True, timeout=5,
                env={"HOME": home, "PATH": "/usr/bin:/bin", "XDG_CURRENT_DESKTOP": "XFCE"})
            self.assertEqual(result.returncode, 17, result.stderr)
            self.assertEqual(result.stdout.splitlines(), [
                "-B", f"{home}/.local/.codex_home/codex/skills/manage-codex-workflows/scripts/update.py",
                "extensions", "workflows", "--agent-dir", "custom agent",
            ])

    def test_codebuddy_config_dir_defaults_and_respects_override(self):
        with tempfile.TemporaryDirectory(prefix="codebuddy home ") as home:
            for preset, expected in (
                (None, f"{home}/.local/.codex_home/codebuddy"),
                (f"{home}/custom-codebuddy", f"{home}/custom-codebuddy"),
            ):
                with self.subTest(preset=preset):
                    env = {"HOME": home, "PATH": "/usr/bin:/bin", "XDG_CURRENT_DESKTOP": "XFCE"}
                    if preset:
                        env["CODEBUDDY_CONFIG_DIR"] = preset
                    result = subprocess.run(
                        ["zsh", "-fs", "--", str(PLUGIN)],
                        input='source "$1" || exit 1\nprint -r -- "$CODEBUDDY_CONFIG_DIR"\n',
                        cwd=home, capture_output=True, text=True, timeout=5, env=env,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout.strip(), expected)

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

    def test_startup_loads_linked_helpers_and_propagates_source_errors(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            helpers = root / "function"
            helpers.mkdir()
            for script in FUNCTIONS.parent.glob("*.zsh"):
                (helpers / script.name).symlink_to(script)
            shutil.copyfile(PLUGIN, root / PLUGIN.name)
            for failure in (False, True):
                with self.subTest(failure=failure):
                    if failure:
                        (helpers / "failed.zsh").write_text("return 1\n")
                    result = subprocess.run(
                        ["zsh", "-fc", 'source "$1" || exit 1; whence -w configure update_codex_skills eda-on eda-off eda-status eda-enable eda-disable sshfs-create',
                         "plugin-test", str(root / PLUGIN.name)], cwd=root, capture_output=True,
                        env={"HOME": scratch, "PATH": "/usr/bin:/bin", "XDG_CURRENT_DESKTOP": "XFCE"},
                        text=True, timeout=5)
                    self.assertEqual(result.returncode, int(failure), result.stderr)
                    self.assertEqual(result.stderr, "")
                    if not failure:
                        self.assertIn("configure: function", result.stdout)

    def test_startup_rejects_missing_helper_before_environment_setup(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "function").mkdir()
            for script in FUNCTIONS.parent.glob("*.zsh"):
                if script.name != "clean_vim_undo.zsh":
                    (root / "function" / script.name).symlink_to(script)
            shutil.copyfile(PLUGIN, root / PLUGIN.name)
            result = subprocess.run(["zsh", "-fc", '''
                source "$1"
                print -r -- "$?" "$EDITOR"
            ''', "plugin-test", str(root / PLUGIN.name)], cwd=root, capture_output=True,
                env={"HOME": scratch, "PATH": "/usr/bin:/bin", "EDITOR": "original"},
                text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), "1 original")
            self.assertIn("_clean_vim_undo_weekly", result.stderr)

    def test_startup_keeps_spaced_home_with_word_splitting(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            home = root / r'''用户's "home"\tools'''
            (home / ".Qt6").mkdir(parents=True)
            result = subprocess.run(["zsh", "-fc", '''
                go() { :; }
                perl() { :; }
                rbenv() { :; }
                setopt shwordsplit
                source "$1" || exit 1
                [[ -o shwordsplit && $Qt6_DIR == "$HOME/.Qt6" ]] || exit 2
                print -r -- "$PERL_MM_OPT"
                print -r -- "$PERL_MB_OPT"
            ''', "plugin-test", str(PLUGIN)], cwd=root, capture_output=True, text=True, timeout=5,
                env={"HOME": str(home), "PATH": "/usr/bin:/bin", "XDG_CURRENT_DESKTOP": "XFCE", "LC_ALL": "C"})
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            mm, mb = result.stdout.splitlines()
            self.assertEqual(shlex.split(mm), [f"INSTALL_BASE={home}/.local/perl5"])
            self.assertEqual(shlex.split(mb), ["--install_base", f"{home}/.local/perl5"])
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
            for preset, hint, process, expected, scan in (
                ("KDE", "gnome", "gnome-shell", "KDE", False),
                ("", "gnome", "xfce4-session", "GNOME", False),
                ("", "XFCE", "gnome-shell", "XFCE", False),
                ("", "unknown", "gnome-shell", "GNOME", True),
                ("", "", "gnome-session-b", "GNOME", True),
                ("", "", "xfce4-session", "XFCE", True),
            ):
                with self.subTest(preset=preset, hint=hint, process=process):
                    marker = Path(scratch) / "scanned"
                    if marker.exists():
                        marker.unlink()
                    output = self.run_zsh('''
                        HOME="$1" XDG_CURRENT_DESKTOP="$2" session="$3"
                        XDG_SESSION_DESKTOP="$5"
                        ps() {
                            print -r -- scanned > "$HOME/scanned"
                            print -r -- "$session"
                        }
                        source "$4"
                        print -r -- "$XDG_CURRENT_DESKTOP"
                    ''', scratch, preset, process, PLUGIN, hint)
                    self.assertEqual(output, expected)
                    self.assertEqual(marker.exists(), scan)

    def test_qt_detects_opensuse_without_grep(self):
        section = self.startup_sections(only="# Qt6 settings\n").replace("/etc/os-release", "$TEST_PREFIX/os-release")
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "home/.Qt6").mkdir(parents=True)
            for distro, expected in (("openSUSE Tumbleweed", "none"), ("Fedora", "original")):
                with self.subTest(distro=distro):
                    (root / "os-release").write_text(f'NAME="{distro}"\n')
                    output = self.run_zsh('''
                        TEST_PREFIX="$1"
                        QT_XCB_GL_INTEGRATION=original
                        grep() { print -u2 "unexpected grep"; return 1; }
                    ''' + section + '\nprint -r -- "$QT_XCB_GL_INTEGRATION"', root)
                    self.assertEqual(output, expected)

    def test_qt_uses_numeric_version_order_independent_of_shell_options(self):
        with tempfile.TemporaryDirectory() as scratch:
            qt = Path(scratch) / "home/.Qt6"
            for version in ("6.9.3", "6.10.1"):
                prefix = qt / version / "gcc_64"
                (prefix / "bin").mkdir(parents=True)
                (prefix / "bin/qmake").touch(mode=0o755)
                (prefix / "lib/cmake").mkdir(parents=True)
            for option in ("numericglobsort", "nonumericglobsort"):
                with self.subTest(option=option):
                    result = self.run_zsh('''
                        TEST_PREFIX="$1"
                        unset CMAKE_PREFIX_PATH
                        setopt "$2"
                    ''' + self.startup_sections(only="# Qt6 settings\n") + '''
                        whence -p qmake
                        print -r -- "$CMAKE_PREFIX_PATH"
                    ''', scratch, option)
                    executable, cmake = result.splitlines()
                    self.assertEqual(executable, str(qt / "6.10.1/gcc_64/bin/qmake"))
                    self.assertEqual(cmake.split(":")[0], str(qt / "6.10.1/gcc_64/lib/cmake"))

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

    def test_go_tool_installed_after_first_startup_is_on_path(self):
        with tempfile.TemporaryDirectory(prefix="go home ") as scratch:
            output = self.run_zsh('''
                HOME="$1"
                unset GOPATH
                go() { :; }
                source "$2" || exit 1
                tool="$HOME/.local/.go/bin/new-go-tool"
                touch "$tool" && chmod +x "$tool" || exit 2
                whence -p new-go-tool
            ''', scratch, PLUGIN)
            self.assertEqual(output, str(Path(scratch) / ".local/.go/bin/new-go-tool"))

    def test_go_bins_follow_gopath_order_after_reloading(self):
        section = PLUGIN.read_text().split("# Set Go language\n", 1)[1].split("# Set Cargo\n", 1)[0]
        with tempfile.TemporaryDirectory(prefix="go paths ") as scratch:
            root = Path(scratch)
            for name in (".local/.go", "second", "third"):
                (root / name / "bin").mkdir(parents=True)
            output = self.run_zsh('''
                HOME="$1"
                GOPATH="$HOME/second:$HOME/third:$HOME/second"
                PATH=/usr/bin
                go() { :; }
            ''' + section + section + '\nprint -rl -- "$GOPATH" "$PATH"', root)
            self.assertEqual(output.splitlines(), [
                f"{root}/.local/.go:{root}/second:{root}/third:{root}/second",
                f"{root}/.local/.go/bin:{root}/second/bin:{root}/third/bin:/usr/bin",
            ])

    def test_mentor_homes_are_single_exported_directories(self):
        section = self.startup_sections(only="# Mentor  settings\n")
        with tempfile.TemporaryDirectory(prefix="mentor homes ") as scratch:
            root = Path(scratch)
            tools = ("calibre", "questasim", "tessent", "oasys")
            for base in ("custom", "EDA/Mentor"):
                for tool in tools:
                    (root / base / tool).mkdir(parents=True)
            for preset, expected in (("custom", "custom"), ("missing", "EDA/Mentor"), ("", "EDA/Mentor")):
                with self.subTest(preset=preset):
                    output = self.run_zsh('''
                        TEST_PREFIX="$1"
                        setopt extended_glob
                        unset CALIBRE_HOME QUESTA_HOME TESSENT_HOME OASYS_HOME
                        if [[ -n "$2" ]]; then
                            CALIBRE_HOME="$1/$2/calibre"
                            QUESTA_HOME="$1/$2/questasim"
                            TESSENT_HOME="$1/$2/tessent"
                            OASYS_HOME="$1/$2/oasys"
                        fi
                    ''' + section + """
                        command zsh -fc 'print -rl -- "$CALIBRE_HOME" "$QUESTA_HOME" "$TESSENT_HOME" "$OASYS_HOME"'
                    """, root, preset)
                    self.assertEqual(output.splitlines(), [str(root / expected / tool) for tool in tools])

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

    def test_synopsys_bins_reject_path_separators_and_load_once(self):
        section = self.startup_sections(only="# Synopsys settings\n")
        with tempfile.TemporaryDirectory(prefix="synopsys paths ") as scratch:
            root = Path(scratch)
            base = root / "EDA/Synopsys"
            valid = base / "vendor/tool/bin"
            valid.mkdir(parents=True)
            (base / "vendor:other/tool/bin").mkdir(parents=True)
            code = 'TEST_PREFIX="$1"; setopt extended_glob; PATH=/usr/bin\n'
            code += section + section + '\nprint -r -- "$PATH"'
            self.assertEqual(self.run_zsh(code, root), f"{valid}:/usr/bin")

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

    def test_node_selection_preserves_nvm_choice_and_skips_broken_selection(self):
        with tempfile.TemporaryDirectory(prefix="nvm choice ") as scratch:
            root = Path(scratch)
            nvm = root / "data/bosios/nvm"
            versions = nvm / "versions/node"
            for version in ("v20", "v22"):
                (versions / version / "bin").mkdir(parents=True)
                (versions / version / "bin/node").touch(mode=0o755)
            (nvm / "nvm.sh").write_text(
                'export NVM_BIN="$NVM_DIR/versions/node/$2/bin"\n'
                'export PATH="$NVM_BIN:$PATH"\n'
            )
            for choice, expected in (("v20", "v20"), ("missing", "v22")):
                with self.subTest(choice=choice):
                    output = self.run_zsh('TEST_PREFIX="$1"; setopt extended_glob\n'
                                          + self.startup_sections(only="# Set env for eda-rocky8\n")
                                          + '\nwhence -p node', root, choice)
                    self.assertEqual(output, str(versions / expected / "bin/node"))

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
            for preset in ("", "/custom modules:/shared"):
                with self.subTest(preset=preset):
                    output = self.run_zsh('''
                        TEST_PREFIX="$1"; setopt extended_glob
                        unset NODE_PATH NVM_BIN
                        [[ -z "$2" ]] || export NODE_PATH="$2"
                    ''' + self.startup_sections(only="# Set env for eda-rocky8\n") + '''
                        whence -p node
                        print -r -- "${NODE_PATH-unset}"
                    ''', root, preset)
                    self.assertEqual(output.splitlines(), [str(versions / "v22.12.0/bin/node"), preset or "unset"])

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

    def test_pip_aliases_are_set_once_for_multiple_python_installations(self):
        with tempfile.TemporaryDirectory() as tmp:
            for version in ("3.11", "3.12"):
                (Path(tmp) / f"home/.local/lib/python{version}/site-packages/pip").mkdir(parents=True)
            output = self.run_zsh(
                'TEST_PREFIX="$1"\nalias() { print -rl -- "$@"; builtin alias "$@"; }\n'
                + self.startup_sections(only="# Alias pip3\n"), tmp)
            self.assertEqual(output.splitlines(), ["pip=python3 -m pip", "pip3=python3 -m pip"])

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
                'TEST_PREFIX="$1"; unset NVM_BIN; setopt extended_glob\n' + self.startup_sections()
                + '\nprint -r -- "$PATH"', root,
            )
            entries = output.split(":")
            for name in (links[0] + "/bin", links[1], links[2], links[4] + "/bin", links[5] + "/bin", links[6] + "/bin"):
                with self.subTest(directory=name):
                    self.assertIn(str(root / name), entries)
            self.run_zsh(
                'TEST_PREFIX="$1"; ' + self.startup_sections(only="# Alias pip3\n")
                + '\n(( $+aliases[pip] ))', root,
            )


if __name__ == "__main__":
    unittest.main()
