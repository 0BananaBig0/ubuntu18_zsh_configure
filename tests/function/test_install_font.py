"""Offline font installation checks: python3 tests/function/test_install_font.py."""

import os
from pathlib import Path
import shutil
import subprocess
import tarfile
import tempfile
import unittest
import zipfile


SOURCE = Path(__file__).resolve().parents[2] / "function/install_font.zsh"


class FontTests(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(prefix="font's test ")
        self.addCleanup(self.scratch.cleanup)
        self.root = Path(self.scratch.name)
        self.script = self.root / "install_font.zsh"
        self.script.write_text(SOURCE.read_text().replace("${HOME}", "${FONT_TEST_HOME}"))
        self.work = self.root / "work"
        self.fonts = self.root / "home/.local/share/fonts"
        self.payload = self.root / "payload"
        self.payload.mkdir()
        for family in ("FantasqueSansMono", "JuliaMono"):
            for weight in ("Regular", "Bold"):
                (self.payload / (family + "-" + weight + ".ttf")).write_text("font fixture")
        with zipfile.ZipFile(self.root / "fixture.zip", "w") as archive:
            for font in self.payload.glob("Fantasque*"):
                archive.write(font, "nested/" + font.name)
        with zipfile.ZipFile(self.root / "julia.zip", "w") as archive:
            for font in self.payload.glob("JuliaMono*"):
                archive.write(font, "nested/" + font.name)
        with tarfile.open(self.root / "fixture.tar.gz", "w:gz") as archive:
            for font in self.payload.glob("JuliaMono*"):
                archive.add(font, "nested/" + font.name)

    def run_zsh(self, code):
        # Keep extraction/copy/permissions real; isolate network, sudo and fontconfig.
        setup = r'''
            source "$1"
            FONT_TEST_ROOT="$2"
            FONT_TEST_HOME="$2/home"
            FONT_USE_SUDO=0
            sudo() { print -u2 -- 'unexpected sudo'; return 99; }
            mktemp() {
                if (( $# > 1 )); then command mktemp "$@"; return; fi
                command mkdir -p "$FONT_TEST_ROOT/work" && print -r -- "$FONT_TEST_ROOT/work"
            }
            curl() {
                local url="${@[-3]}" output="${@[-1]}" fixture
                print -r -- "$url" >> "$FONT_TEST_ROOT/urls"
                case "$url" in
                    */FantasqueSansMono.zip) fixture=fixture.zip ;;
                    */JuliaMono-ttf.tar.gz) fixture=fixture.tar.gz ;;
                    */JuliaMono-ttf.zip) fixture=julia.zip ;;
                    *) return 1 ;;
                esac
                command cp "$FONT_TEST_ROOT/$fixture" "$output"
            }
            restorecon() { return 0; }
            fc-cache() { return 0; }
            fc-query() {
                local file
                for file in "$@"; do
                    [[ $file == *.ttf ]] || continue
                    printf '%s\t%s\n' "$file" "${${file:t}%%-*}"
                done
            }
            fc-list() {
                if [[ $1 == :charset=* ]]; then
                    print -l Other juliamono
                    return
                fi
                local file
                for file in "$FONT_TEST_HOME/.local/share/fonts"/**/*.ttf(N); do
                    printf '%s\t%s\n' "$file" "${file:h:t}"
                done
            }
        '''
        return subprocess.run(
            ["zsh", "-f", "-c", setup + code, "font-test", str(self.script), str(self.root)],
            capture_output=True, text=True, timeout=10,
        )

    def assert_success(self, result):
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_finalize_counts_zero_one_two_and_three_matches(self):
        for count in range(4):
            with self.subTest(count=count):
                lines = "\n".join(f"/tmp/font-test/face {i}.ttf\tFantasqueSansMono" for i in range(count))
                expected = " ".join(f'"/tmp/font-test/face {i}.ttf"' for i in range(max(count, 1)))
                result = self.run_zsh(
                    'fc-list() { print -r -- "' + lines + '"; }\n'
                    f'_font_finalize /tmp/font-test FantasqueSansMono {expected}'
                )
                self.assertEqual(result.returncode, 0 if count else 1, result.stdout)
                self.assertEqual("已识别" in result.stdout, bool(count), result.stdout)

    def test_finalize_requires_a_matching_font_inside_destination(self):
        result = self.run_zsh(r'''
            fc-list() {
                printf '%s\t%s\n' \
                    '/usr/share/fonts/JuliaMono-Regular.ttf' JuliaMono \
                    "$FONT_TEST_ROOT/JuliaMono-old/JuliaMono.ttf" JuliaMono \
                    "$FONT_TEST_ROOT/JuliaMono/JuliaMono.ttf" Other
            }
            _font_finalize "$FONT_TEST_ROOT/JuliaMono" JuliaMono "$FONT_TEST_ROOT/JuliaMono/JuliaMono.ttf"
        ''')
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertNotIn("已识别", result.stdout)

    def test_finalize_counts_only_matching_destination_entries(self):
        result = self.run_zsh(r'''
            fc-list() {
                printf '%s\t%s\n' \
                    '/elsewhere/JuliaMono.ttf' JuliaMono \
                    "$FONT_TEST_ROOT/with spaces/face.ttf" juliamono
            }
            _font_finalize "$FONT_TEST_ROOT/with spaces" JuliaMono "$FONT_TEST_ROOT/with spaces/face.ttf"
        ''')
        self.assert_success(result)
        self.assertIn("已识别 1 条", result.stdout)
        self.assertNotIn("/elsewhere/", result.stdout)

    def test_finalize_excludes_another_directory_with_the_same_prefix(self):
        result = self.run_zsh(r'''
            fc-list() { printf '/tmp/font-old/face.ttf\tJuliaMono\n'; }
            _font_finalize /tmp/font JuliaMono /tmp/font-old/face.ttf
        ''')
        self.assertNotEqual(result.returncode, 0, result.stdout)

    def test_family_name_boundaries_and_nerd_font_variants(self):
        for family, function, expected in (
            ("JuliaMonopoly", "install_font_juliamono", 1),
            ("FantasqueSansMystery", "install_font_fantasque", 1),
            ("FantasqueSansM Nerd Font Mono", "install_font_fantasque", 0),
            ("Other,JuliaMono", "install_font_juliamono", 0),
        ):
            with self.subTest(family=family):
                result = self.run_zsh(r'''
                    fc-list() {
                        local file
                        for file in "$FONT_TEST_HOME/.local/share/fonts"/**/*.ttf(N); do
                            printf '%s\t%s\n' "$file" "''' + family + '''"
                        done
                    }
                ''' + function + " --user --only-regular")
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)

    def test_finalize_propagates_cache_and_font_query_failures(self):
        for failure in ("fc-cache", "fc-list", "restorecon"):
            with self.subTest(failure=failure):
                result = self.run_zsh('''
                    fc-list() { print -r -- '/tmp/font-test/face.ttf\tJuliaMono'; }
                ''' + failure + '''() { print -r -- '/tmp/font-test/face.ttf\tJuliaMono'; return 1; }
                    _font_finalize /tmp/font-test JuliaMono /tmp/font-test/face.ttf
                ''')
                self.assertNotEqual(result.returncode, 0, result.stdout)

    def test_labels_are_repaired_before_refreshing_destination(self):
        result = self.run_zsh('''
            restorecon() { print -rl -- "$@" > "$FONT_TEST_ROOT/labels"; }
            fc-cache() {
                [[ -f "$FONT_TEST_ROOT/labels" && "${@[-1]}" == /tmp/font-test ]] || return 1
                print -r -- refreshed > "$FONT_TEST_ROOT/cache"
            }
            fc-list() { print -r -- '/tmp/font-test/face.ttf\tJuliaMono'; }
            _font_finalize /tmp/font-test JuliaMono /tmp/font-test/face.ttf
        ''')
        self.assert_success(result)
        self.assertTrue((self.root / "cache").exists())
        self.assertEqual((self.root / "labels").read_text().splitlines(),
                         ["/tmp/font-test", "/tmp/font-test/face.ttf"])

    def test_every_selected_font_must_be_recognized_by_family(self):
        for family, function in (("JuliaMono", "install_font_juliamono"),
                                 ("FantasqueSansMono", "install_font_fantasque")):
            dest = self.fonts / family
            dest.mkdir(parents=True)
            (dest / f"{family}-Bold.ttf").touch()
            for options in (" --only-regular", ""):
                with self.subTest(family=family, options=options):
                    result = self.run_zsh(r'''
                        fc-list() {
                            local dir="$FONT_TEST_HOME/.local/share/fonts/''' + family + r'''"
                            printf '%s\t%s\n' "$dir/$dir:t-Bold.ttf" "$dir:t" \
                                "$dir/$dir:t-Regular.ttf" Other
                        }
                    ''' + function + " --user" + options)
                    self.assertNotEqual(result.returncode, 0, result.stdout)
                    self.assertIn(f"{family}-Regular.ttf", result.stderr)
                    self.assertFalse(self.work.exists())

    def test_both_installers_copy_regular_fonts_and_cleanup(self):
        for family, function in (("FantasqueSansMono", "install_font_fantasque"), ("JuliaMono", "install_font_juliamono")):
            with self.subTest(family=family):
                result = self.run_zsh(function + " --user --only-regular")
                self.assert_success(result)
                installed = self.fonts / family
                self.assertEqual([p.name for p in installed.iterdir()], [family + "-Regular.ttf"])
                self.assertEqual((installed / (family + "-Regular.ttf")).stat().st_mode & 0o777, 0o644)
                self.assertEqual(installed.stat().st_mode & 0o777, 0o755)
                self.assertFalse(self.work.exists())

    def test_only_fantasque_accepts_a_version(self):
        result = self.run_zsh("install_font_juliamono --user v3.4.0")
        self.assertEqual(result.returncode, 1)
        self.assertFalse((self.root / "urls").exists())
        self.assertFalse(self.work.exists())

        self.assert_success(self.run_zsh("install_font_fantasque v3.4.0 -u"))
        self.assert_success(self.run_zsh("install_font_fantasque -u"))
        urls = (self.root / "urls").read_text().splitlines()
        self.assertIn("/v3.4.0/FantasqueSansMono.zip", urls[0])
        self.assertIn("/v3.5.0/FantasqueSansMono.zip", urls[1])

    def test_combined_install_routes_version_only_to_fantasque(self):
        result = self.run_zsh("install_font_all --user --only-regular 3.4.0")
        self.assert_success(result)
        self.assertTrue((self.fonts / "JuliaMono/JuliaMono-Regular.ttf").exists())
        self.assertIn("/v3.4.0/FantasqueSansMono.zip", (self.root / "urls").read_text())

    def test_download_failure_returns_to_caller_and_cleans_up(self):
        for function in ("install_font_fantasque", "install_font_juliamono"):
            with self.subTest(function=function):
                result = self.run_zsh('curl() { return 1; }\n' + function + ''' --user
                    result=$?
                    [[ $result != 0 && ! -o errexit ]] || exit 1
                    print -r -- caller-alive
                ''')
                self.assert_success(result)
                self.assertIn("caller-alive", result.stdout)
                self.assertFalse(self.work.exists())

    def test_juliamono_does_not_overwrite_caller_variables(self):
        result = self.run_zsh('''
            asset=original
            install_font_juliamono --user || exit 1
            [[ "$asset" == original ]]
        ''')
        self.assert_success(result)

    def test_temporary_directory_failure_does_not_start_download(self):
        for function in ("install_font_fantasque", "install_font_juliamono"):
            with self.subTest(function=function):
                result = self.run_zsh('''
                    mktemp() { return 1; }
                    curl() { print -r -- download-started; return 1; }
                ''' + function + " --user || exit 3")
                self.assertEqual(result.returncode, 3)
                self.assertNotIn("download-started", result.stdout)

    def test_preflight_refuses_unsafe_paths_before_copying_any_files(self):
        outside = self.root / "outside"
        outside.write_text("private")
        outside.chmod(0o600)
        for kind in ("directory-link", "file-link", "directory", "source-link"):
            with self.subTest(kind=kind):
                dest = self.root / kind
                if kind == "directory-link":
                    dest.symlink_to(self.root, target_is_directory=True)
                else:
                    dest.mkdir()
                second = self.payload / "JuliaMono-Regular.ttf"
                if kind == "file-link":
                    (dest / second.name).symlink_to(outside)
                elif kind == "directory":
                    (dest / second.name).mkdir()
                elif kind == "source-link":
                    second.unlink()
                    second.symlink_to(outside)
                result = self.run_zsh('''
                    _font_install_to "$FONT_TEST_ROOT/''' + kind + '''" JuliaMono \
                        "$FONT_TEST_ROOT/payload"/JuliaMono-*.ttf
                ''')
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertFalse((dest / "JuliaMono-Bold.ttf").exists())
                self.assertEqual(outside.read_text(), "private")
                self.assertEqual(outside.stat().st_mode & 0o777, 0o600)

    def test_install_does_not_modify_unrelated_fonts_or_hardlinks(self):
        dest = self.fonts / "JuliaMono"
        dest.mkdir(parents=True)
        unrelated = dest / "old.ttf"
        unrelated.write_text("private")
        unrelated.chmod(0o600)
        (dest / "JuliaMono-Regular.ttf").hardlink_to(unrelated)
        self.assert_success(self.run_zsh("install_font_juliamono --user --only-regular"))
        self.assertEqual(unrelated.read_text(), "private")
        self.assertEqual(unrelated.stat().st_mode & 0o777, 0o600)
        self.assertEqual((dest / "JuliaMono-Regular.ttf").read_text(), "font fixture")

    def test_bad_font_or_wrong_family_stops_before_copy(self):
        dest = self.fonts / "JuliaMono"
        dest.mkdir(parents=True)
        original = dest / "JuliaMono-Regular.ttf"
        original.write_text("working")
        for failure in ("return 1", r"""printf '%s\tOther\n' "$@" """):
            with self.subTest(failure=failure):
                result = self.run_zsh('''
                    fc-query() { ''' + failure + '''; }
                    cp() { print attempted > "$FONT_TEST_ROOT/copied"; command cp "$@"; }
                    install_font_juliamono --user
                ''')
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((self.root / "copied").exists())
                self.assertEqual(list(dest.iterdir()), [original])
                self.assertEqual(original.read_text(), "working")

    def test_install_excludes_competing_writer_through_rollback_then_unlocks(self):
        result = self.run_zsh(r'''
            directory="$FONT_TEST_HOME/.local/share/fonts/JuliaMono"
            regular="$FONT_TEST_ROOT/payload/JuliaMono-Regular.ttf"
            good_list() { printf '%s\tJuliaMono\n' "$directory/JuliaMono-Regular.ttf"; }
            fc-list() {
                # Invoked in a subprocess while the first installer is verifying its copy.
                fc-list() { good_list; }
                if _font_install_to "$directory" JuliaMono "$regular"; then
                    print overwritten > "$FONT_TEST_ROOT/overlap"
                fi
                return 1
            }
            rm() {
                if command flock -n "$directory" true; then
                    print unlocked > "$FONT_TEST_ROOT/overlap"
                fi
                command rm "$@"
            }
            _font_install_to "$directory" JuliaMono "$regular" && exit 2
            [[ ! -e "$directory/JuliaMono-Regular.ttf" ]] || exit 3
            fc-list() { good_list; }
            _font_install_to "$directory" JuliaMono "$regular" || exit 4
            command flock -n "$directory" true
        ''')
        self.assert_success(result)
        self.assertFalse((self.root / "overlap").exists())
        self.assertIn("lock", result.stderr.lower())

    def test_install_rolls_back_replaced_and_new_files(self):
        dest = self.fonts / "JuliaMono"
        dest.mkdir(parents=True)
        old = dest / "JuliaMono-Bold.ttf"
        for failure in (
            'cp() { if [[ $1 == --remove-destination ]]; then command cp "$@"; return 1; fi; command cp "$@"; }',
            "chmod() { return 1; }", "restorecon() { return 1; }",
            "fc-cache() { return 1; }", "fc-list() { return 1; }",
        ):
            with self.subTest(failure=failure):
                old.write_text("previous")
                old.chmod(0o600)
                result = self.run_zsh(failure + "\ninstall_font_juliamono --user")
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(old.read_text(), "previous")
                self.assertEqual(old.stat().st_mode & 0o777, 0o600)
                self.assertEqual(list(dest.iterdir()), [old])
                self.assertFalse(self.work.exists())

    @unittest.skipIf(os.geteuid() == 0, "root can search mode 0600 directories")
    def test_system_install_refuses_inaccessible_existing_fonts(self):
        self.prepare_system_install()
        dest = self.root / "system/fonts/JuliaMono"
        dest.mkdir(parents=True)
        old = dest / "JuliaMono-Regular.ttf"
        for restricted in (dest, dest.parent):
            with self.subTest(restricted=restricted):
                old.write_text("original")
                restricted.chmod(0o600)
                try:
                    result = self.run_zsh('''
                        restricted="$FONT_TEST_ROOT/''' + str(restricted.relative_to(self.root)) + '''"
                        sudo() {
                            command chmod 700 "$restricted"
                            "$@"
                            local rc=$?
                            command chmod 600 "$restricted"
                            return $rc
                        }
                        chown() { return 0; }
                        fc-cache() { return 1; }
                        install_font_juliamono --only-regular
                    ''')
                finally:
                    restricted.chmod(0o755)
                self.assertNotEqual(result.returncode, 0)
                self.assertTrue(old.exists())
                self.assertEqual(old.read_text(), "original")

    def test_failed_system_install_restores_old_file(self):
        self.prepare_system_install()
        dest = self.root / "system/fonts/FantasqueSansMono"
        dest.mkdir(parents=True)
        old = dest / "FantasqueSansMono-Regular.ttf"
        old.write_text("previous")
        result = self.run_zsh('''
            sudo() { "$@"; }
            chown() { return 0; }
            fc-cache() { return 1; }
            install_font_fantasque
        ''')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(old.read_text(), "previous")
        self.assertEqual(list(dest.iterdir()), [old])

    def test_last_glyph_query_failure_rolls_back_under_lock(self):
        dest = self.fonts / "JuliaMono"
        dest.mkdir(parents=True)
        old = dest / "JuliaMono-Regular.ttf"
        old.write_text("previous")
        result = self.run_zsh(r'''
            functions[normal_list]=$functions[fc-list]
            fc-list() {
                if [[ $1 == :charset=26cf ]]; then
                    command flock -n "$FONT_TEST_HOME/.local/share/fonts/JuliaMono" true &&
                        touch "$FONT_TEST_ROOT/unlocked"
                    return 2
                fi
                normal_list "$@"
            }
            install_font_juliamono --user
        ''')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("U+26cf", result.stderr)
        self.assertEqual(old.read_text(), "previous")
        self.assertEqual(list(dest.iterdir()), [old])
        self.assertFalse((self.root / "unlocked").exists())

    def test_glyph_query_error_is_distinct_from_missing_glyph(self):
        setup = r'''
            fc-list() {
                if [[ $1 == :charset=* ]]; then
                    GLYPH_QUERY
                else
                    printf '%s\tJuliaMono\n' "$FONT_TEST_HOME/.local/share/fonts/JuliaMono/JuliaMono-Regular.ttf"
                fi
            }
            install_font_juliamono --user --only-regular
        '''
        result = self.run_zsh(setup.replace("GLYPH_QUERY", "return 2"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("U+23fa", result.stderr)
        self.assertNotIn("未提供", result.stdout)
        result = self.run_zsh(setup.replace("GLYPH_QUERY", "print -l Other Alternative"))
        self.assert_success(result)
        self.assertEqual(result.stdout.count("未提供"), 6)

    def test_glyph_diagnostics_use_native_matching(self):
        result = self.run_zsh(r'''
            grep() { print grep >> "$FONT_TEST_ROOT/tools"; }
            sort() { print sort >> "$FONT_TEST_ROOT/tools"; }
            head() { print head >> "$FONT_TEST_ROOT/tools"; }
            install_font_juliamono --user --only-regular
        ''')
        self.assert_success(result)
        self.assertFalse((self.root / "tools").exists())
        self.assertEqual(result.stdout.count("✔ JuliaMono"), 6)

    def test_permission_failures_are_reported(self):
        result = self.run_zsh('''
            chmod() { return 1; }
            _font_install_to "$FONT_TEST_ROOT/destination" JuliaMono "$FONT_TEST_ROOT/payload/JuliaMono-Regular.ttf"
        ''')
        self.assertNotEqual(result.returncode, 0, result.stdout)

    def test_python_zip_fallback_handles_apostrophe_in_path(self):
        binary_dir = self.root / "bin"
        binary_dir.mkdir()
        for name in ("python3", "mkdir", "cp", "rm", "chmod", "chown", "flock", "grep", "sort"):
            (binary_dir / name).symlink_to(shutil.which(name))
        result = self.run_zsh('PATH="$FONT_TEST_ROOT/bin"\ninstall_font_fantasque --user --only-regular')
        self.assert_success(result)
        self.assertTrue((self.fonts / "FantasqueSansMono/FantasqueSansMono-Regular.ttf").exists())

    def test_juliamono_uses_zip_when_tar_download_fails(self):
        (self.root / "fixture.tar.gz").unlink()
        result = self.run_zsh("install_font_juliamono --user --only-regular")
        self.assert_success(result)
        self.assertTrue((self.fonts / "JuliaMono/JuliaMono-Regular.ttf").exists())
        self.assertFalse(self.work.exists())

    def test_bad_archives_fail_without_installing_and_cleanup(self):
        for function, archive in (("install_font_fantasque", "fixture.zip"), ("install_font_juliamono", "fixture.tar.gz")):
            with self.subTest(function=function):
                (self.root / archive).write_text("not an archive")
                result = self.run_zsh(function + " --user")
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse(self.fonts.exists())
                self.assertFalse(self.work.exists())

    def test_installers_propagate_finalize_failure_when_called_in_condition(self):
        for function in ("install_font_fantasque", "install_font_juliamono", "install_font_all"):
            with self.subTest(function=function):
                result = self.run_zsh('fc-cache() { return 1; }\nif ' + function + ''' --user; then
                    exit 1
                fi
                ''')
                self.assert_success(result)
                self.assertFalse(self.work.exists())

    def test_help_and_invalid_options_have_no_installation_side_effects(self):
        for function in ("install_font_fantasque", "install_font_juliamono", "install_font_all"):
            for option, status in (("--help", 0), ("--invalid", 1)):
                with self.subTest(function=function, option=option):
                    result = self.run_zsh(function + " " + option)
                    self.assertEqual(result.returncode, status)
                    self.assertFalse((self.root / "urls").exists())
                    self.assertFalse(self.work.exists())

    def test_regular_filter_does_not_match_temporary_directory_name(self):
        result = self.run_zsh('''
            mktemp() { command mkdir -p "$FONT_TEST_ROOT/Regular work" && print -r -- "$FONT_TEST_ROOT/Regular work"; }
            install_font_fantasque --user --only-regular
        ''')
        self.assert_success(result)
        self.assertEqual(
            [p.name for p in (self.fonts / "FantasqueSansMono").iterdir()],
            ["FantasqueSansMono-Regular.ttf"],
        )

    def test_codepoint_lookup_reports_fontconfig_failure(self):
        result = self.run_zsh('fc-list() { return 1; }\nfont_who_has U+23fa')
        self.assertNotEqual(result.returncode, 0)

    def prepare_system_install(self):
        # Exercise the non-root branch even when the test runner is root.
        source = self.script.read_text().replace(
            "(( EUID == 0 )) || FONT_USE_SUDO=1", "FONT_USE_SUDO=1"
        ).replace("/usr/share/fonts", "${FONT_TEST_ROOT}/system/fonts")
        self.script.write_text(source)

    def test_system_install_uses_sudo_commands_without_validation(self):
        self.prepare_system_install()
        for family, function in (("FantasqueSansMono", "install_font_fantasque"), ("JuliaMono", "install_font_juliamono")):
            with self.subTest(family=family):
                result = self.run_zsh('''
                    sudo() {
                        case "$1" in
                            mkdir|cp|chown|chmod|restorecon|fc-cache)
                                print -r -- "$1" >> "$FONT_TEST_ROOT/sudo-calls"
                                "$@" ;;
                            *) return 77 ;;
                        esac
                    }
                    chown() { return 0; }
                    fc-list() {
                        local file
                        for file in "$FONT_TEST_ROOT/system/fonts"/**/*.ttf(N); do
                            printf '%s\\t%s\\n' "$file" "${file:h:t}"
                        done
                    }
                ''' + function + " --only-regular")
                self.assert_success(result)
                installed = self.root / "system/fonts" / family / (family + "-Regular.ttf")
                self.assertEqual(installed.read_text(), "font fixture")
                self.assertEqual(installed.stat().st_mode & 0o777, 0o644)
                calls = self.root / "sudo-calls"
                self.assertEqual(set(calls.read_text().splitlines()), {"mkdir", "cp", "chown", "chmod", "restorecon", "fc-cache"})
                calls.unlink()
                self.assertFalse(self.work.exists())

    def test_sudo_command_failure_stops_installation_and_cleans_up(self):
        self.prepare_system_install()
        for function in ("install_font_fantasque", "install_font_juliamono"):
            with self.subTest(function=function):
                result = self.run_zsh('sudo() { return 1; }\n' + function)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((self.root / "system").exists())
                self.assertFalse(self.work.exists())


if __name__ == "__main__":
    unittest.main()
