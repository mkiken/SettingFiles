import json
import unittest

from support import REPO_ROOT


MODELS = REPO_ROOT / "ai/common/skills/second-opinion/references/models.md"


class SecondOpinionModelsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = MODELS.read_text(encoding="utf-8")

    def test_every_target_has_model_candidates(self):
        for row_start in ("| codex |", "| claude |", "| gemini |"):
            with self.subTest(row_start=row_start):
                self.assertIn(row_start, self.text)

    def test_gemini_aliases_match_candidates_and_efforts(self):
        gemini_row = next(line for line in self.text.splitlines() if line.startswith("| gemini |"))
        aliases = json.loads((REPO_ROOT / "ai/gemini/settings.json").read_text())["modelConfigs"]["customAliases"]
        for model in ("hydrogen", "neon", "carbon"):
            self.assertIn(f"`gemini-4-{model}`", gemini_row)
            for effort in ("low", "medium", "high"):
                self.assertIn(f"`{effort}`", gemini_row)
                alias = aliases[f"second-opinion-gemini-4-{model}-{effort}"]
                self.assertEqual(alias, {
                    "extends": "chat-base",
                    "modelConfig": {
                        "model": f"gemini-4-{model}",
                        "generateContentConfig": {"thinkingConfig": {"thinkingLevel": effort.upper()}},
                    },
                })

    def test_difficulty_defaults_name_a_model_and_effort_per_target(self):
        for required in ("`gpt-6.2-sol` + `medium`", "`opus` + `high`", "`gemini-4-hydrogen` + `medium`", "`gemini-4-neon` + `high`", "`gemini-4-carbon` + `high`"):
            with self.subTest(required=required):
                self.assertIn(required, self.text)


if __name__ == "__main__":
    unittest.main()
