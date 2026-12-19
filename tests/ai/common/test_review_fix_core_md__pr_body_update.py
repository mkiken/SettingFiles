import unittest

from support import REPO_ROOT


CORE_PATH = REPO_ROOT / "ai/common/review_fix_core.md"


class ReviewFixPrBodyUpdateTest(unittest.TestCase):
    def test_selected_notes_reach_every_fix_flow(self):
        content = CORE_PATH.read_text(encoding="utf-8")
        for required in (
            "including with explicit ids",
            "regardless of the saved decision",
            "show how it is addressed in the initial listing",
            "Apply it in Inline Flow and PR Body Fix Flow",
            "include it by item id in the group's designer `<CONSTRAINTS>`",
        ):
            with self.subTest(required=required):
                self.assertIn(required, content)

    def test_finish_offers_full_pr_body_flow_only_after_a_push(self):
        content = " ".join(CORE_PATH.read_text(encoding="utf-8").split())
        for required in (
            "#### PR body update",
            "at least one group's `merge_action` is `commit_merge_push` and its push succeeded",
            "In Inline Flow, evaluate it only if the session's post-implementation workflow then pushes successfully.",
            "`PR bodyを更新する` / `更新しない`",
            "read <PR_BODY_DOCS> (adapter-defined)",
            "Confirmation Flow in full",
            "`--color=always` colored diff",
            "`### 変更点の概要`",
            "Never ask to apply a body from a summary alone.",
        ):
            with self.subTest(required=required):
                self.assertIn(required, content)

    def test_pr_body_only_findings_use_a_verified_fix_flow(self):
        text = CORE_PATH.read_text(encoding="utf-8")
        routing = text.split("## Grouping and Mode Selection", 1)[1].split("## Consideration results", 1)[0]
        flow = text.split("## PR Body Fix Flow", 1)[1].split("## fix_state.json", 1)[0]
        self.assertIn("if every selected finding explicitly requests only a PR body correction", routing)
        self.assertIn("Otherwise: 1 group → Inline Flow; 2+ groups → Subagent Flow.", routing)
        self.assertIn("the grouping is informational and needs no approval", routing)
        self.assertNotIn("confirm the items and grouping", routing)
        for required in (
            "explicit approval before applying",
            "independent of the code worktree, commit, and push workflow",
            "If the PR head or body changes after drafting",
            "show the revised draft and diff for approval before applying",
            "Mark an item `fixed` only after re-fetching the PR body and verifying the approved correction",
            "unverified items as `skipped` with the reason",
        ):
            with self.subTest(required=required):
                self.assertIn(required, flow)

    def test_offer_requires_a_verified_reviewer_relevant_candidate(self):
        content = " ".join(CORE_PATH.read_text(encoding="utf-8").split())
        for required in (
            "materially help the reviewer assess",
            "purpose, behavior, scope, risk, or how to reproduce or verify",
            "Omit incidental formatting, behavior-preserving lint fixes, test-count-only changes",
            "if it changes behavior or materially changes what reviewers can verify",
            "Include only the reviewer-relevant changes when mixed with incidental edits",
            "If fetching the body or diff fails, retry the failed fetch once.",
            "report the reason and skip the offer if the assessment still cannot be made",
            "Skip the offer and record the PR body as skipped if no candidates remain",
        ):
            with self.subTest(required=required):
                self.assertIn(required, content)
        self.assertLess(content.index("Before asking, resolve"), content.index("Skip the offer"))
        self.assertLess(content.index("Skip the offer"), content.index("Otherwise ask once"))

    def test_offer_lists_worthwhile_updates_before_the_question(self):
        content = " ".join(CORE_PATH.read_text(encoding="utf-8").split())
        for required in (
            "### PR bodyへの反映候補",
            "what to add or correct and why it matters for review",
            "Limit the draft to the proposed candidates",
        ):
            with self.subTest(required=required):
                self.assertIn(required, content)
        self.assertLess(content.index("Skip the offer"), content.index("### PR bodyへの反映候補"))
        self.assertLess(
            content.index("### PR bodyへの反映候補"),
            content.index("今回の変更に合わせてPR bodyを更新しますか？"),
        )

    def test_platform_adapters_define_pr_body_docs(self):
        adapters = {
            "ai/claude/skills/review-fix/SKILL.md": (
                "~/.claude/common/pr_body_core.md",
                "~/.claude/common/pr_body_format.md",
            ),
            "ai/codex/skills/review-fix/skill_head.md": (
                "~/.codex/skills/pr-body/SKILL.md",
            ),
        }
        for path, docs in adapters.items():
            text = (REPO_ROOT / path).read_text(encoding="utf-8")
            for doc in ("<PR_BODY_DOCS>", "PR body update confirmation", *docs):
                with self.subTest(path=path, doc=doc):
                    self.assertIn(doc, text)


if __name__ == "__main__":
    unittest.main()
