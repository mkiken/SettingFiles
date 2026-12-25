import re
import unittest

from support import REPO_ROOT

SKILL = REPO_ROOT / "ai/common/shared_skills/pr-comment-implement-batch-self"
BATCH = REPO_ROOT / "ai/common/shared_skills/pr-comment-implement-batch/SKILL.md"
SELF_REVIEW = REPO_ROOT / "ai/common/shared_skills/pr-self-review/SKILL.md"


class PrCommentImplementBatchSelfContractTest(unittest.TestCase):
    def test_shared_deployment(self):
        for platform in ("claude", "codex"):
            link = REPO_ROOT / f"ai/{platform}/skills/pr-comment-implement-batch-self"
            self.assertTrue(link.is_symlink())
            self.assertEqual(link.resolve(), SKILL.resolve())
        self.assertFalse((REPO_ROOT / "ai/gemini/skills/pr-comment-implement-batch-self").exists())

    def test_frontmatter_is_name_and_description_only(self):
        frontmatter = (SKILL / "SKILL.md").read_text().split("---", 2)[1]
        keys = re.findall(r"(?m)^([a-z-]+):", frontmatter)
        self.assertEqual(keys, ["name", "description"])

    def test_workflow_contracts(self):
        text = (SKILL / "SKILL.md").read_text()
        for contract in (
            "../pr-comment-implement-batch/SKILL.md", "../pr-self-review/SKILL.md",
            "Repair findings", "`auto`", "`approval`", "not skip candidates",
            "demote it to `approval`", "commit that thread alone",
            "Never commit unverified work", "never force-push",
            "Finalize confirmation is mandatory",
        ):
            self.assertIn(contract, text)

    def test_progress_counts_only_approval_items(self):
        text = (SKILL / "SKILL.md").read_text()
        loop = " ".join(text.split("5. Per-item loop", 1)[1].split("6. Finalize", 1)[0].split())
        for contract in (
            "progress line counts only unskipped `approval` threads",
            "Add a demoted `auto` thread to the denominator",
        ):
            self.assertIn(contract, loop)

    def test_item_recommendation_leads_with_the_action(self):
        text = (SKILL / "SKILL.md").read_text()
        loop = " ".join(text.split("5. Per-item loop", 1)[1].split("6. Finalize", 1)[0].split())
        self.assertIn("lead the recommendation with the concrete action", loop)
        self.assertIn("Use 承認 / 修正依頼 / スキップ only as choice labels", loop)

    def test_referenced_sections_still_exist(self):
        batch = BATCH.read_text()
        for section in ("Establish the target", "Collect items", "Choose flow",
                        "Analyst brief", "Per-item loop", "Finalize"):
            self.assertIn(f"## {section}", batch)
        self.assertIn("## Repair findings", SELF_REVIEW.read_text())

    def test_handled_replies_are_filtered_before_analysis_and_selection(self):
        steps = (SKILL / "SKILL.md").read_text().split("## Changed flow\n", 1)[1]
        filtering_step = steps.split("\n2. ", 1)[0]
        for contract in (
            "latest reply is by `self` and explicitly confirms completed work",
            "review body or issue comment",
            "original item's URL",
            "numbering, confirmations, reply previews and the final table",
            "stop without asking for confirmation",
        ):
            self.assertIn(contract, " ".join(filtering_step.split()))
        self.assertIn("route uncertain cases to `approval`", " ".join(steps.split()))


if __name__ == "__main__":
    unittest.main()
