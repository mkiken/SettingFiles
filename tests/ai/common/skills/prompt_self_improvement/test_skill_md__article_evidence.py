import unittest

from support import REPO_ROOT


SKILL_PATH = REPO_ROOT / "ai/common/skills/prompt-self-improvement/SKILL.md"


class ArticleEvidenceAdmissionTest(unittest.TestCase):
    def test_admission_check_accepts_article_evidence_only_for_a_and_b(self):
        content = SKILL_PATH.read_text(encoding="utf-8")
        step3 = content.split("3. Rule admission check", 1)[1].split("\n4. ", 1)[0]
        self.assertIn("article-prompt-improve", step3)
        self.assertIn("satisfy (a) and (b); (c)–(e) still apply", step3)
