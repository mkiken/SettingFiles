import unittest

from support import REPO_ROOT

SKILL_DIR = REPO_ROOT / "ai/common/shared_skills/article-prompt-improve"


class ArticlePromptImproveTest(unittest.TestCase):
    def setUp(self):
        text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        _, rest = text.split("## Fetch the article", 1)
        self.fetch, rest = rest.split("## Collect reactions", 1)
        self.reactions, rest = rest.split("## Judge each claim", 1)
        self.judge, self.apply = rest.split("## Approve and apply", 1)

    def test_x_post_fetched_via_fxtwitter(self):
        self.assertIn("api.fxtwitter.com", self.fetch)

    def test_reaction_sources_listed(self):
        for source in ("b.hatena.ne.jp/entry/json/", "hn.algolia.com", "replies and quote posts"):
            self.assertIn(source, self.reactions)

    def test_unreachable_sources_ask_user_and_marked(self):
        self.assertIn("ask the user to paste or confirm", self.reactions)
        self.assertIn("mark it unverified in the report", self.reactions)

    def test_browser_tool_discovery_and_chrome_fallback(self):
        for text in ("ToolSearch", "claude-in-chrome", "`/chrome`", "read_page"):
            self.assertIn(text, self.reactions)

    def test_already_covered_claim_rejected(self):
        self.assertIn("already covered", self.judge)

    def test_verdict_includes_merits_and_demerits(self):
        self.assertIn("merits and demerits", self.judge)

    def test_no_adoptable_items_stops_at_report(self):
        self.assertIn("If nothing is adoptable, stop at the report", self.apply)

    def test_confirmation_names_both_platform_mechanisms(self):
        self.assertIn("AskUserQuestion in Claude Code", self.apply)
        self.assertIn("request_user_input in Codex", self.apply)

    def test_apply_delegates_and_adds_reference_lines(self):
        self.assertIn("prompt-self-improvement", self.apply)
        self.assertIn("参考: <URL>", self.apply)

    def test_not_deployed_to_gemini(self):
        # Gemini is intentionally out of scope for this skill.
        self.assertFalse((REPO_ROOT / "ai/gemini/skills/article-prompt-improve").exists())
