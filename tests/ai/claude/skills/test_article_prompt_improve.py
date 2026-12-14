import unittest

from support import REPO_ROOT


class ClaudeArticlePromptImproveDeploymentTest(unittest.TestCase):
    def test_skill_links_to_shared_definition(self):
        skill = REPO_ROOT / "ai/claude/skills/article-prompt-improve"
        shared = REPO_ROOT / "ai/common/shared_skills/article-prompt-improve"

        self.assertTrue(skill.is_symlink())
        self.assertTrue((skill / "SKILL.md").samefile(shared / "SKILL.md"))
