import unittest

from support import REPO_ROOT

PR_REVIEW_TOML = REPO_ROOT / "ai/gemini/commands/pr-review.toml"


class PrReviewTomlFailsafeMarkerTest(unittest.TestCase):
    """gm-pr-reviewがGEMINI.mdのSlash Command Failsafe用に起動文字列へ付け足す
    括弧マーカーは、スラッシュコマンド展開が成功した場合はレビュー指示として誤解釈
    されず捨てられる必要がある。その破棄指示と、既存の出力契約が残ることをピン留めする。
    """

    @classmethod
    def setUpClass(cls):
        cls.pr_review = PR_REVIEW_TOML.read_text(encoding="utf-8")

    def test_discards_failsafe_parenthetical(self):
        self.assertIn(
            "discard that parenthesized portion entirely",
            self.pr_review,
        )

    def test_still_uses_args_placeholder(self):
        # {{args}} 置換の枠組み自体は変えていないことの確認
        self.assertIn("{{args}}", self.pr_review)

    def test_delegates_output_to_the_shared_rules(self):
        self.assertIn(
            "Follow the shared Result File Output rules for the destination, authorization, and saved markdown.",
            self.pr_review,
        )


class PrReviewTomlIncrementalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pr_review = PR_REVIEW_TOML.read_text(encoding="utf-8")

    def test_fetches_previous_review_commit_in_first_commands(self):
        first_commands = self.pr_review.split("CRITICAL: Run these commands FIRST", 1)[-1].split("```", 2)[1]
        self.assertIn("pulls/<PR_NUMBER>/reviews", first_commands)
        self.assertIn(".user.login", first_commands)

    def test_check_heading_exists(self):
        self.assertIn("### Incremental Re-review Check", self.pr_review)

    def test_incremental_review_is_automatic_and_reported(self):
        self.assertNotIn("ask_user", self.pr_review)
        self.assertNotIn("PR全体", self.pr_review)
        self.assertIn("do NOT ask the user", self.pr_review)
        self.assertIn("explicitly requests a whole-PR review", self.pr_review)
        self.assertIn("end the final response by telling the user", self.pr_review)

    def test_defines_ancestry_checks_before_incremental_review(self):
        self.assertIn("git merge-base --is-ancestor", self.pr_review)
        self.assertIn("compare/<PREV_OID>...<headRefOid>", self.pr_review)

    def test_has_no_command_substitution_and_forbids_generalist_fallback(self):
        self.assertNotIn("$(", self.pr_review)
        self.assertIn("do NOT fall back to **generalist**", self.pr_review)


if __name__ == "__main__":
    unittest.main()
