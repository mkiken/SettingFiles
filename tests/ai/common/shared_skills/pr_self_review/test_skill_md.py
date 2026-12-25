import unittest
from pathlib import Path

from support import REPO_ROOT

SKILL = REPO_ROOT / "ai/common/shared_skills/pr-self-review"


class SelfReviewContractTest(unittest.TestCase):
    def test_shared_deployment(self):
        for platform in ("claude", "codex"):
            link = REPO_ROOT / f"ai/{platform}/skills/pr-self-review"
            self.assertTrue(link.is_symlink())
            self.assertEqual(link.resolve(), SKILL.resolve())
        # Only the approved Claude/Codex integrations support this editing flow.
        self.assertFalse((REPO_ROOT / "ai/gemini/skills/pr-self-review").exists())

    def test_approval_and_completion_boundaries(self):
        text = (SKILL / "SKILL.md").read_text()
        for contract in (
            "HEAD matching headRefOid", "including untracked files",
            "For EVERY behavior change", "BEFORE editing",
            "If behavior preservation is uncertain",
            "Never mark a failed or unverified repair complete",
            "## Confirm commit and push", "Post-Implementation Workflow",
            "Never skip it as \"review-only work\"",
            "without the user's choice",
        ):
            self.assertIn(contract, text)

    def test_existing_comments_precede_review_and_require_published_repairs(self):
        text = " ".join((SKILL / "SKILL.md").read_text().split())
        for contract in (
            "pr-comment-implement-batch-self", "before reviewing",
            "If there are no eligible items", "Report skipped and unresolved items",
            "uncommitted or not pushed to the PR", "re-run Establish the target",
            "compare the source SHA with this refreshed head",
        ):
            self.assertIn(contract, text)

    def test_repair_approval_is_detailed_and_serial(self):
        text = (SKILL / "SKILL.md").read_text()
        repair = " ".join(text.split("## Repair findings", 1)[1]
                          .split("## Confirm commit and push", 1)[0].split())
        for contract in (
            "present and confirm one item at a time",
            "repository-relative file:line and evidence",
            "affected callers and data",
            "planned test conditions and expected results",
            "The recommended option for this item, following the shared Analytical Judgments guidance",
            "wait for the decision before moving to the next item",
            "承認 / HTML に残す / 対応しない",
            "leave that finding unedited for the review handoff",
            "On 対応しない, leave the code unedited, exclude the finding from the handoff",
            "Any other deferred or rejected repair remains a finding",
            "CI repairs, use the same one-item flow",
        ):
            self.assertIn(contract, repair)

    def test_item_confirmations_show_recounted_progress(self):
        text = (SKILL / "SKILL.md").read_text()
        repair = " ".join(text.split("## Repair findings", 1)[1]
                          .split("## Confirm commit and push", 1)[0].split())
        for contract in (
            "Before the first question, classify every finding",
            "Begin the `question` text of every item confirmation",
            "`【進捗】判断 2/5（今回: 項目3）`",
            "Recount from the item list each time; never increment from memory",
            "excluding automatic repairs",
            "plus one (the first question shows 1, the last equals the denominator)",
            "keeps its number",
            "Count CI repairs and review findings separately",
        ):
            self.assertIn(contract, repair)

    def test_ci_repairs_precede_review_and_require_published_passing_checks(self):
        text = " ".join((SKILL / "SKILL.md").read_text().split())
        for contract in (
            "After existing comments and target refresh", "recorded head",
            "If no checks have failed, continue to review",
            'approval and verification rules in "Repair findings"',
            "If the repairs are not committed and pushed, stop",
            "Wait for checks corresponding to the repaired failures",
            "proceed only when they pass", "compare its source SHA against this new head",
        ):
            self.assertIn(contract, text)
        self.assertLess(text.index("## Fix failing CI before review"),
                        text.index("## Findings from a multi-AI run"))

    def test_existing_report_workflow_is_reused(self):
        text = (SKILL / "SKILL.md").read_text()
        for contract in (
            "pr_review_finding_format.md", "ai_review_run_dir.sh <PR_NUMBER>",
            "Invoke the existing `review-merge` skill",
            "review-consider, review-fix and review-post",
            "Write the no-findings", "Do not include",
        ):
            self.assertIn(contract, text)
        # State and HTML lifecycle stay owned by review-merge and its consumers.
        self.assertNotIn("schema_version:", text)

    def test_multi_ai_run_mode_contract(self):
        text = " ".join((SKILL / "SKILL.md").read_text().split())
        for contract in (
            "--from-run <RUN_DIR>", "<RUN_DIR>/self_fix",
            "only completed repairs and findings the user answered 対応しない leave the remaining set",
            "omit findings answered 対応しない from every AI's file",
            "--from-run <RUN_DIR>`; it validates ownership",
            "record moves to the new run",
        ):
            self.assertIn(contract, text)

    def test_resuming_after_head_update_requires_verified_fast_forward(self):
        text = " ".join((SKILL / "SKILL.md").read_text().split())
        for contract in (
            "belongs to the current repository and PR", "refs/pull/<PR_NUMBER>/head",
            "FETCH_HEAD", "git merge --ff-only", "local HEAD is an ancestor",
            "re-check that the branch, local HEAD and clean status",
        ):
            self.assertIn(contract, text)

    def test_updated_head_findings_are_reverified_and_reanchored(self):
        text = " ".join((SKILL / "SKILL.md").read_text().split())
        for contract in (
            "If the SHA matches", "If the SHA differs",
            "re-verify every imported finding", "report resolved findings with evidence",
            "report unverifiable findings in the conversation",
            "map each remaining finding to the verified path and lines",
        ):
            self.assertIn(contract, text)

    def test_completion_is_recorded_only_after_successful_handoff(self):
        text = " ".join((SKILL / "SKILL.md").read_text().split())
        self.assertGreater(text.index("--mark-self-reviewed"),
                           text.index("Invoke the existing `review-merge` skill"))
        for contract in (
            "Only after `review-merge` succeeds", "even when no issue was found",
            "<RUN_DIR>/self_variant", "actually reviewed, not a newer head",
            "Never record a stopped or failed run",
        ):
            self.assertIn(contract, text)
