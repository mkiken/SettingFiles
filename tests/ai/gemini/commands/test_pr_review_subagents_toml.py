import unittest

from support import REPO_ROOT

PR_REVIEW_SUBAGENTS_TOML = REPO_ROOT / "ai/gemini/commands/pr-review-subagents.toml"


class PrReviewSubagentsTomlFailsafeMarkerTest(unittest.TestCase):
    """gm-pr-review-subagentがGEMINI.mdのSlash Command Failsafe用に起動文字列へ
    付け足す括弧マーカーは、スラッシュコマンド展開が成功した場合はレビュー指示として
    誤解釈されず捨てられる必要がある。その破棄指示と、既存の出力契約が残ることを
    ピン留めする。
    """

    @classmethod
    def setUpClass(cls):
        cls.pr_review_subagents = PR_REVIEW_SUBAGENTS_TOML.read_text(encoding="utf-8")

    def test_discards_failsafe_parenthetical(self):
        self.assertIn(
            "discard that parenthesized portion entirely",
            self.pr_review_subagents,
        )

    def test_still_uses_args_placeholder(self):
        self.assertIn("{{args}}", self.pr_review_subagents)

    def test_delegates_output_to_the_shared_rules(self):
        self.assertIn(
            "Follow the shared Result File Output rules for the destination, authorization, and saved markdown.",
            self.pr_review_subagents,
        )


class PrReviewSubagentsTomlIncrementalTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pr_review_subagents = PR_REVIEW_SUBAGENTS_TOML.read_text(encoding="utf-8")

    def test_fetches_previous_review_commit_in_first_commands(self):
        first_commands = self.pr_review_subagents.split("Run with `run_shell_command`:", 1)[-1].split("```", 2)[1]
        self.assertIn("pulls/<PR_NUMBER>/reviews", first_commands)
        self.assertIn(".user.login", first_commands)

    def test_incremental_check_precedes_launch_agents(self):
        check_pos = self.pr_review_subagents.find("### Incremental Re-review Check")
        launch_pos = self.pr_review_subagents.find("## Launch Agents")
        self.assertGreater(check_pos, -1, "Incremental check heading must exist")
        self.assertGreater(launch_pos, -1, "Launch Agents heading must exist")
        self.assertLess(check_pos, launch_pos, "Incremental check must come BEFORE Launch Agents")

    def test_incremental_review_is_automatic_and_reported(self):
        self.assertNotIn("ask_user", self.pr_review_subagents)
        self.assertNotIn("PR全体", self.pr_review_subagents)
        self.assertIn("do NOT ask the user", self.pr_review_subagents)
        self.assertIn("explicitly requests a whole-PR review", self.pr_review_subagents)
        self.assertIn("end the final response by telling the user", self.pr_review_subagents)

    def test_defines_ancestry_checks_before_incremental_review(self):
        self.assertIn("git merge-base --is-ancestor", self.pr_review_subagents)
        self.assertIn("compare/<PREV_OID>...<headRefOid>", self.pr_review_subagents)

    def test_has_no_command_substitution_and_forbids_generalist_fallback(self):
        self.assertNotIn("$(", self.pr_review_subagents)
        self.assertIn("do NOT fall back to **generalist**", self.pr_review_subagents)


if __name__ == "__main__":
    unittest.main()
