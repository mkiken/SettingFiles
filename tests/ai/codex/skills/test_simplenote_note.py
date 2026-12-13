import unittest

from support import REPO_ROOT


class CodexSimplenoteNoteDeploymentTest(unittest.TestCase):
    def test_skill_links_to_shared_definition(self):
        skill = REPO_ROOT / "ai/codex/skills/simplenote-note"
        shared = REPO_ROOT / "ai/common/shared_skills/simplenote-note"

        self.assertTrue(skill.is_symlink())
        self.assertTrue((skill / "SKILL.md").samefile(shared / "SKILL.md"))
