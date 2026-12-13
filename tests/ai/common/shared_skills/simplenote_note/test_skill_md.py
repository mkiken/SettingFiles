import unittest

from support import REPO_ROOT


class SimplenoteNoteTest(unittest.TestCase):
    def setUp(self):
        skill = REPO_ROOT / "ai/common/shared_skills/simplenote-note/SKILL.md"
        destination, draft_and_apply = skill.read_text(encoding="utf-8").split(
            "## Draft and preview", 1
        )
        self.destination = destination
        self.workflow = (skill.parent / "../note-edit-workflow.md").read_text(encoding="utf-8")
        self.preview, self.apply = draft_and_apply.split("## Apply the approved change", 1)

    def test_unspecified_destination_requires_choice(self):
        self.assertIn("Propose every plausible destination found", self.destination)
        self.assertIn("Wait for the user to choose, even if there is only one candidate", self.destination)

    def test_preview_requires_approval_before_write(self):
        self.assertIn("Use the shared integration and preview steps", self.preview)
        self.assertIn("Write only after explicit approval of that preview", self.workflow)

    def test_update_checks_baseline_and_writes_full_content(self):
        self.assertIn("get approval of a fresh preview", self.apply)
        self.assertIn("Send the complete approved content", self.apply)
        self.assertIn("rereading the note by ID", self.apply)

    def test_confirmation_names_both_platform_mechanisms(self):
        self.assertIn("Use AskUserQuestion in Claude Code", self.workflow)
        self.assertIn("In Codex, use request_user_input", self.workflow)
