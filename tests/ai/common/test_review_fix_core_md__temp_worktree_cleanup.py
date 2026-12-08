import unittest

from support import REPO_ROOT

CHECK = "ai_review_finish.py check <RUN_DIR>"
CLEANUP = "ai_review_finish.py cleanup <RUN_DIR>"
CONFIRM = "`一時worktreeとレポートサーバーを削除する` / `残す`"


def squash(path):
    return " ".join((REPO_ROOT / path).read_text(encoding="utf-8").split())


class TempWorktreeCleanupTest(unittest.TestCase):
    def test_fix_and_post_cores_check_then_confirm_before_cleanup(self):
        for path in ("ai/common/review_fix_core.md", "ai/common/review_post_core.md"):
            text = squash(path)
            with self.subTest(path=path):
                self.assertIn("## Temp worktree cleanup", text)
                for required in (CHECK, CLEANUP, CONFIRM, "review-cleanup <RUN_DIR>", "worktree basename and absolute path", "unreadable or empty"):
                    self.assertIn(required, text)
                # 確認前に削除コマンドを実行しない: checkが先、cleanupは承認後
                self.assertLess(text.index(CHECK), text.index(CONFIRM))
                self.assertLess(text.index(CONFIRM), text.index(CLEANUP))
                self.assertIn("Skip this step when review-consider drives this skill", text)

    def test_fix_finish_routes_reach_cleanup(self):
        text = squash("ai/common/review_fix_core.md")
        self.assertIn("Summarize each outcome with the PR link, then run **Temp worktree cleanup**", text)
        self.assertIn("After this finish and any PR body update, run **Temp worktree cleanup**", text)

    def test_consider_owns_the_cleanup_when_it_drives_fix_and_post(self):
        self.assertIn("review-fix's **Temp worktree cleanup** once", squash("ai/common/shared_skills/review-consider/SKILL.md"))
        self.assertIn("**Temp worktree cleanup**", squash("ai/common/review_fix_core.md").split("## Incremental considered fixes", 1)[1].split("## Item Selection", 1)[0])

    def test_generated_skills_carry_the_cleanup_and_claude_allows_the_script(self):
        # Claudeは実行時に共有coreを読み込むため、生成物を持つのはCodexだけ
        for skill in ("review-fix", "review-post"):
            path = f"ai/codex/skills/{skill}/SKILL.md"
            self.assertIn(CHECK, squash(path), path)
        for skill in ("review-fix", "review-post"):
            head = squash(f"ai/claude/skills/{skill}/SKILL.md").split("---", 2)[1]
            self.assertIn("Bash(python3 ~/.config/ai-pr/bin/ai_review_finish.py:*)", head)


if __name__ == "__main__":
    unittest.main()
