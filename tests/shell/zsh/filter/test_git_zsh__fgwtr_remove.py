import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO_ROOT, sanitized_env


class FgwtrTest(unittest.TestCase):
    def test_removes_clean_worktree_keeps_branch_and_dirty_worktree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / 'repo'
            repo.mkdir()
            env = sanitized_env()
            def git(*args):
                return subprocess.run(['git', *args], cwd=repo, env=env, check=True, capture_output=True, text=True)
            git('init')
            git('config', 'user.name', 'Test')
            git('config', 'user.email', 'test@example.com')
            git('commit', '--allow-empty', '-m', 'initial')
            clean, dirty = root / 'clean', root / 'dirty'
            git('worktree', 'add', '-b', 'clean', str(clean))
            git('worktree', 'add', '-b', 'dirty', str(dirty))
            (dirty / 'untracked').write_text('change')
            result = subprocess.run(
                ['zsh', '-fc', 'source "$1"; filter() { command cat; }; confirm() { return 0; }; EXIT_CODE_SIGINT=130; fgwtr',
                 'zsh', str(REPO_ROOT / 'shell/zsh/filter/git.zsh')],
                cwd=repo, env=env, capture_output=True, text=True,
            )
            self.assertNotEqual(result.returncode, 0, result.stderr)
            self.assertFalse(clean.exists())
            self.assertTrue((dirty / 'untracked').exists())
            self.assertEqual(git('branch', '--list', 'clean').stdout.strip(), 'clean')
            self.assertIn(str(dirty), result.stderr)

    def test_cancel_does_not_remove(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / 'repo'
            repo.mkdir()
            env = sanitized_env()
            def git(*args):
                subprocess.run(['git', *args], cwd=repo, env=env, check=True, capture_output=True)
            git('init')
            git('config', 'user.name', 'Test')
            git('config', 'user.email', 'test@example.com')
            git('commit', '--allow-empty', '-m', 'initial')
            linked = Path(tmp) / 'linked'
            git('worktree', 'add', '-b', 'linked', str(linked))
            result = subprocess.run(
                ['zsh', '-fc', 'source "$1"; filter() { command cat; }; confirm() { return 1; }; EXIT_CODE_SIGINT=130; fgwtr',
                 'zsh', str(REPO_ROOT / 'shell/zsh/filter/git.zsh')],
                cwd=repo, env=env, capture_output=True, text=True,
            )
            self.assertEqual(result.returncode, 130)
            self.assertTrue(linked.exists())
