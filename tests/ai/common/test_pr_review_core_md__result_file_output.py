import unittest

from support import REPO_ROOT


PR_REVIEW_CORE = REPO_ROOT / "ai/common/pr_review_core.md"
ORCHESTRATOR_CORE = REPO_ROOT / "ai/common/pr_review_subagents/orchestrator_core.md"


class PrReviewCoreResultFileOutputTest(unittest.TestCase):
    def setUp(self):
        self.core = PR_REVIEW_CORE.read_text(encoding="utf-8")

    def test_external_output_requires_authorization_for_the_resolved_path(self):
        for requirement in (
            "apply the Cross-Repository Work rules before creating its parent or writing the file",
            "The environment value alone does not establish user approval.",
            "exact path named by the user or prior approval of the same resolved file recorded in the current task handoff",
            "show the resolved path and wait for the user's answer",
        ):
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, self.core)

    def test_review_cache_output_skips_confirmation(self):
        self.assertIn(
            "Exception: a resolved destination beneath the resolved `~/.cache/ai-review/` directory "
            "(the review launcher's run-directory root) needs no confirmation; write it directly.",
            self.core,
        )

    def test_unset_output_path_skips_write(self):
        self.assertIn(
            "If the variable is unset or empty, skip this section entirely.",
            self.core,
        )

    def test_saved_markdown_matches_final_output_even_without_findings(self):
        self.assertIn("write the exact same markdown", self.core)
        self.assertIn("対応が必要な指摘はありません。", self.core)

    def test_publication_follows_all_review_work(self):
        for path in (PR_REVIEW_CORE, ORCHESTRATOR_CORE):
            with self.subTest(path=path.name):
                output = path.read_text(encoding="utf-8").split("## Result File Output", 1)[1]
                finish = output.index("Finish all remaining work before publishing")
                check = output.index("self-improvement check", finish)
                reply = output.index("Wait for required replies", check)
                stage = output.index("same-directory temporary file", reply)
                publish = output.index("atomically rename", stage)
                self.assertGreater(output.index("leave the final path unpublished", publish), publish)
                self.assertIn("対応が必要な指摘はありません。", output)


if __name__ == "__main__":
    unittest.main()
