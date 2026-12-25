import unittest

from support import REPO_ROOT


SKILL_PATH = REPO_ROOT / "ai/common/skills/prompt-self-improvement/SKILL.md"


class ApprovedOipIsolationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.content = " ".join(SKILL_PATH.read_text(encoding="utf-8").split())

    def test_approved_proposals_never_modify_the_source_worktree(self):
        for required in (
            "### Apply approved proposals in isolation",
            "require its source worktree to be clean with an attached branch",
            "Never edit that source worktree directly",
            "When `$worktree-task` is available",
            "run the complete isolated workflow in a newly created branch and worktree",
            "Do not reuse a removed task worktree, deleted branch, or an unrelated existing worktree",
            "retain the workflow's commit, merge, cleanup, and push confirmations",
            "When `$worktree-task` is unavailable, use another already-validated isolated worktree workflow",
            "stop without editing SettingFiles",
            "Never fall back to changing the source worktree directly",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.content)

    def test_workflow_designs_discovery_and_progressive_disclosure(self):
        for required in (
            "Design skill discovery deliberately",
            "one intended request and one plausibly confusable request",
            "Use progressive disclosure",
            "completion criteria, authorization boundaries, failure behavior, and cross-phase state",
            "Do not split a short, cohesive skill merely to reduce its line count",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.content)

    def test_proposal_and_approval_question_name_target_repositories(self):
        presentation = self.content.split("### Presentation", 1)[1].split("### Apply", 1)[0]
        approval = self.content.split("## Presenting proposals for approval", 1)[1]
        self.assertIn("Group the repository-root-relative paths under each target repository name", presentation)
        for required in (
            "name each target repository and state which files change and how",
            "Use the same repository names in the plain-text confirmation question",
        ):
            with self.subTest(required=required):
                self.assertIn(required, approval)


if __name__ == "__main__":
    unittest.main()
