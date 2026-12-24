import re
import unittest

from support import REPO_ROOT

SKILL = REPO_ROOT / "ai/common/shared_skills/pr-comment-implement-batch"
ANALYSIS = REPO_ROOT / "ai/common/pr_comment_implement/analysis-design.md"
FINALIZATION = REPO_ROOT / "ai/common/pr_comment_implement/finalization.md"


class PrCommentImplementBatchContractTest(unittest.TestCase):
    def test_shared_deployment(self):
        for platform in ("claude", "codex"):
            link = REPO_ROOT / f"ai/{platform}/skills/pr-comment-implement-batch"
            self.assertTrue(link.is_symlink())
            self.assertEqual(link.resolve(), SKILL.resolve())
        self.assertFalse((REPO_ROOT / "ai/gemini/skills/pr-comment-implement-batch").exists())

    def test_frontmatter_is_name_and_description_only(self):
        frontmatter = (SKILL / "SKILL.md").read_text().split("---", 2)[1]
        keys = re.findall(r"(?m)^([a-z-]+):", frontmatter)
        self.assertEqual(keys, ["name", "description"])

    def test_workflow_contracts(self):
        text = (SKILL / "SKILL.md").read_text()
        for contract in (
            "isResolved", "reviewThreads", "Skip selection", "/replies",
            "resolveReviewThread",
            "Inline", "read-only subagent", "Never force-push",
            "analysis-design.md", "Offer a PR body update",
        ):
            self.assertIn(contract, text)

    def test_review_bodies_and_issue_comments_are_handled(self):
        text = " ".join((SKILL / "SKILL.md").read_text().split())
        for contract in (
            "reviews(first:100)", "removing HTML comments",
            "issues/{n}/comments --paginate", "Keep only ROLE `other`",
            "already-replied-by-me", "contains the item's `html_url`",
            "[thread|review-body|issue-comment]",
            "standalone reply reference header", "pr_comment_implement/finalization.md",
            "not applicable",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)
        self.assertNotIn("out of scope", text)

    def test_bot_review_body_without_finding_is_dropped(self):
        text = " ".join((SKILL / "SKILL.md").read_text().split())
        for contract in (
            "carries no finding of its own", "Keep it when unsure",
            "除外: bot通知本文",
        ):
            with self.subTest(contract=contract):
                self.assertIn(contract, text)

    def test_link_existing_comments_at_each_decision_point(self):
        text = " ".join((SKILL / "SKILL.md").read_text().split())
        self.assertIn("[summary](<comment-url>)", text)
        self.assertIn("its proposed response or decision prompt", text)
        self.assertIn("the root comment's `url`", text)
        self.assertIn("the review's `url`", text)
        self.assertIn("`html_url` for an issue comment", text)
        self.assertIn("If the direct link is unavailable, say so", text)

    def test_confirmation_restates_original_comment(self):
        text = (SKILL / "SKILL.md").read_text()
        skip = " ".join(text.split("## Skip selection\n", 1)[1].split("## Choose flow", 1)[0].split())
        self.assertIn("plain Japanese what the comment claims", skip)
        loop = " ".join(text.split("## Per-item loop\n", 1)[1].split("## Finalize", 1)[0].split())
        for rule in ("restate the original comment", "plain Japanese", "not assuming the user read the comment"):
            with self.subTest(rule=rule):
                self.assertIn(rule, loop)

    def test_item_confirmations_show_recounted_progress(self):
        text = (SKILL / "SKILL.md").read_text()
        loop = " ".join(text.split("## Per-item loop", 1)[1].split("\n## ", 1)[0].split())
        for contract in (
            "Begin the `question` text of every item confirmation",
            "`【進捗】判断 2/5（今回: 項目3）`",
            "Recount from the item list each time; never increment from memory",
            "The denominator is all unskipped items",
            "plus one (the first question shows 1, the last equals the denominator)",
            "keeps its number",
        ):
            self.assertIn(contract, loop)

    def test_referenced_sections_still_exist(self):
        self.assertIn("Decide whether the comment should be acted on", ANALYSIS.read_text())
        finalization = FINALIZATION.read_text()
        self.assertIn("Offer a PR body update", finalization)
        self.assertIn("> 返信対象: [{one-line paraphrase}]({REPLY_REF_URL})", finalization)
        self.assertIn("`REPLY_PATH=standalone`", finalization)

    def test_finalize_previews_resolve_candidates_before_asking(self):
        finalize = (SKILL / "SKILL.md").read_text().split("## Finalize\n", 1)[1]
        confirmation, actions = finalize.split("- Push:", 1)
        confirmation = " ".join(confirmation.split())
        eligibility = (
            "From unskipped items, take unresolved review threads with ROLE bot or self "
            "and a planned reply"
        )
        preview = "show the candidate count and each candidate's item number and linked summary"
        self.assertIn(eligibility, confirmation)
        self.assertIn(preview, confirmation)
        self.assertLess(confirmation.index(preview), confirmation.index("Ask once"))
        self.assertIn(
            "With candidates, offer push + reply + resolve / push + reply only / nothing.",
            confirmation,
        )
        # An empty candidate list has no resolve action to authorize.
        self.assertIn(
            "With zero candidates, offer only push + reply / nothing.",
            confirmation,
        )
        self.assertIn(
            "If the user chose resolve, resolve only listed bot/self threads whose reply succeeded",
            " ".join(actions.split()),
        )


if __name__ == "__main__":
    unittest.main()
