import unittest

from support import REPO_ROOT


CLAUDE_MD_PATH = REPO_ROOT / "ai/claude/_CLAUDE.md"
HEADING = "# Implementation Model Check After Plan Approval"


class ImplementationModelCheckTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        text = CLAUDE_MD_PATH.read_text(encoding="utf-8")
        cls.full = " ".join(text.split())
        start = text.index(HEADING)
        end = text.index("\n# ", start + len(HEADING))
        cls.section = " ".join(text[start:end].split())

    def test_section_heading_exists_and_old_fable_heading_is_gone(self):
        self.assertIn(HEADING, self.full)
        self.assertNotIn("Fable Model Check", self.full)

    def test_prose_plan_definition_covers_writing_and_excludes_mechanical_edits(self):
        for required in (
            "main work is writing or rewording natural language (AI prompts, skills, agent definitions, docs, articles)",
            "Incidental comment/doc edits in a code plan, typo fixes, and replacements whose exact wording the plan already fixes do not count.",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.section)

    def test_sonnet_and_haiku_skip_the_check_except_for_prose_plans(self):
        self.assertIn(
            "result starts with `claude-sonnet-` or `claude-haiku-`, also proceed straight to implementation unless the plan is a prose plan",
            self.section,
        )

    def test_detection_failure_skips_the_check_for_every_plan(self):
        self.assertIn(
            "If the command fails, proceed straight to implementation, even for a prose plan.",
            self.section,
        )

    def test_prose_plan_recommends_a_premium_model(self):
        for required in (
            "Prose plan on Sonnet or Haiku: recommend delegating to Opus",
            "Prose plan on any other model: recommend continuing with the current model",
            "regardless of the change size",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.section)

    def test_stated_model_wins_over_the_stale_transcript(self):
        # opusplan 切替直後は transcript の最終 assistant が Opus のまま。通知の明記を優先する
        for required in (
            "A model named in a system prompt or notice",
            "wins over the transcript",
            "the stated model is Sonnet or Haiku",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.section)

    def test_other_models_get_a_recommended_delegation_choice(self):
        for required in (
            '`model: "haiku"`',
            '`model: "sonnet"`',
            "`(Recommended)`",
            "Continue with the current model.",
            "passing the full plan content in the prompt",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.section)

    def test_opus_and_manual_switch_stay_available_via_other(self):
        for required in ('`model: "opus"`', "manual model switch", "Delegated-Work Verification"):
            with self.subTest(required=required):
                self.assertIn(required, self.section)


if __name__ == "__main__":
    unittest.main()
