import unittest

from support import REPO_ROOT


class ReviewFixGitConfirmationTest(unittest.TestCase):
    def test_inline_requires_approval_of_the_fix_design(self):
        core = (REPO_ROOT / "ai/common/review_fix_core.md").read_text()
        inline = core.split("## Inline Flow\n", 1)[1].split("## Subagent Flow", 1)[0]
        self.assertIn("explicitly approved fix design", inline)
        self.assertIn("Selecting items or Inline Flow alone does not approve the design", inline)

    def test_group_checks_final_diff_before_reusing_approval(self):
        core = (REPO_ROOT / "ai/common/review_fix_core.md").read_text()
        merge = core.split("### Confirm & Merge (serial)\n", 1)[1]
        self.assertIn("final diff with the exact design the user approved", merge)
        self.assertIn("Reuse approved implementation decisions", merge)
        self.assertIn("If approval cannot be reused, ask the four existing choices", merge)
        self.assertIn("use its three choices and deferred push rule", merge)
