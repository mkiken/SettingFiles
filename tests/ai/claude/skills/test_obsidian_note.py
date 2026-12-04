import unittest

from support import REPO_ROOT


class ClaudeObsidianNoteDeploymentTest(unittest.TestCase):
    def test_skill_links_to_shared_definition(self):
        skill = REPO_ROOT / "ai/claude/skills/obsidian-note"
        shared = REPO_ROOT / "ai/common/shared_skills/obsidian-note"

        self.assertTrue(skill.is_symlink())
        self.assertTrue((skill / "SKILL.md").samefile(shared / "SKILL.md"))
