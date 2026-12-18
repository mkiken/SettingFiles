import unittest

from support import REPO_ROOT


class ReviewMergeServerLifecycleTest(unittest.TestCase):
    """Herdr内ではレポートサーバーを前面タブで動かす（Ctrl-Cを明示終了に使うため）。

    手順は共通コアにあり、Claude（実行時に共通コアを読む）とCodex（生成SKILL.mdへ
    コアが埋め込まれる）の両方へ届く。
    """

    def test_core_defines_herdr_foreground_startup(self):
        core = (REPO_ROOT / "ai/common/review_merge_core.md").read_text()

        for requirement in (
            "_review_report_open <RUN_DIR>",
            "--no-open",
            "Fetch the URL independently",
            "review-cleanup <RUN_DIR>",
        ):
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, core)

    def test_review_cache_output_exception_is_bounded(self):
        core = (REPO_ROOT / "ai/common/review_merge_core.md").read_text()
        for requirement in (
            "beneath the resolved `~/.cache/ai-review/` root require no external-write confirmation",
            "including when <RUN_DIR> is resolved automatically",
            "destinations escaping that root retain the usual confirmation requirements",
            "Posting and deletion still require their normal approvals",
        ):
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, core)

    def test_codex_generated_skill_embeds_the_core_procedure(self):
        head = (REPO_ROOT / "ai/codex/skills/review-merge/skill_head.md").read_text()
        generated = (REPO_ROOT / "ai/codex/skills/review-merge/SKILL.md").read_text()
        core = (REPO_ROOT / "ai/common/review_merge_core.md").read_text()

        self.assertIn(head, generated)
        self.assertIn(core, generated)
        # 手順はコアへ一本化済み。Codex側headに古い重複手順を残さない
        self.assertNotIn("no-focus Herdr tab", head)

    def test_claude_adapter_may_run_herdr_and_reads_the_core(self):
        adapter = (REPO_ROOT / "ai/claude/skills/review-merge/SKILL.md").read_text()
        self.assertIn("Bash(herdr:*)", adapter)
        self.assertIn("review_merge_core.md", adapter)

    def test_generation_doc_records_herdr_startup(self):
        generation = (REPO_ROOT / ".claude/skills/ai-prompt-generation/references/generation.md").read_text()
        self.assertIn("starts the report server in a Herdr tab", generation)


if __name__ == "__main__":
    unittest.main()
