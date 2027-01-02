"""Configuration helpers, tested with isolated paths: python3 tests/function/test_config.py."""

import ast
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

FUNCTIONS = Path(__file__).resolve().parents[2] / "function/function.zsh"


class ConfigTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="zinit config ")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.home = self.root / "home"
        self.share = self.root / "share"
        self.backup = self.root / "backup"
        for directory in (self.home, self.share, self.backup):
            directory.mkdir()
        source = FUNCTIONS.read_text(encoding="utf-8").replace("/usr/share", "${PLUGIN_TEST_SHARE}")
        self.functions = self.root / "functions.zsh"
        self.functions.write_text(source, encoding="utf-8")

    def run_zsh(self, code, *args, succeeds=True, cwd=None):
        env = dict(os.environ, HOME=str(self.home), XDG_CONFIG_HOME=str(self.home / ".config"),
                   GIT_CONFIG_NOSYSTEM="1")
        env.pop("GIT_CONFIG_GLOBAL", None)
        result = subprocess.run(
            ["zsh", "-f", "-c",
             'PLUGIN_TEST_SHARE="$1"; source "$2"; shift 2; ' + code,
             "config-test", str(self.share), str(self.functions), *map(str, args)],
            env=env, cwd=cwd, capture_output=True, universal_newlines=True, timeout=5,
        )
        if succeeds:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout)
        return result

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        return path

    def test_git_restore_stops_on_first_failed_write(self):
        config = self.home / ".gitconfig"
        config.write_text("[user]\n    name = One\n    name = Two\n")
        before = config.read_bytes()
        self.run_zsh('''
            GIT_AUTHOR_NAME="New Name" GIT_AUTHOR_EMAIL=test@example.invalid
            restore_stable_configuration
        ''', succeeds=False)
        self.assertEqual(config.read_bytes(), before)

    def test_git_restore_requires_both_identity_values(self):
        config = self.home / ".gitconfig"
        self.run_zsh('''
            GIT_AUTHOR_NAME="New Name"
            unset GIT_AUTHOR_EMAIL
            restore_stable_configuration
        ''', succeeds=False)
        self.assertFalse(config.exists())

    def test_git_restore_preserves_configured_values(self):
        result = self.run_zsh('''
            GIT_AUTHOR_NAME="Test Name" GIT_AUTHOR_EMAIL=test@example.invalid
            setopt shwordsplit
            restore_stable_configuration || exit 1
            for key in user.name user.email alias.logline core.editor protocol.https.allow push.default; do
                git config --global --get "$key" || exit 2
            done
        ''')
        self.assertEqual(result.stdout.splitlines(), [
            "Test Name", "test@example.invalid", "log --graph --abbrev-commit", "gvim", "always", "current",
        ])

    def test_sparse_linux_backup_and_restore_return_success(self):
        original = self.write(self.home / ".vim/vimrc", "set number\n")
        original.chmod(0o640)
        self.run_zsh('backup_linux_config "$1"', self.backup)
        self.assertEqual((self.backup / "vim/vimrc").read_text(), "set number\n")
        original.unlink()
        self.run_zsh('restore_linux_config "$1"', self.backup)
        self.assertEqual(original.read_text(), "set number\n")
        self.assertEqual(original.stat().st_mode & 0o777, 0o640)

    def test_plain_config_round_trip_in_both_directions(self):
        entries = {
            ".vim/.c_cpp/.clangd": "vim/.c_cpp/.clangd",
            ".zshrc": "shell/.zshrc",
            ".oh-my-zsh/custom/ys_modified.zsh-theme": "shell/ys_modified.zsh-theme",
            ".config/nvim/init.vim": "vim/init.vim",
            ".config/git/ignore": "linux/git/ignore",
            ".tessent_startup": "others/.tessent_startup",
            ".config/terminator/config": "terminal_backup_Qt_6/terminator/config",
        }
        for live in entries:
            self.write(self.home / live, live)
        self.run_zsh('backup_linux_config "$1" && backup_terminal_config "$1" 6', self.backup)
        for live, saved in entries.items():
            self.assertTrue((self.backup / saved).is_file(), saved)
            self.assertEqual((self.backup / saved).read_text(), live)
            (self.home / live).unlink()
        self.run_zsh('restore_linux_config "$1" && restore_terminal_config "$1" 6', self.backup)
        for live in entries:
            self.assertEqual((self.home / live).read_text(), live)

    def test_existing_config_directories_need_no_mkdir(self):
        self.write(self.root / "bin/mkdir", "#!/bin/sh\necho unexpected mkdir >&2\nexit 1\n").chmod(0o755)
        for operation in ("backup", "restore"):
            with self.subTest(operation=operation):
                live = self.write(self.home / ".vim/vimrc", "live\n")
                saved = self.write(self.backup / "vim/vimrc", "saved\n")
                self.run_zsh('PATH="$2:$PATH"; ' + operation + '_linux_config "$1"',
                             self.backup, self.root / "bin")
                expected = "live\n" if operation == "backup" else "saved\n"
                self.assertEqual(live.read_text(), expected)
                self.assertEqual(saved.read_text(), expected)

    def test_coc_backup_removes_only_the_top_level_java_home(self):
        for src in (
            '{"xml.java.home":"old","other":{"xml.java.home":"keep"}}',
            '{"other":{"xml.java.home":"keep"},"xml.java.home":"old"}',
        ):
            self.write(self.home / ".vim/coc-settings.json", src)
            self.run_zsh('backup_linux_config "$1"', self.backup)
            saved = (self.backup / "vim/coc-settings.json").read_text()
            self.assertEqual(json.loads(saved), {"other": {"xml.java.home": "keep"}})

    def test_coc_round_trip_preserves_comments_and_escapes_new_path(self):
        src = '{\n // keep\n "url": "https://example.org/*x*/", /* note */ "xml.java.home": "old",\n}\n'
        target = self.write(self.home / ".vim/coc-settings.json", src)
        jdk = '/jdk&#"21'
        self.run_zsh('''
            _check_java_version() { return 1; }
            _find_latest_jdk() { print -r -- "$jdk"; }
            jdk="$2"
            backup_linux_config "$1" && restore_linux_config "$1"
        ''', self.backup, jdk)
        result = target.read_text()
        for fragment in ("// keep", "/* note */", '"https://example.org/*x*/"', json.dumps(jdk)):
            self.assertIn(fragment, result)
        self.assertNotIn('"old"', result)

    def test_coc_ignores_project_python_modules(self):
        self.write(self.root / "json.py", "raise RuntimeError('project json')\n")
        live = self.write(self.home / ".vim/coc-settings.json", '{"keep":true}')
        self.run_zsh('backup_linux_config "$1"', self.backup, cwd=self.root)
        live.write_text("{}")
        self.run_zsh('_check_java_version() { return 0; }; restore_linux_config "$1"',
                     self.backup, cwd=self.root)
        self.assertEqual(json.loads(live.read_text()), {"keep": True})

    def test_coc_invalid_input_preserves_existing_destination(self):
        live = self.home / ".vim/coc-settings.json"
        saved = self.backup / "vim/coc-settings.json"
        for operation, src, dest in (("backup", live, saved), ("restore", saved, live)):
            for malformed in ('{"unfinished":', '{"a":[,]}', '{"a":{ /* bad */ ,}}',
                              '{"a":NaN}', '{"a":Infinity}'):
                with self.subTest(operation=operation, malformed=malformed):
                    self.write(src, malformed)
                    self.write(dest, '{"keep":true}')
                    self.run_zsh('_check_java_version() { return 0; }; ' + operation + '_linux_config "$1"',
                                 self.backup, succeeds=False)
                    self.assertEqual(dest.read_text(), '{"keep":true}')
                    self.assertEqual(list(dest.parent.iterdir()), [dest])

    def test_transforms_refuse_self_references_and_link_loops(self):
        live = self.home / ".vim/coc-settings.json"
        saved = self.backup / "vim/coc-settings.json"
        original = '{"xml.java.home":"original"}'
        for operation, src, dest in (("backup", live, saved), ("restore", saved, live)):
            self.write(src, original)
            dest.parent.mkdir(parents=True, exist_ok=True)
            for link in (src, dest):
                with self.subTest(operation=operation, link=link):
                    dest.symlink_to(link)
                    try:
                        self.run_zsh('_check_java_version() { return 0; }; ' + operation + '_linux_config "$1"',
                                     self.backup, succeeds=False)
                        self.assertEqual(src.read_text(), original)
                        self.assertTrue(dest.is_symlink())
                    finally:
                        dest.unlink()
            src.unlink()

    def test_coc_removing_only_key_also_removes_trailing_comma(self):
        self.write(self.home / ".vim/coc-settings.json", '{"xml.java.home": "/jdk", }\n')
        self.run_zsh('backup_linux_config "$1"', self.backup)
        self.assertEqual(json.loads((self.backup / "vim/coc-settings.json").read_text()), {})

    def test_linux_backup_skips_gdbinit(self):
        self.write(self.home / ".gdbinit", "set history save off\n")
        self.run_zsh('backup_linux_config "$1"', self.backup)
        self.assertFalse((self.backup / "others/.gdbinit").exists())

    def test_linux_backup_preserves_gdb_template_for_restore(self):
        live = self.write(self.home / ".gdbinit", "set history save off\n")
        template = self.write(self.backup / "others/.gdbinit", "set history save on\n")
        self.run_zsh('backup_linux_config "$1"', self.backup)
        self.assertEqual(template.read_text(), "set history save on\n")
        self.run_zsh('restore_linux_config "$1"', self.backup)
        self.assertEqual(live.read_text(), "set history save on\n")
        self.assertEqual(list(self.home.iterdir()), [live])

    def test_gdb_restore_without_template_keeps_existing_file(self):
        live = self.write(self.home / ".gdbinit", "set history save on\n")
        self.run_zsh('restore_linux_config "$1"', self.backup)
        self.assertEqual(live.read_text(), "set history save on\n")

    def test_partial_gdb_restore_does_not_replace_previous_file(self):
        self.write(self.backup / "others/.gdbinit", "sys.path.insert(0, '__GCC_PYTHON_PATH__')\n")
        live = self.write(self.home / ".gdbinit", "previous\n")
        self.run_zsh('''
            sed() { print partial; return 1; }
            _find_gcc_python_path() { print /usr/share/gcc/python; }
            restore_linux_config "$1"
        ''', self.backup, succeeds=False)
        self.assertEqual(live.read_text(), "previous\n")
        self.assertEqual(list(self.home.iterdir()), [live])

    def test_gdb_restore_only_looks_up_gcc_when_needed(self):
        src = self.write(self.backup / "others/.gdbinit", "set history save on\n")
        code = '''
            _find_gcc_python_path() { touch "$HOME/lookup"; print -r -- "/gcc/python"; }
            restore_linux_config "$1"
        '''
        self.run_zsh(code, self.backup)
        self.assertFalse((self.home / "lookup").exists())
        self.assertEqual((self.home / ".gdbinit").read_bytes(), src.read_bytes())
        src.write_text("sys.path.insert(0, '__GCC_PYTHON_PATH__')\n")
        self.run_zsh(code, self.backup)
        self.assertEqual((self.home / ".gdbinit").read_text(), "sys.path.insert(0, '/gcc/python')\n")

    def test_gcc_restore_keeps_python_and_sed_metacharacters(self):
        stored = self.backup / "others/.gdbinit"
        template = "sys.path.insert(0, '__GCC_PYTHON_PATH__')\n"
        for name in ("gcc-A&B", "gcc-A|B", "gcc-joe's", r"gcc-A\tools", "gcc-A\nB"):
            with self.subTest(name=name):
                self.write(stored, template)
                printer = self.write(self.share / name / "python/libstdcxx/v6/printers.py", "")
                self.run_zsh('restore_linux_config "$1"', self.backup)
                printer.unlink()
                statement = ast.parse((self.home / ".gdbinit").read_text()).body[0]
                self.assertEqual(ast.literal_eval(statement.value.args[1]), str(printer.parents[2]))
                self.assertEqual(stored.read_text(), template)

    def test_nonstandard_gcc_restore_preserves_other_imports(self):
        stored = self.backup / "others/.gdbinit"
        template = ("sys.path.insert(0, '/opt/tools/python')\n"
                    "sys.path.insert(0, '__GCC_PYTHON_PATH__')\n"
                    "sys.path.insert(0, '/opt/debug')")
        for name in ("vendor/toolchain/python", "vendor/joe's kit/pretty printers"):
            with self.subTest(name=name):
                self.write(stored, template)
                printer = self.write(self.share / name / "libstdcxx/v6/printers.py", "")
                self.run_zsh('restore_linux_config "$1"', self.backup)
                restored = (self.home / ".gdbinit").read_text().splitlines()
                self.assertEqual(restored[0], "sys.path.insert(0, '/opt/tools/python')")
                self.assertIn(name.split("/")[-1], restored[1])
                self.assertEqual(restored[2], "sys.path.insert(0, '/opt/debug')")
                printer.unlink()
                self.assertEqual(stored.read_text(), template)

    def test_linux_backup_does_not_hide_an_earlier_copy_failure(self):
        self.write(self.home / ".vim/vimrc", "set number\n")
        self.write(self.home / ".tessent_startup", "# later file\n")
        (self.backup / "vim/vimrc").mkdir(parents=True)
        self.run_zsh('backup_linux_config "$1"', self.backup, succeeds=False)

    def test_linux_fonts_conf_round_trip(self):
        original = self.write(self.home / ".config/fontconfig/fonts.conf", "<fontconfig/>\n")
        original.chmod(0o640)
        self.run_zsh('backup_linux_config "$1"', self.backup)
        self.assertEqual((self.backup / "linux/fonts.conf").read_text(), "<fontconfig/>\n")
        original.unlink()
        (original.parent).rmdir()
        self.run_zsh('restore_linux_config "$1"', self.backup)
        self.assertEqual(original.read_text(), "<fontconfig/>\n")
        self.assertEqual(original.stat().st_mode & 0o777, 0o640)

    def test_linux_gtk_settings_round_trip(self):
        settings = "[Settings]\ngtk-theme-name=Adwaita\n"
        original = self.write(self.home / ".config/gtk-3.0/settings.ini", settings)
        original.chmod(0o640)
        self.run_zsh('backup_linux_config "$1"', self.backup)
        stored = self.backup / "linux/gtk-3.0/settings.ini"
        self.assertTrue(stored.is_file())
        self.assertEqual(stored.read_text(), settings)
        self.assertEqual(stored.stat().st_mode & 0o777, 0o640)
        original.unlink()
        original.parent.rmdir()
        self.run_zsh('restore_linux_config "$1"', self.backup)
        self.assertEqual(original.read_text(), settings)
        self.assertEqual(original.stat().st_mode & 0o777, 0o640)

    def test_linux_restore_does_not_hide_an_earlier_copy_failure(self):
        self.write(self.backup / "vim/vimrc", "set number\n")
        self.write(self.backup / "others/.tessent_startup", "# later file\n")
        (self.home / ".vim/vimrc").mkdir(parents=True)
        self.run_zsh('restore_linux_config "$1"', self.backup, succeeds=False)

    def test_linux_backup_reports_destination_creation_failure(self):
        blocked = self.write(self.root / "blocked", "not a directory\n")
        self.write(self.home / ".tessent_startup", "# fixture\n")
        self.run_zsh('backup_linux_config "$1"', blocked, succeeds=False)

    def test_dracula_install_reports_failures_and_cleans_up(self):
        work = self.root / "work"
        work.mkdir()
        for case in ("missing", "blocked", "directory", "source-dir", "source-link", "success"):
            with self.subTest(case=case):
                target = self.home / case / "Dracula.colorscheme"
                if case == "blocked":
                    target.parent.touch()
                elif case == "directory":
                    target.mkdir(parents=True)
                result = self.run_zsh('''
                    export TMPDIR="$1"
                    fixture="$2"
                    git() {
                        mkdir -p -- "$argv[-1]" || return 1
                        local theme="$argv[-1]/Dracula.colorscheme"
                        case "$fixture" in
                            missing) return 0 ;;
                            source-dir) mkdir -- "$theme" ;;
                            source-link) ln -s elsewhere "$theme" ;;
                            *) print theme > "$theme" ;;
                        esac
                    }
                    ensure_dracula_konsole "$3"
                ''', work, case, target, succeeds=case == "success")
                self.assertEqual(list(work.iterdir()), [])
                if case == "success":
                    self.assertEqual(target.read_text(), "theme\n")
                else:
                    self.assertNotIn("theme installed", result.stdout)
                    if case.startswith("source-"):
                        self.assertFalse(target.exists() or target.is_symlink())

    def test_terminal_direct_qt_dependency_skips_ldd(self):
        self.write(self.home / "bin/konsole", "#!/bin/sh\n").chmod(0o755)
        for version in ("5", "6"):
            with self.subTest(version=version):
                self.run_zsh('''
                    PATH="$HOME/bin:$PATH"
                    qt="$2"
                    readelf() {
                        [[ "$1" == -d && "$argv[-1]" == "$HOME/bin/konsole" ]] || return 1
                        print -r -- "  0x0001 (NEEDED)  Shared library: [libQt${qt}Core.so.$qt]"
                    }
                    ldd() { touch "$HOME/ldd-called-$qt"; return 1; }
                    backup_terminal_config "$1"
                ''', self.backup, version)
                self.assertFalse((self.home / f"ldd-called-{version}").exists())
                self.assertTrue((self.backup / f"terminal_backup_Qt_{version}").is_dir())

    def test_terminal_missing_readelf_skips_command_not_found_handler(self):
        self.write(self.home / "bin/konsole", "#!/bin/sh\n").chmod(0o755)
        self.run_zsh('''
            for tool in mkdir grep head; do
                ln -s "$(whence -p "$tool")" "$HOME/bin/$tool" || exit 1
            done
            PATH="$HOME/bin"
            command_not_found_handler() { print -r -- "$1" > "$HOME/missing"; return 127; }
            ldd() { print 'libQt5Core.so.5'; }
            backup_terminal_config "$1"
        ''', self.backup)
        self.assertTrue((self.backup / "terminal_backup_Qt_5").is_dir())
        self.assertFalse((self.home / "missing").exists())

    def test_terminal_qt_detection_uses_executable_despite_alias(self):
        self.write(self.home / "bin/konsole", "#!/bin/sh\n").chmod(0o755)
        config = self.write(self.home / ".config/konsolerc", "[General]\n")
        self.run_zsh('''
            PATH="$HOME/bin:$PATH"
            alias konsole='konsole --new-tab'
            readelf() { print '  0x0001 (NEEDED)  Shared library: [libkonsoleapp.so]'; }
            ldd() { [[ "$1" == "$HOME/bin/konsole" ]] && print 'libQt6Core.so.6 => /lib/libQt6Core.so.6'; }
            backup_terminal_config "$1" || exit 1
            print changed > "$HOME/.config/konsolerc"
            readelf() { print '  0x0001 (NEEDED)  Shared library: [libQt5Core.so.5]'; return 1; }
            restore_terminal_config "$1"
        ''', self.backup)
        self.assertTrue((self.backup / "terminal_backup_Qt_6/konsole/konsolerc").is_file())
        self.assertEqual(config.read_text(), "[General]\n")

    def test_terminal_warm_copies_skip_mkdir_and_explicit_version_skips_probe(self):
        self.write(self.home / "bin/konsole", "#!/bin/sh\n").chmod(0o755)
        self.write(self.root / "bin/mkdir", "#!/bin/sh\necho unexpected mkdir >&2\nexit 1\n").chmod(0o755)
        for name in (".config/terminator/config", ".config/konsolerc", ".local/share/konsole/theme"):
            self.write(self.home / name, "original\n")
        self.run_zsh('''
            PATH="$HOME/bin:$PATH"
            readelf() { touch "$HOME/probed"; }
            ldd() { touch "$HOME/probed"; }
            backup_terminal_config "$1" 5 || exit 1
            PATH="$2:$PATH"
            backup_terminal_config "$1" 5 || exit 2
            print changed > "$HOME/.config/konsolerc"
            restore_terminal_config "$1" 5
        ''', self.backup, self.root / "bin")
        self.assertFalse((self.home / "probed").exists())
        self.assertEqual((self.home / ".config/konsolerc").read_text(), "original\n")

    def test_terminal_backup_and_restore_handle_empty_directories(self):
        (self.home / ".local/share/konsole").mkdir(parents=True)
        self.run_zsh('backup_terminal_config "$1" 5', self.backup)
        self.run_zsh('restore_terminal_config "$1" 5', self.backup)

    def test_terminal_round_trip_keeps_hidden_files_and_links(self):
        original = self.write(self.home / ".local/share/konsole/.hidden-theme", "[General]\n")
        original.chmod(0o640)
        link = original.parent / "theme-link"
        link.symlink_to(".hidden-theme")
        self.run_zsh('backup_terminal_config "$1" 5', self.backup)
        stored = self.backup / "terminal_backup_Qt_5/konsole/share-konsole/.hidden-theme"
        self.assertTrue(stored.is_file())
        self.assertEqual(stored.stat().st_mode & 0o777, 0o640)
        self.assertTrue((stored.parent / "theme-link").is_symlink())
        original.unlink()
        link.unlink()
        self.run_zsh('restore_terminal_config "$1" 5', self.backup)
        self.assertEqual(original.read_text(), "[General]\n")
        self.assertTrue(link.is_symlink())

    def test_konsole_restore_creates_missing_config_directory(self):
        stored = self.backup / "terminal_backup_Qt_5/konsole/konsolerc"
        self.write(stored, "[General]\n")
        self.run_zsh('restore_terminal_config "$1" 5', self.backup)
        self.assertEqual((self.home / ".config/konsolerc").read_text(), "[General]\n")

    def test_terminal_backup_and_restore_report_copy_failures(self):
        self.write(self.home / ".config/konsolerc", "[General]\n")
        self.write(self.home / ".local/share/konsole/theme", "# later file\n")
        destination = self.backup / "terminal_backup_Qt_5/konsole/konsolerc"
        destination.mkdir(parents=True)
        self.run_zsh('backup_terminal_config "$1" 5', self.backup, succeeds=False)
        destination.rmdir()
        self.write(destination, "[General]\n")
        (self.home / ".config/konsolerc").unlink()
        (self.home / ".config/konsolerc").mkdir()
        self.run_zsh('restore_terminal_config "$1" 5', self.backup, succeeds=False)

    def test_copy_helper_reports_success_and_missing_templates(self):
        workspace = self.root / "project"
        workspace.mkdir()
        self.write(self.home / ".vim/.c_cpp/.clangd", "# template\n")
        self.run_zsh('check_and_copy_file "$1" .clangd', workspace)
        self.assertEqual((workspace / ".clangd").read_text(), "# template\n")
        self.run_zsh('check_and_copy_file "$1" missing', workspace, succeeds=False)

    def test_configure_rejects_linked_directories_and_nonregular_targets(self):
        self.write(self.home / ".vim/.c_cpp/.vscode/launch.json", "{}")
        for kind in ("link", "directory", "file-link", "dangling"):
            with self.subTest(kind=kind):
                workspace = self.root / kind
                workspace.mkdir()
                folder = workspace / ".vscode"
                if kind == "link":
                    folder.symlink_to(self.share)
                else:
                    folder.mkdir()
                    target = folder / "launch.json"
                    if kind == "directory":
                        target.mkdir()
                    else:
                        target.symlink_to(self.share / kind)
                        if kind == "file-link":
                            (self.share / kind).touch()
                self.run_zsh("configure vscode", cwd=workspace, succeeds=False)
                self.assertFalse((self.share / "launch.json").exists())

    def test_copy_helper_rejects_parent_traversal(self):
        workspace = self.root / "project"
        workspace.mkdir()
        self.write(self.home / ".vim/.c_cpp/../outside", "template")
        self.run_zsh('check_and_copy_file "$1" ../outside', workspace, succeeds=False)
        self.assertFalse((self.root / "outside").exists())

    def test_configure_modes_copy_files_and_return_success(self):
        clang = (".clangd", ".clang-format", ".clang-tidy")
        templates = (*clang, ".vscode/launch.json", ".vimspector.json")
        for name in templates:
            self.write(self.home / ".vim/.c_cpp" / name, name + "\n")
        modes = (
            ("clang", clang, False),
            ("vscode", (".vscode/launch.json",), False),
            ("vimspector", (".vimspector.json",), True),
            ("dbg", (".vscode/launch.json", ".vimspector.json"), True),
            ("all", templates, True),
            ("", (*clang, ".vimspector.json"), True),
        )
        for index, (mode, expected_files, opens_editor) in enumerate(modes):
            with self.subTest(mode=mode):
                workspace = self.root / str(index)
                workspace.mkdir()
                (workspace / ".root").touch()
                calls = self.home / "editor-calls"
                if calls.exists():
                    calls.unlink()
                self.run_zsh(
                    'gvim() { print -r -- "$1" >> "$HOME/editor-calls"; }; configure "$1"',
                    mode, cwd=workspace,
                )
                for name in expected_files:
                    self.assertEqual((workspace / name).read_text(), name + "\n")
                self.assertEqual(calls.exists(), opens_editor)
                if opens_editor:
                    self.assertEqual(calls.read_text().strip(), str(workspace / ".vimspector.json"))

    def test_configure_does_not_use_or_clear_global_workspace(self):
        self.write(self.home / ".vim/.c_cpp/.vscode/launch.json", "{}\n")
        workspace = self.root / "project"
        workspace.mkdir()
        (workspace / ".root").touch()
        self.run_zsh(
            'workspace_path=sentinel; configure vscode || exit; [[ $workspace_path == sentinel ]]',
            cwd=workspace,
        )
        self.assertEqual((workspace / ".vscode/launch.json").read_text(), "{}\n")

    def test_configure_preserves_trailing_newlines_in_root_and_fallback(self):
        self.write(self.home / ".vim/.c_cpp/.vscode/launch.json", "{}\n")
        for marked in (True, False):
            with self.subTest(marked=marked):
                sibling = self.home / ("marked" if marked else "fallback")
                sibling.mkdir()
                project = sibling.with_name(sibling.name + "\n\n")
                project.mkdir()
                cwd = project
                if marked:
                    (project / ".root").touch()
                    cwd = project / "src"
                    cwd.mkdir()
                self.run_zsh('REPLY=previous; configure vscode && [[ $REPLY == previous ]]', cwd=cwd)
                self.assertFalse((sibling / ".vscode").exists())
                self.assertTrue((project / ".vscode/launch.json").is_file())

    def test_configure_rejects_invalid_action_without_leaking_state(self):
        self.run_zsh('configure invalid', succeeds=False)
        self.run_zsh('configure invalid >/dev/null 2>&1; [[ -z ${workspace_path+x} ]]')

    def test_configure_preserves_existing_file_and_stops_before_editor_on_copy_failure(self):
        workspace = self.root / "project"
        workspace.mkdir()
        (workspace / ".root").touch()
        target = self.write(workspace / ".vimspector.json", "local settings\n")
        self.write(self.home / ".vim/.c_cpp/.vimspector.json", "template\n")
        self.run_zsh('gvim() { return 0; }; configure vimspector', cwd=workspace)
        self.assertEqual(target.read_text(), "local settings\n")
        target.unlink()
        self.run_zsh(
            'cp() { return 1; }; gvim() { print called > "$HOME/editor-calls"; }; configure vimspector',
            succeeds=False, cwd=workspace,
        )
        self.assertFalse((self.home / "editor-calls").exists())

    def test_standard_gcc_lookup_avoids_full_find(self):
        printer = self.write(self.share / "gcc-16/python/libstdcxx/v6/printers.py", "# fixture\n")
        stored = self.write(self.backup / "others/.gdbinit", "sys.path.insert(0, '__GCC_PYTHON_PATH__')\n")
        self.run_zsh('find() { return 1; }; restore_linux_config "$1"', self.backup)
        self.assertEqual((self.home / ".gdbinit").read_text(),
                         "sys.path.insert(0, '" + str(printer.parents[2]) + "')\n")
        self.assertIn("__GCC_PYTHON_PATH__", stored.read_text())

    def test_gcc_lookup_keeps_nonstandard_and_directory_fallbacks(self):
        printer = self.write(self.share / "vendor/gcc-A\nB/python/libstdcxx/v6/printers.py", "# fixture\n")
        result = self.run_zsh('_find_gcc_python_path')
        self.assertEqual(result.stdout.strip(), str(printer.parents[2]))
        printer.unlink()
        result = self.run_zsh('_find_gcc_python_path')
        self.assertEqual(result.stdout.strip(), str(printer.parents[2]))


if __name__ == "__main__":
    unittest.main()
