import unittest

from support import REPO_ROOT


SKILL = REPO_ROOT / "ai/common/shared_skills/slack-search/SKILL.md"


class SlackSearchSkillTest(unittest.TestCase):
    def test_both_platforms_expose_the_shared_skill(self):
        for platform in ("claude", "codex"):
            with self.subTest(platform=platform):
                link = REPO_ROOT / "ai" / platform / "skills/slack-search"
                self.assertTrue(link.is_symlink())
                self.assertEqual((link / "SKILL.md").resolve(strict=True), SKILL)

    def test_evidence_format_has_three_fields_per_distinct_message(self):
        content = SKILL.read_text()
        self.assertIn("one bullet per distinct message", content)
        self.assertIn(
            "- YYYY-MM-DD HH:mm JST · Author · [Slack投稿](message-permalink)",
            content.splitlines(),
        )
