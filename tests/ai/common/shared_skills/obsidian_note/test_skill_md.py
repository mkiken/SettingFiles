import unittest

from support import REPO_ROOT


class ObsidianNoteApprovalTest(unittest.TestCase):
    def test_unspecified_destination_requires_choice(self):
        skill = REPO_ROOT / "ai/common/shared_skills/obsidian-note/SKILL.md"
        content = skill.read_text(encoding="utf-8")
        self.assertIn("propose every plausible destination found", content)
        self.assertIn("Wait for the user to choose, even if there is only one candidate", content)

    def test_requires_preview_approval_before_applying(self):
        skill = REPO_ROOT / "ai/common/shared_skills/obsidian-note/SKILL.md"
        content = skill.read_text(encoding="utf-8")
        _, draft_and_apply = content.split("## Draft and preview", 1)
        preview, apply = draft_and_apply.split("## Apply the approved change", 1)

        self.assertIn("complete proposed Markdown", preview)
        self.assertIn("full unified diff", preview)
        self.assertIn("Wait for explicit approval of this preview before any vault write", preview)
        self.assertIn("get approval of a fresh preview", apply)
