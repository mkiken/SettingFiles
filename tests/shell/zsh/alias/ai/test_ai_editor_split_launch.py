import shlex
import subprocess
import unittest

from support import REPO_ROOT, sanitized_env

WRAPPER = "$HOME/.herdr/scripts/herdr-edit-split.sh"


def run_zsh(script):
    return subprocess.run(
        ["zsh", "-fc", script],
        cwd=REPO_ROOT,
        env=sanitized_env({"HOME": "/Users/testuser", "VISUAL": "nvim", "EDITOR": "nvim"}),
        capture_output=True,
        text=True,
        check=False,
    )


class EditorSplitLaunchTest(unittest.TestCase):
    def test_cl_and_cx_launch_with_split_editor_wrapper(self):
        claude_sh = shlex.quote(str(REPO_ROOT / "shell/common/alias/claude.sh"))
        codex_zsh = shlex.quote(str(REPO_ROOT / "shell/zsh/alias/ai/codex.zsh"))
        script = f'''
source {claude_sh}
source {codex_zsh}
no_notify() {{ "$@"; }}
claude() {{ print -r -- "claude VISUAL=$VISUAL EDITOR=$EDITOR"; }}
homebrew_run() {{ print -r -- "codex VISUAL=$VISUAL EDITOR=$EDITOR"; }}
cl
cx
print -r -- "after VISUAL=$VISUAL EDITOR=$EDITOR"
'''
        result = run_zsh(script)
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = "/Users/testuser/.herdr/scripts/herdr-edit-split.sh"
        self.assertEqual(
            result.stdout.splitlines(),
            [
                f"claude VISUAL={expected} EDITOR={expected}",
                f"codex VISUAL={expected} EDITOR={expected}",
                "after VISUAL=nvim EDITOR=nvim",
            ],
        )


if __name__ == "__main__":
    unittest.main()
