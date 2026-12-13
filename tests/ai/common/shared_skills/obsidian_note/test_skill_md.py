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

        self.assertIn("Use the shared integration and preview steps", preview)
        self.assertIn("get approval of a fresh preview", apply)

    def test_both_note_skills_reference_the_same_workflow(self):
        workflow = REPO_ROOT / "ai/common/shared_skills/note-edit-workflow.md"
        for platform in ("claude", "codex"):
            for skill_name in ("obsidian-note", "simplenote-note"):
                with self.subTest(platform=platform, skill=skill_name):
                    skill = (REPO_ROOT / "ai" / platform / "skills" / skill_name / "SKILL.md").resolve()
                    self.assertIn("`../note-edit-workflow.md`", skill.read_text(encoding="utf-8"))
                    self.assertEqual((skill.parent / "../note-edit-workflow.md").resolve(), workflow)

    def test_shared_workflow_prioritizes_integration_and_requires_approval(self):
        workflow = REPO_ROOT / "ai/common/shared_skills/note-edit-workflow.md"
        text = workflow.read_text(encoding="utf-8")
        integration, preview = text.split("## Preview and approve", 1)
        for rule in (
            "Integrate changes into those items",
            "Add material with no matching item",
            "Follow explicit requests for verbatim insertion",
            "ask about that specific conflict",
        ):
            self.assertIn(rule, integration)
        for rule in (
            "complete proposed content",
            "full unified diff",
            "before asking for approval",
            "Write only after explicit approval of that preview",
            "show a fresh preview and get approval again",
        ):
            self.assertIn(rule, preview)
