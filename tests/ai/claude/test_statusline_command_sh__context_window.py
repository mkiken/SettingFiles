import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO_ROOT, sanitized_env

STATUSLINE = REPO_ROOT / "ai/claude/statusline-command.sh"
ANSI = re.compile(r"\x1b\[[0-9;]*m")


class StatuslineContextWindowTest(unittest.TestCase):
    """🧠 の分母は used_percentage の基準(auto-compact窓)に揃える。"""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        # 月次credits取得の裏処理を止めるため、新しいロックを置く
        (self.home / "xdg" / "claude-statusline" / "lock").mkdir(parents=True)
        self.alert_args = self.home / "alert.args"
        alert = self.home / "set" / "shell" / "zsh" / "alias"
        alert.mkdir(parents=True)
        (alert / "context-alert.zsh").write_text(
            "ctx_alert_evaluate() { printf '%s\\n' \"$@\" > '"
            + str(self.alert_args)
            + "'; }\n",
            encoding="utf-8",
        )

    def run_statusline(self, context_window: dict) -> str:
        payload = {"model": {"display_name": "Claude"}, "context_window": context_window}
        env = sanitized_env(
            HOME=str(self.home),
            SET=str(self.home / "set") + "/",
            XDG_CACHE_HOME=str(self.home / "xdg"),
        )
        result = subprocess.run(
            ["/bin/bash", str(STATUSLINE)],
            cwd=REPO_ROOT,
            env=env,
            input=json.dumps(payload),
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        return ANSI.sub("", result.stdout)

    def test_denominator_is_back_calculated_and_output_tokens_are_excluded(self):
        out = self.run_statusline(
            {
                "used_percentage": 67.6667,
                "context_window_size": 1000000,
                "current_usage": {
                    "input_tokens": 3,
                    "cache_creation_input_tokens": 500,
                    "cache_read_input_tokens": 202497,
                    "output_tokens": 1257,
                },
            }
        )

        self.assertIn("🧠 203.0k / 300.0k (68%)", out)
        # output_tokens は used_percentage の基準外。1M は実際の判定窓ではない
        self.assertNotIn("1.0M", out)

    def test_falls_back_to_total_input_tokens_without_current_usage(self):
        out = self.run_statusline(
            {
                "used_percentage": 50,
                "context_window_size": 1000000,
                "total_input_tokens": 150000,
            }
        )

        self.assertIn("🧠 150.0k / 300.0k (50%)", out)

    def test_window_equals_context_window_size_when_percentage_uses_it(self):
        out = self.run_statusline(
            {
                "used_percentage": 20,
                "context_window_size": 1000000,
                "total_input_tokens": 200000,
            }
        )

        self.assertIn("🧠 200.0k / 1.0M (20%)", out)

    def test_zero_percentage_shows_percentage_only(self):
        out = self.run_statusline(
            {"used_percentage": 0, "context_window_size": 1000000, "total_input_tokens": 0}
        )

        self.assertIn("🧠 0%", out)
        self.assertNotIn("/", out.splitlines()[0])

    def test_alert_receives_compact_window_and_input_tokens(self):
        self.run_statusline(
            {
                "used_percentage": 50,
                "context_window_size": 1000000,
                "total_input_tokens": 150000,
            }
        )

        args = self.alert_args.read_text(encoding="utf-8").splitlines()
        # <ai> <session_id> <used_pct> <emoji> <window_size> <context_window_tokens>
        self.assertEqual(args[0], "claude")
        self.assertEqual(args[2], "50")
        self.assertEqual(args[4:], ["300000", "150000"])


if __name__ == "__main__":
    unittest.main()
