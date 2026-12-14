import unittest

from support import REPO_ROOT

CORE_PATH = REPO_ROOT / "ai/common/config_audit_subagents/orchestrator_core.md"
CLAUDE_SKILL_PATH = REPO_ROOT / "ai/claude/skills/config-audit/SKILL.md"
CODEX_SKILL_PATH = REPO_ROOT / "ai/codex/skills/config-audit/SKILL.md"
GEMINI_COMMAND_PATH = REPO_ROOT / "ai/gemini/commands/config-audit.toml"
RENDERER_PATH = REPO_ROOT / "shell/common/pr/generate_audit_report.py"
SERVER_PATH = REPO_ROOT / "shell/common/pr/serve_review_report.py"

CATEGORIES = ("default", "overlap", "patch", "ambiguity", "concise", "conflict")
DECISIONS = ("apply", "consider", "dismiss")
AUDIT_SCHEMA_VERSION = 1


class AuditReportContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.core = CORE_PATH.read_text(encoding="utf-8")
        cls.renderer = RENDERER_PATH.read_text(encoding="utf-8")
        cls.server = SERVER_PATH.read_text(encoding="utf-8")

    def test_every_category_is_declared_in_core_and_renderer(self):
        # 片方に無いカテゴリはHTML上で生文字列フォールバック表示になる
        for category in CATEGORIES:
            with self.subTest(category=category):
                self.assertIn(f"`{category}`", self.core)
                self.assertIn(f'"{category}"', self.renderer)

    def test_every_decision_is_declared_in_core_renderer_and_server(self):
        for decision in DECISIONS:
            with self.subTest(decision=decision):
                self.assertIn(f'"{decision}"', self.core)
                self.assertIn(f'"{decision}"', self.renderer)
                self.assertIn(f'"{decision}"', self.server)

    def test_review_decisions_are_absent_from_the_audit_renderer(self):
        # レビュー側の判断値が混ざるとサーバーのauditプロファイルに拒否される
        for decision in ("fix", "post"):
            with self.subTest(decision=decision):
                self.assertNotIn(f'["{decision}"', self.renderer)

    def test_audit_schema_version_agrees_between_core_and_server(self):
        self.assertIn(f'"schema_version": {AUDIT_SCHEMA_VERSION}', self.core)
        self.assertIn(f'"schema_version": {AUDIT_SCHEMA_VERSION}', self.server)

    def test_core_names_the_report_pipeline(self):
        for token in ("generate_audit_report.py", "serve_review_report.py", "audit-report", "audit.json"):
            with self.subTest(token=token):
                self.assertIn(token, self.core)

    def test_core_forbids_printing_the_report_and_writing_state(self):
        self.assertIn("Do not print the report body", self.core)
        self.assertIn("the browser owns it", self.core)

    def test_core_requires_server_verification_before_opening_a_browser(self):
        self.assertIn("without** `--open`", self.core)
        self.assertIn("exactly once", self.core)

    def test_core_no_longer_asks_for_item_numbers(self):
        # 番号打ち返し方式の撤去が本変更の目的。フォールバックの復活を防ぐ
        self.assertIn("Never fall back to asking for item numbers", self.core)
        self.assertNotIn("番号指定で部分適用", self.core)
        self.assertNotIn("依存: 項目", self.core)

    def test_dependency_contract_uses_depends_on(self):
        self.assertIn("depends_on", self.core)
        self.assertIn("symmetric", self.core)
        self.assertIn("depends_on", self.renderer)

    def test_risk_contract_keeps_candidates_and_decisions_unchanged(self):
        for token in ("`risk`", "reason", "evidence", "suppress a candidate", "Do not add severity"):
            with self.subTest(token=token):
                self.assertIn(token, self.core)
        self.assertIn("risk未評価", self.core)
        self.assertIn("risk-box", self.renderer)
        self.assertNotIn("risk-panel", self.renderer)

    def test_diff_ja_is_display_only_and_rendered(self):
        self.assertIn("`diff_ja`", self.core)
        self.assertIn("display-only", self.core)
        self.assertIn("appendDiff(body,item.diff_ja", self.renderer)

    def test_each_adapter_declares_its_own_run_dir_and_platform_key(self):
        adapters = {
            "claude": CLAUDE_SKILL_PATH,
            "codex": REPO_ROOT / "ai/codex/skills/config-audit/skill_head.md",
            "gemini": GEMINI_COMMAND_PATH,
        }
        for platform, path in adapters.items():
            with self.subTest(platform=platform):
                text = path.read_text(encoding="utf-8")
                self.assertIn(f"ai_audit_run_dir.sh {platform}", text)
                self.assertIn(f"`platform_key` = `{platform}`", text)

    def test_claude_adapter_dropped_the_scratchpad_exception(self):
        # レポートがブラウザとrun_dirに残るため、scratchpad保存の根拠は消えた
        claude_skill = CLAUDE_SKILL_PATH.read_text(encoding="utf-8")
        self.assertNotIn("scratchpad", claude_skill)
        self.assertNotIn("レポートのファイル保存", claude_skill)

    def test_claude_adapter_can_run_the_pipeline_without_applying_edits(self):
        claude_skill = CLAUDE_SKILL_PATH.read_text(encoding="utf-8")
        for tool in ("Bash(python3:*)", "Bash(bash:*)", "Write"):
            with self.subTest(tool=tool):
                self.assertIn(tool, claude_skill)
        # 適用は audit-fix の責務。Edit を戻すと監査モデル(fable)が適用まで走れてしまい、
        # 監査=賢いモデル / 適用=安いモデルというモデル分離が崩れる
        self.assertNotIn("Edit", claude_skill)

    def test_gemini_adapter_can_write_the_report_without_applying_edits(self):
        gemini_command = GEMINI_COMMAND_PATH.read_text(encoding="utf-8")
        # audit.json と report.html の出力に write_file は必須。replace は編集プリミティブなので外す
        self.assertIn("write_file", gemini_command)
        self.assertNotIn("replace", gemini_command)

    def test_core_hands_off_the_apply_step_to_audit_fix(self):
        # レポート判断の適用は audit-fix スキルへ移譲し、事前の自動適用も implementer に任せる。
        # core 自身が編集すると3プラットフォームすべてで監査モデルが適用まで走ってしまう
        self.assertIn("audit-fix", self.core)
        self.assertNotIn("## Phase 5", self.core)
        self.assertNotIn("apply_state.json", self.core)
        self.assertIn("never edit a configuration file", self.core)

    def test_auto_apply_is_approved_then_delegated_to_the_implementer(self):
        # 明らかな項目だけを承認後に安いモデルへ渡し、残りだけをレポートに出す
        for token in (
            "## Phase 3.5: Auto-Apply",
            "fix/auto-apply.md",
            "`diff` is non-null, `risk` is `null`",
            "`depends_on` is empty",
            "Never apply anything before this approval",
            "audit-fix-implementer",
            "renumber the rest",
        ):
            with self.subTest(token=token):
                self.assertIn(token, self.core)

    def test_each_adapter_names_the_implementer_and_resolves_run_dir_before_auto_apply(self):
        adapters = {
            CLAUDE_SKILL_PATH: "audit-fix-implementer",
            REPO_ROOT / "ai/codex/skills/config-audit/skill_head.md": "audit_fix_implementer",
            GEMINI_COMMAND_PATH: "audit-fix-implementer",
        }
        for path, role in adapters.items():
            with self.subTest(path=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertIn(role, text)
                # 自動適用の設計ファイルを RUN_DIR に書くため、Phase 4 での解決では遅い
                self.assertNotIn("resolve once in Phase 4", text)
                self.assertIn("resolve once in Phase 3.5", text)

    def test_claude_runtime_and_generated_codex_skill_receive_the_contract(self):
        claude_skill = CLAUDE_SKILL_PATH.read_text(encoding="utf-8")
        codex_skill = CODEX_SKILL_PATH.read_text(encoding="utf-8")
        self.assertIn("config_audit_subagents/orchestrator_core.md", claude_skill)
        self.assertIn(self.core, codex_skill)


if __name__ == "__main__":
    unittest.main()
