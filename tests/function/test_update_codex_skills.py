from concurrent.futures import ThreadPoolExecutor, TimeoutError
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest


FUNCTIONS = Path(__file__).resolve().parents[2] / "function/function.zsh"
REMOTE = "git@gitee.com:banana33/skills.git"


class UpdateCodexSkillsTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.home = self.root / "codex home"
        self.skills = self.home / "skills"
        self.source = self.root / "source"
        self.origin = self.root / "origin.git"
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        git_home = self.root / "git-home"
        git_home.mkdir()
        self.env.update(HOME=str(git_home), XDG_CONFIG_HOME=str(git_home / ".config"), GIT_CONFIG_NOSYSTEM="1",
                        GIT_ALLOW_PROTOCOL="file", GIT_TERMINAL_PROMPT="0", LC_ALL="C",
                        GIT_AUTHOR_NAME="Fixture", GIT_AUTHOR_EMAIL="fixture@example.invalid",
                        GIT_COMMITTER_NAME="Fixture", GIT_COMMITTER_EMAIL="fixture@example.invalid")
        self.git(self.root, "init", "-q", "-b", "main", str(self.source))
        (self.source / "a-missing").write_text("from upstream\n")
        (self.source / "nested").mkdir()
        (self.source / "nested/skill").write_text("upstream skill\n")
        (self.source / "same").write_text("shared\n")
        (self.source / "pointer").symlink_to("same")
        self.git(self.source, "add", ".")
        self.git(self.source, "commit", "-qm", "upstream")
        self.git(self.root, "clone", "-q", "--bare", str(self.source), str(self.origin))
        self.git(self.root, "config", "--global", "url." + self.origin.as_uri() + ".insteadOf", REMOTE)

    def git(self, directory, *args):
        return subprocess.check_output(["git", *args], cwd=directory, env=self.env)

    def invoke(self, function, *args, **env):
        return subprocess.run(["zsh", "-f", "-c", 'source "$1"; shift; "$@"',
                               "test", str(FUNCTIONS), function, *args], cwd=self.root,
                              env={**self.env, "CODEX_HOME": str(self.home), **env},
                              capture_output=True, text=True, timeout=15)

    def update(self, message="", **env):
        return self.invoke("update_codex_skills", message, **env)

    def test_url_rewrite_is_local_without_git_config_global(self):
        self.env.pop("GIT_CONFIG_GLOBAL", None)
        self.assertEqual(self.git(self.root, "ls-remote", "--get-url", REMOTE).decode().strip(),
                         self.origin.as_uri())
        for name in ("HOME", "XDG_CONFIG_HOME"):
            self.assertIn(self.root, Path(self.env[name]).parents)

    def assert_upload_refused(self, reason):
        (self.skills / "untracked").touch()

        def snapshot():
            return (self.git(self.skills, "rev-parse", "HEAD"),
                    self.git(self.skills, "ls-files", "-s", "-z"),
                    (self.skills / "same").read_bytes(),
                    self.git(self.origin, "rev-parse", "main"))

        before = snapshot()
        result = self.update("retry")
        self.assertEqual(snapshot(), before)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(reason, result.stderr)

    def test_upload_preserves_conflicted_stash_pop(self):
        self.assertEqual(self.update().returncode, 0)
        same = self.skills / "same"
        same.write_text("stashed\n")
        self.git(self.skills, "stash")
        same.write_text("committed\n")
        self.git(self.skills, "commit", "-qam", "change same")
        with self.assertRaises(subprocess.CalledProcessError):
            self.git(self.skills, "stash", "pop")
        self.assertTrue(self.git(self.skills, "ls-files", "-u"))
        self.assert_upload_refused("unmerged")

    def test_upload_preserves_pending_merge(self):
        self.assertEqual(self.update().returncode, 0)
        self.git(self.skills, "switch", "-qc", "topic")
        (self.skills / "same").write_text("merging\n")
        self.git(self.skills, "commit", "-qam", "topic")
        self.git(self.skills, "switch", "-q", "main")
        self.git(self.skills, "merge", "--no-ff", "--no-commit", "topic")
        self.assert_upload_refused("merge")

    def test_upload_preserves_interrupted_rebase(self):
        self.assertEqual(self.update().returncode, 0)
        (self.skills / "same").write_text("local\n")
        (self.source / "same").write_text("upstream\n")
        self.git(self.source, "commit", "-qam", "upstream change")
        self.git(self.source, "push", "-q", str(self.origin), "main")
        self.assertNotEqual(self.update("first attempt").returncode, 0)
        self.assertTrue(self.git(self.skills, "ls-files", "-u"))
        self.assert_upload_refused("rebase")

    def test_upload_preserves_detached_head(self):
        self.assertEqual(self.update().returncode, 0)
        self.git(self.skills, "switch", "-q", "--detach")
        self.assert_upload_refused("detached")

    def test_upload_preserves_bisect_on_attached_branch(self):
        self.assertEqual(self.update().returncode, 0)
        self.git(self.skills, "bisect", "start", "--no-checkout")
        self.assert_upload_refused("bisect")

    def test_matching_push_does_not_publish_other_branches(self):
        self.assertEqual(self.update().returncode, 0)
        self.git(self.skills, "config", "push.default", "matching")
        self.git(self.skills, "switch", "-qc", "topic")
        self.git(self.skills, "push", "-q", "origin", "topic")
        before = self.git(self.origin, "rev-parse", "topic")
        (self.skills / "same").write_text("unfinished")
        self.git(self.skills, "commit", "-qam", "unfinished")
        self.git(self.skills, "switch", "-q", "main")
        (self.skills / "same").write_text("ready")
        result = self.update("publish main")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git(self.origin, "show", "main:same"), b"ready")
        self.assertEqual(self.git(self.origin, "rev-parse", "topic"), before)

    def test_upload_tracks_upstream_name_and_remote(self):
        self.assertEqual(self.update().returncode, 0)
        self.git(self.skills, "branch", "-m", "local-name")
        self.git(self.skills, "remote", "rename", "origin", "upstream")
        self.git(self.skills, "config", "push.default", "current")
        self.git(self.skills, "config", "remote.pushDefault", "offline")
        (self.skills / "same").write_text("new")
        result = self.update("publish")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git(self.origin, "show", "main:same"), b"new")
        self.assertEqual(self.git(self.origin, "branch", "--list", "local-name"), b"")

    def test_upload_source_cannot_be_shadowed_by_head_tag(self):
        self.assertEqual(self.update().returncode, 0)
        self.git(self.skills, "switch", "-qc", "topic")
        (self.skills / "same").write_text("unfinished")
        self.git(self.skills, "commit", "-qam", "unfinished")
        self.git(self.skills, "switch", "-q", "main")
        self.git(self.skills, "update-ref", "refs/tags/HEAD", "refs/heads/topic")
        (self.skills / "same").write_text("ready")
        result = self.update("publish main")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git(self.origin, "show", "main:same"), b"ready")

    def test_upload_requires_upstream_before_staging(self):
        self.assertEqual(self.update().returncode, 0)
        self.git(self.skills, "branch", "--unset-upstream")
        self.assert_upload_refused("upstream")

    def test_upload_refuses_missing_tracking_ref(self):
        self.assertEqual(self.update().returncode, 0)
        self.git(self.skills, "config", "branch.main.merge", "refs/heads/missing")
        self.assert_upload_refused("upstream")

    def test_retry_publishes_existing_commit_without_creating_another(self):
        self.assertEqual(self.update().returncode, 0)
        self.git(self.skills, "remote", "set-url", "--push", "origin", str(self.root / "offline"))
        (self.skills / "new-skill").write_text("local edit")
        self.assertNotEqual(self.update("publish new skill").returncode, 0)
        pending = self.git(self.skills, "rev-parse", "HEAD")
        self.assertNotEqual(self.git(self.origin, "rev-parse", "main"), pending)
        self.git(self.skills, "remote", "set-url", "--push", "origin", str(self.origin))
        self.assertEqual(self.update().returncode, 0)
        self.assertNotEqual(self.git(self.origin, "rev-parse", "main"), pending)
        retry = self.update("publish new skill")
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self.assertEqual(self.git(self.origin, "rev-parse", "main"), pending)

    def test_retry_ignores_stash_metadata(self):
        self.assertEqual(self.update().returncode, 0)
        self.git(self.skills, "config", "status.showStash", "true")
        (self.skills / "same").write_text("ready")
        self.git(self.skills, "commit", "-qam", "pending")
        pending = self.git(self.skills, "rev-parse", "HEAD")
        (self.skills / "same").write_text("unfinished")
        self.git(self.skills, "stash")
        result = self.update("retry")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.git(self.origin, "rev-parse", "main"), pending)
        self.assertEqual(self.git(self.skills, "show", "stash:same"), b"unfinished")

    def test_dirty_submodule_does_not_block_pending_push(self):
        self.assertEqual(self.update().returncode, 0)
        self.git(self.skills, "submodule", "add", "-q", str(self.origin), "child")
        self.git(self.skills, "commit", "-qm", "add child")
        pending = self.git(self.skills, "rev-parse", "HEAD")
        child = self.skills / "child/same"
        child.write_text("unfinished")
        result = self.update("retry")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.git(self.origin, "rev-parse", "main"), pending)
        self.assertEqual(child.read_text(), "unfinished")

    def test_index_comparison_failure_cannot_commit_or_publish(self):
        self.assertEqual(self.update().returncode, 0)
        (self.skills / "same").write_text("new")
        wrapper = self.root / "git"
        wrapper.write_text('#!/bin/sh\nif [ "$1" = diff ]; then exit 128; fi\nexec "$TEST_GIT" "$@"\n')
        wrapper.chmod(0o755)
        before = self.git(self.skills, "rev-parse", "HEAD")
        result = self.update("upload", PATH=str(self.root) + os.pathsep + self.env["PATH"],
                             TEST_GIT=shutil.which("git"))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.git(self.skills, "rev-parse", "HEAD"), before)
        self.assertEqual(self.git(self.origin, "rev-parse", "main"), before)

    def test_bootstrap_and_status_skip_directory_hooks(self):
        self.skills.mkdir(parents=True)
        (self.skills / "local").write_text("keep\n")
        result = subprocess.run(["zsh", "-fc", '''
            source "$1"
            chpwd() { print -r -- "directory hook ran"; }
            update_codex_skills && status_codex_skills
        ''', "test", str(FUNCTIONS)], cwd=self.root, capture_output=True, text=True,
            env={**self.env, "CODEX_HOME": str(self.home)}, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("directory hook ran", result.stdout)
        self.assertEqual((self.skills / "a-missing").read_text(), "from upstream\n")
        self.assertEqual((self.skills / "local").read_text(), "keep\n")

    def test_bootstrap_is_independent_of_caller_array_indexing(self):
        self.skills.mkdir(parents=True)
        (self.skills / "same").write_text("shared\n")
        result = subprocess.run(["zsh", "-fc", '''
            source "$1"
            setopt ksharrays
            update_codex_skills || exit 1
            [[ -o ksharrays ]]
        ''', "test", str(FUNCTIONS)], cwd=self.root, capture_output=True, text=True,
            env={**self.env, "CODEX_HOME": str(self.home)}, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.skills / ".git").is_dir())

    def run_overlapping_updates(self, paused_command, first_message="", second_message=""):
        alias_home = self.root / "alias home"
        alias_home.mkdir()
        (alias_home / "skills").symlink_to(self.skills, target_is_directory=True)
        fake_bin = self.root / "bin"
        fake_bin.mkdir()
        wrapper = fake_bin / "git"
        wrapper.write_text(
            '#!/bin/sh\n'
            'if [ "$1" = "$TEST_PAUSED_COMMAND" ]; then\n'
            '  : > "$TEST_READY"\n'
            '  while [ ! -e "$TEST_RELEASE" ]; do sleep 0.01; done\n'
            'fi\n'
            'exec "$TEST_GIT" "$@"\n')
        wrapper.chmod(0o755)
        ready = self.root / "git-ready"
        release = self.root / "git-release"
        with ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(
                self.update, first_message, PATH=str(fake_bin) + os.pathsep + self.env["PATH"],
                TEST_PAUSED_COMMAND=paused_command,
                TEST_READY=str(ready), TEST_RELEASE=str(release), TEST_GIT=shutil.which("git"))
            try:
                deadline = time.monotonic() + 5
                while not ready.exists() and not first.done() and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(ready.exists(), f"first update never reached git {paused_command}")
                second = workers.submit(self.update, second_message, CODEX_HOME=str(alias_home))
                try:
                    second.result(timeout=2)
                except TimeoutError:
                    pass  # The second update waits while the first is paused.
            finally:
                release.touch()
            for update in (first, second):
                result = update.result()
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_overlapping_updates_publish_a_single_commit(self):
        self.assertEqual(self.update().returncode, 0)
        (self.skills / "new-skill").write_text("keep\n")
        self.run_overlapping_updates("commit", "first upload", "second upload")
        self.assertEqual(self.git(self.origin, "log", "--format=%s", "main"), b"first upload\nupstream\n")
        self.assertEqual(self.git(self.origin, "show", "main:new-skill"), b"keep\n")

    def test_update_through_alias_waits_for_the_initial_clone(self):
        self.run_overlapping_updates("clone")
        self.assertEqual(self.git(self.skills, "rev-parse", "HEAD"),
                         self.git(self.origin, "rev-parse", "main"))

    def test_synchronized_clean_checkout_does_not_require_push_access(self):
        self.assertEqual(self.update().returncode, 0)
        self.git(self.skills, "remote", "set-url", "--push", "origin", str(self.root / "offline"))
        result = self.update("publish if needed")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_new_skills_publish_when_status_hides_untracked_files(self):
        self.assertEqual(self.update().returncode, 0)
        self.git(self.skills, "config", "status.showUntrackedFiles", "no")
        (self.skills / "new-skill").write_text("new skill")
        self.assertIn("new-skill", self.invoke("status_codex_skills").stdout)
        result = self.update("add skill")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"new-skill", self.git(self.origin, "ls-tree", "--name-only", "main"))

    def test_failed_change_detection_stops_before_sync(self):
        self.assertEqual(self.update().returncode, 0)
        (self.skills / "new-skill").touch()
        fake_bin = self.root / "bin"
        fake_bin.mkdir()
        wrapper = fake_bin / "git"
        wrapper.write_text('#!/bin/sh\nif [ "$1" = status ]; then exit 23; fi\nexec "$TEST_GIT" "$@"\n')
        wrapper.chmod(0o755)
        before = self.git(self.origin, "rev-parse", "main")
        result = self.update("upload", PATH=str(fake_bin) + os.pathsep + self.env["PATH"],
                             TEST_GIT=shutil.which("git"))
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(self.git(self.origin, "rev-parse", "main"), before)

    def test_nested_directory_cannot_update_parent(self):
        self.git(self.root, "clone", "-q", str(self.origin), str(self.home))
        self.skills.mkdir()
        (self.skills / "local").touch()
        (self.home / "outside").touch()
        self.git(self.home, "add", "outside")
        before = self.git(self.home, "rev-parse", "HEAD")
        staged = self.git(self.home, "diff", "--cached")
        status = self.invoke("status_codex_skills")
        self.assertNotEqual(status.returncode, 0)
        self.assertNotIn("outside", status.stdout)
        for message in ("", "publish skills"):
            with self.subTest(message=message):
                self.assertNotEqual(self.update(message).returncode, 0)
                self.assertEqual(self.git(self.home, "rev-parse", "HEAD"), before)
                self.assertEqual(self.git(self.origin, "rev-parse", "main"), before)
                self.assertEqual(self.git(self.home, "diff", "--cached"), staged)
                self.assertFalse((self.skills / ".git").exists())

    def test_aliases_to_the_parent_checkout_cannot_publish(self):
        self.git(self.root, "clone", "-q", str(self.origin), str(self.home))
        (self.home / "outside").touch()
        self.git(self.home, "add", "outside")
        before = self.git(self.home, "rev-parse", "HEAD")
        staged = self.git(self.home, "diff", "--cached")
        for alias in ("gitfile", "gitdir symlink", "skills symlink"):
            with self.subTest(alias=alias):
                if alias == "skills symlink":
                    self.skills.symlink_to(".", target_is_directory=True)
                else:
                    self.skills.mkdir()
                    if alias == "gitfile":
                        (self.skills / ".git").write_text("gitdir: ../.git\n")
                    else:
                        (self.skills / ".git").symlink_to("../.git", target_is_directory=True)
                try:
                    self.assertNotEqual(self.invoke("status_codex_skills").returncode, 0)
                    result = self.update("publish skills")
                    self.assertNotEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(self.git(self.home, "rev-parse", "HEAD"), before)
                    self.assertEqual(self.git(self.origin, "rev-parse", "main"), before)
                    self.assertEqual(self.git(self.home, "diff", "--cached"), staged)
                finally:
                    if self.skills.is_symlink():
                        self.skills.unlink()
                    else:
                        (self.skills / ".git").unlink()
                        self.skills.rmdir()

    def test_skills_link_cannot_publish_an_ancestor_of_codex_home(self):
        self.check_ancestor_link()

    def test_ancestor_check_resolves_links_after_home_creation(self):
        self.check_ancestor_link(missing_parent=True)

    def check_ancestor_link(self, missing_parent=False):
        parent = self.root / "account"
        self.git(self.root, "clone", "-q", str(self.origin), str(parent))
        self.home = parent / "config" / "codex"
        self.home.mkdir(parents=True)
        (self.home / "skills").symlink_to("../..", target_is_directory=True)
        if missing_parent:
            (self.root / "alias").symlink_to(self.home, target_is_directory=True)
            self.home = self.root / "missing" / ".." / "alias"
        (parent / "outside").write_text("not a skill")
        self.git(parent, "add", "outside")
        before = self.git(parent, "rev-parse", "HEAD")
        staged = self.git(parent, "diff", "--cached")
        status = self.invoke("status_codex_skills")
        upload = self.update("publish skills")
        self.assertEqual(self.git(self.origin, "rev-parse", "main"), before)
        self.assertEqual(self.git(parent, "rev-parse", "HEAD"), before)
        self.assertEqual(self.git(parent, "diff", "--cached"), staged)
        self.assertNotEqual(status.returncode, 0)
        self.assertNotEqual(upload.returncode, 0)
        self.assertFalse((self.root / ".account-update.lock").exists())

    def test_bootstrap_compares_binary_files_in_bulk_before_installation(self):
        self.skills.mkdir(parents=True)
        names = [f"item {i:03}" for i in range(100)] + ["new\nline", "trailing\r"]
        for name in names:
            for root in (self.source, self.skills):
                (root / name).write_bytes(b"same\0binary")
        self.git(self.source, "add", ".")
        self.git(self.source, "commit", "-qm", "binary fixtures")
        self.git(self.source, "push", "-q", str(self.origin), "main")
        fake_bin = self.root / "bin"
        fake_bin.mkdir()
        calls = self.root / "calls"
        wrapper = fake_bin / "cmp"
        wrapper.write_text('#!/bin/sh\necho cmp >> "$CALLS"\nexec "$REAL_CMP" "$@"\n')
        wrapper.chmod(0o755)
        env = dict(PATH=str(fake_bin) + os.pathsep + self.env["PATH"],
                   CALLS=str(calls), REAL_CMP=shutil.which("cmp"))
        late = self.skills / "item 099"
        late.write_bytes(b"same\0change")
        result = self.update(**env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(late.name, result.stderr)
        self.assertFalse((self.skills / "a-missing").exists())
        self.assertFalse((self.skills / ".git").exists())
        late.write_bytes(b"same\0binary")
        retry = self.update(**env)
        self.assertEqual(retry.returncode, 0, retry.stderr)
        self.assertTrue((self.skills / "a-missing").is_file())
        self.assertLess(len(calls.read_text().splitlines()) if calls.exists() else 0, 10)

    def test_bootstrap_compares_symlinks_without_readlink(self):
        self.skills.mkdir(parents=True)
        pointer = self.skills / "pointer"
        pointer.symlink_to("same\n")
        wrapper = self.root / "readlink"
        wrapper.write_text('#!/bin/sh\ntouch "$TRACE"\nexit 1\n')
        wrapper.chmod(0o755)
        trace = self.root / "calls"
        env = dict(PATH=str(self.root) + os.pathsep + self.env["PATH"], TRACE=str(trace))
        result = self.update(**env)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("pointer", result.stderr)
        self.assertFalse((self.skills / ".git").exists())
        pointer.unlink()
        pointer.symlink_to("same")
        self.assertEqual(self.update(**env).returncode, 0)
        self.assertFalse(trace.exists())

    def test_bootstrap_reports_conflicts_before_installing_anything(self):
        self.skills.mkdir(parents=True)
        (self.skills / "same").write_text("local edit\n")
        (self.skills / "pointer").symlink_to("other")
        (self.skills / "nested").symlink_to(self.root, target_is_directory=True)
        result = self.update()
        self.assertNotEqual(result.returncode, 0, result.stdout)
        for path in ("same", "pointer", "nested"):
            self.assertIn(path, result.stderr)
        self.assertEqual((self.skills / "same").read_text(), "local edit\n")
        self.assertEqual(os.readlink(self.skills / "pointer"), "other")
        self.assertEqual(os.readlink(self.skills / "nested"), str(self.root))
        self.assertFalse((self.root / "skill").exists())
        self.assertFalse((self.skills / "a-missing").exists())
        self.assertFalse((self.skills / ".git").exists())

    def test_compatible_bootstrap_preserves_local_files_and_can_publish(self):
        self.skills.mkdir(parents=True)
        (self.skills / "same").write_text("shared\n")
        (self.skills / "pointer").symlink_to("same")
        (self.skills / "local").write_text("keep\n")
        result = self.update(GIT_CONFIG=os.devnull)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.skills / "a-missing").read_text(), "from upstream\n")
        self.assertEqual((self.skills / "nested/skill").read_text(), "upstream skill\n")
        self.assertEqual(self.git(self.skills, "status", "--porcelain"), b"?? local\n")
        result = self.update("publish skills")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git(self.origin, "show", "main:local"), b"keep\n")

    def test_bootstrap_detects_a_conflicting_executable_bit(self):
        (self.source / "same").chmod(0o755)
        self.git(self.source, "commit", "-qam", "make same executable")
        self.git(self.source, "push", str(self.origin), "main")
        self.skills.mkdir(parents=True)
        local_file = self.skills / "same"
        local_file.write_text("shared\n")
        local_file.chmod(0o644)

        result = self.update()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("same", result.stderr)
        self.assertEqual(local_file.stat().st_mode & 0o777, 0o644)
        self.assertFalse((self.skills / ".git").exists())

    def test_checkout_failure_preserves_local_files_and_allows_retry(self):
        self.skills.mkdir(parents=True)
        (self.skills / "local").write_text("keep\n")
        fake_bin = self.root / "bin"
        fake_bin.mkdir()
        wrapper = fake_bin / "git"
        wrapper.write_text(
            '#!/bin/sh\ncase "$1" in checkout|checkout-index) echo "checkout failed" >&2; '
            'exit 42;; esac\nexec "$TEST_GIT" "$@"\n')
        wrapper.chmod(0o755)
        result = self.update(PATH=str(fake_bin) + os.pathsep + self.env["PATH"],
                             TEST_GIT=shutil.which("git"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("checkout failed", result.stderr)
        self.assertEqual((self.skills / "local").read_text(), "keep\n")
        self.assertFalse((self.skills / ".git").exists())
        result = self.update()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git(self.skills, "status", "--porcelain"), b"?? local\n")

    def test_linked_worktree_ignores_foreign_git_paths_and_keeps_transport_config(self):
        self.home.mkdir()
        self.git(self.source, "worktree", "add", "-q", "-b", "skills", str(self.skills))
        self.git(self.skills, "remote", "add", "origin", REMOTE)
        self.git(self.skills, "config", "branch.skills.remote", "origin")
        self.git(self.skills, "config", "branch.skills.merge", "refs/heads/main")
        (self.skills / "changed").write_text("skills edit")
        result = self.update(GIT_DIR=str(self.source / ".git"), GIT_WORK_TREE=str(self.source),
                             GIT_INDEX_FILE=str(self.source / ".git/index"),
                             GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_COUNT="1",
                             GIT_CONFIG_KEY_0="url." + self.origin.as_uri() + ".insteadOf",
                             GIT_CONFIG_VALUE_0=REMOTE)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git(self.skills, "status", "--porcelain"), b"?? changed\n")

    def test_bootstrap_staging_is_outside_the_skills_worktree(self):
        self.skills.mkdir(parents=True)
        fake_bin = self.root / "bin"
        fake_bin.mkdir()
        wrapper = fake_bin / "git"
        wrapper.write_text(
            '#!/bin/sh\nif [ "$1" = checkout-index ]; then\n'
            '  case "$PWD" in "$CODEX_HOME"/skills/*) exit 42;; esac\n'
            'fi\nexec "$TEST_GIT" "$@"\n')
        wrapper.chmod(0o755)
        result = self.update(PATH=str(fake_bin) + os.pathsep + self.env["PATH"],
                             TEST_GIT=shutil.which("git"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.skills / ".git").is_dir())

    def test_gitfile_must_belong_to_the_selected_worktree(self):
        self.home.mkdir()
        other = self.root / "other"
        self.git(self.source, "worktree", "add", "-q", "-b", "skills", str(self.skills))
        self.git(self.source, "worktree", "add", "-q", "-b", "other", str(other))
        (self.skills / ".git").write_text((other / ".git").read_text())
        (self.skills / "local").write_text("local skill\n")
        original = self.git(other, "rev-parse", "HEAD")

        self.assertNotEqual(self.invoke("status_codex_skills").returncode, 0)
        self.assertNotEqual(self.update("publish skills").returncode, 0)
        self.assertEqual(self.git(other, "rev-parse", "HEAD"), original)

    def test_absent_directory_is_cloned(self):
        result = self.update(GIT_TRACE="1")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("built-in: git pull", result.stderr)
        self.assertEqual(self.git(self.skills, "rev-parse", "--show-toplevel").decode().strip(),
                         str(self.skills.resolve()))
        (self.source / "same").write_text("remote edit")
        self.git(self.source, "commit", "-qam", "remote edit")
        self.git(self.source, "push", "-q", str(self.origin), "main")
        self.assertEqual(self.update().returncode, 0)
        self.assertEqual((self.skills / "same").read_text(), "remote edit")


if __name__ == "__main__":
    unittest.main()
