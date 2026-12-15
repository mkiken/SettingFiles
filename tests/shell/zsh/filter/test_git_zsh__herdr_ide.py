import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO_ROOT, sanitized_env


class HerdrIdeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        self.repo = self.root / "repo with space"
        self.worktree = self.root / "worktree with space"
        self.other = self.root / "other clone"
        self.app = self.root / "Applications" / "IDE with space.app"
        self.app.mkdir(parents=True)
        self.env = sanitized_env(HOME=str(self.root), GIT_CONFIG_NOSYSTEM="1")
        self.git("init", str(self.repo))
        self.git("-C", str(self.repo), "-c", "user.name=test", "-c", "user.email=test@example.invalid", "commit", "--allow-empty", "-m", "init")
        self.git("-C", str(self.repo), "worktree", "add", "-b", "test-wt", str(self.worktree))
        self.git("clone", str(self.repo), str(self.other))

    def tearDown(self):
        self.tmp.cleanup()

    def git(self, *args, check=True):
        return subprocess.run(["git", *args], env=self.env, capture_output=True, text=True, check=check)

    def run_picker(self, worktree, **overrides):
        env = dict(self.env, TEST_WORKTREE=str(worktree), TEST_APP=str(self.app), TEST_ROOT=str(self.root), **overrides)
        script = r'''
source "$1"
EXIT_CODE_SIGINT=130
_filter_zoxide_git_worktree_path() { [[ "$TEST_REPO_CANCEL" == 1 ]] && return 130; print -r -- "$TEST_WORKTREE"; }
find() { [[ "$TEST_NO_APPS" == 1 ]] || print -r -- "$TEST_APP"; }
filter() { print -r -- called >> "$TEST_ROOT/picker"; [[ "$TEST_CANCEL" == 1 ]] && return 130; print -r -- "$TEST_APP"; }
open() { printf '%s\n' "$@" >> "$TEST_ROOT/open"; [[ "$TEST_OPEN_FAIL" != 1 ]]; }
git() {
  if [[ "$TEST_SAVE_FAIL" == 1 && "$3 $4 $5" == 'config --local settingfiles.ide-app' ]]; then return 2; fi
  command git "$@"
}
_herdr_open_worktree_ide
'''
        return subprocess.run(["zsh", "-c", script, "zsh", str(REPO_ROOT / "shell/zsh/filter/git.zsh")], env=env, capture_output=True, text=True)

    def test_first_selection_shared_with_worktree_and_separate_clone(self):
        self.assertEqual(self.run_picker(self.repo).returncode, 0)
        self.assertEqual(self.git("-C", str(self.worktree), "config", "--local", "--get", "settingfiles.ide-app").stdout.strip(), str(self.app))
        self.assertEqual(self.run_picker(self.worktree).returncode, 0)
        self.assertEqual((self.root / "picker").read_text().splitlines(), ["called"])
        self.assertEqual((self.root / "open").read_text().splitlines(), ["-a", str(self.app), str(self.repo), "-a", str(self.app), str(self.worktree)])
        self.assertEqual(self.run_picker(self.other).returncode, 0)
        self.assertEqual((self.root / "picker").read_text().splitlines(), ["called", "called"])

    def test_cancellation_and_no_candidates_do_not_launch_or_save(self):
        for options, code in [({"TEST_REPO_CANCEL": "1"}, 130), ({"TEST_CANCEL": "1"}, 130), ({"TEST_NO_APPS": "1"}, 1)]:
            result = self.run_picker(self.repo, **options)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertFalse((self.root / "open").exists())
            self.assertEqual(self.git("-C", str(self.repo), "config", "--local", "--get", "settingfiles.ide-app", check=False).returncode, 1)

    def test_missing_saved_app_prompts_again(self):
        self.git("-C", str(self.repo), "config", "--local", "settingfiles.ide-app", str(self.root / "missing.app"))
        self.assertEqual(self.run_picker(self.repo).returncode, 0)
        self.assertEqual(self.git("-C", str(self.repo), "config", "--local", "--get", "settingfiles.ide-app").stdout.strip(), str(self.app))

    def test_launch_and_save_failures_are_reported(self):
        result = self.run_picker(self.repo, TEST_OPEN_FAIL="1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("起動できません", result.stderr)
        self.assertEqual(self.git("-C", str(self.repo), "config", "--local", "--get", "settingfiles.ide-app", check=False).returncode, 1)
        result = self.run_picker(self.repo, TEST_SAVE_FAIL="1")
        self.assertEqual(result.returncode, 1)
        self.assertIn("保存できません", result.stderr)
        self.assertEqual(self.git("-C", str(self.repo), "config", "--local", "--get", "settingfiles.ide-app", check=False).returncode, 1)
