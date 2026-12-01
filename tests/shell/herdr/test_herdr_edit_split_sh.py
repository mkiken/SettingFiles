import os
import pty
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO_ROOT, sanitized_env

EDIT_SCRIPT = REPO_ROOT / "shell/herdr/herdr-edit-split.sh"

# pane run のうち nvim 起動コマンドだけを実行し、終了コード書き込みまで再現する
HERDR_STUB = """#!/bin/bash
printf '%s\\n' "$*" >> "$HERDR_LOG"
case "$1 $2" in
  "pane split")
    [[ "${SPLIT_EXIT:-0}" -ne 0 ]] && exit "$SPLIT_EXIT"
    printf '%s' '{"result":{"pane":{"pane_id":"w1:p9"}}}'
    ;;
  "pane run")
    if [[ "$4" == nvim* && -z "${NO_EXEC:-}" ]]; then
      bash -c "$4"
    fi
    ;;
  "pane get")
    exit "${GET_EXIT:-0}"
    ;;
esac
exit 0
"""

NVIM_STUB = """#!/bin/bash
printf 'nvim %s\\n' "$*" >> "$HERDR_LOG"
exit "${NVIM_EXIT:-0}"
"""


def run_edit_script(args, *, herdr_pane_id="w1:p1", tty=True, **stub_env):
    """スタブのherdr/nvimをPATH先頭に置いて実行し、(結果, 呼び出しログ) を返す。"""
    with tempfile.TemporaryDirectory() as temp_dir:
        temp_path = Path(temp_dir)
        log_path = temp_path / "calls.log"
        fake_bin = temp_path / "fake_bin"
        fake_bin.mkdir()
        for name, body in (("herdr", HERDR_STUB), ("nvim", NVIM_STUB)):
            stub = fake_bin / name
            stub.write_text(body)
            stub.chmod(0o755)
        # herdr_wait_shell_ready.sh が使う分割ペイン向けの待機は常に成功させる
        env = sanitized_env(
            {
                "PATH": f"{fake_bin}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
                "HOME": temp_dir,
                "TMPDIR": temp_dir,
                "HERDR_LOG": str(log_path),
                **{k: str(v) for k, v in stub_env.items()},
            }
        )
        if herdr_pane_id is not None:
            env["HERDR_PANE_ID"] = herdr_pane_id
        master = slave = None
        if tty:
            master, slave = pty.openpty()
            stdio = {"stdin": slave, "stdout": slave}
        else:
            stdio = {"stdin": subprocess.DEVNULL, "stdout": subprocess.PIPE}
        try:
            result = subprocess.run(
                ["bash", str(EDIT_SCRIPT), *args],
                cwd=temp_dir,
                env=env,
                text=True,
                stderr=subprocess.PIPE,
                check=False,
                timeout=30,
                **stdio,
            )
        finally:
            for fd in (master, slave):
                if fd is not None:
                    os.close(fd)
        calls = log_path.read_text().splitlines() if log_path.exists() else []
        return result, calls


class TestHerdrEditSplit(unittest.TestCase):
    def test_without_herdr_pane_id_runs_nvim_directly(self):
        result, calls = run_edit_script(["/tmp/a b.md"], herdr_pane_id=None)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["nvim /tmp/a b.md"])

    def test_non_tty_runs_nvim_directly(self):
        result, calls = run_edit_script(["/tmp/a.md"], tty=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["nvim /tmp/a.md"])

    def test_split_failure_falls_back_to_nvim(self):
        result, calls = run_edit_script(["/tmp/a.md"], SPLIT_EXIT=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls[-1], "nvim /tmp/a.md")
        self.assertFalse([c for c in calls if c.startswith("pane run")])

    def test_splits_right_runs_quoted_nvim_and_closes_pane(self):
        result, calls = run_edit_script(["/tmp/a b.md"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(calls[0].startswith("pane split --pane w1:p1 --direction right --ratio 0.5 --cwd "))
        self.assertTrue(calls[0].endswith(" --focus"))
        editor_runs = [c for c in calls if c.startswith("pane run w1:p9 nvim")]
        self.assertEqual(len(editor_runs), 1)
        self.assertIn(r"nvim /tmp/a\ b.md", editor_runs[0])
        self.assertIn("nvim /tmp/a b.md", calls)
        self.assertEqual(calls[-1], "pane close w1:p9")

    def test_nvim_exit_code_is_propagated(self):
        result, calls = run_edit_script(["/tmp/a.md"], NVIM_EXIT=3)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(calls[-1], "pane close w1:p9")

    def test_vanished_pane_exits_nonzero_without_hanging(self):
        result, calls = run_edit_script(["/tmp/a.md"], NO_EXEC=1, GET_EXIT=1)
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn("pane close w1:p9", calls)


if __name__ == "__main__":
    unittest.main()
