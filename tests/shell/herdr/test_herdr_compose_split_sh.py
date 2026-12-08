import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO_ROOT, sanitized_env

COMPOSE_SCRIPT = REPO_ROOT / "shell/herdr/herdr-compose-split.sh"

HERDR_STUB = """#!/bin/bash
printf '%s\\n' "$1 $2 $3" >> "$HERDR_LOG"
case "$1 $2" in
  "pane split")
    [[ "${SPLIT_EXIT:-0}" -ne 0 ]] && exit "$SPLIT_EXIT"
    printf '%s\\n' "$*" >> "$HERDR_LOG"
    printf '%s' '{"result":{"pane":{"pane_id":"w1:p9"}}}'
    ;;
  "pane run")
    printf '%s\\n' "$4" >> "$RUN_LOG"
    ;;
  "pane send-text")
    printf '%s' "$4" > "$SEND_FILE"
    exit "${SEND_EXIT:-0}"
    ;;
esac
exit 0
"""

# 編集ペイン内のnvim代わり。引数のファイルへNVIM_CONTENTを書く
NVIM_STUB = """#!/bin/bash
printf '%s' "${NVIM_CONTENT:-}" > "$1"
exit "${NVIM_EXIT:-0}"
"""


def run_compose(args, *, active_pane_id="w1:p1", **stub_env):
    """スタブのherdr/nvimをPATH先頭に置いて実行し、結果と各種ログを返す。"""
    with tempfile.TemporaryDirectory() as temp_dir:
        temp_path = Path(temp_dir)
        fake_bin = temp_path / "fake_bin"
        fake_bin.mkdir()
        for name, body in (("herdr", HERDR_STUB), ("nvim", NVIM_STUB)):
            stub = fake_bin / name
            stub.write_text(body)
            stub.chmod(0o755)
        tmp_dir = temp_path / "tmp"
        tmp_dir.mkdir()
        log_path = temp_path / "herdr.log"
        run_path = temp_path / "run.log"
        send_path = temp_path / "sent"
        overrides = {
            "PATH": f"{fake_bin}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": temp_dir,
            "TMPDIR": str(tmp_dir),
            "HERDR_LOG": str(log_path),
            "RUN_LOG": str(run_path),
            "SEND_FILE": str(send_path),
            **{k: str(v) for k, v in stub_env.items()},
        }
        if active_pane_id is not None:
            overrides["HERDR_ACTIVE_PANE_ID"] = active_pane_id
        result = subprocess.run(
            ["bash", str(COMPOSE_SCRIPT), *args],
            cwd=temp_dir,
            env=sanitized_env(overrides),
            text=True,
            capture_output=True,
            check=False,
            timeout=30,
        )
        read = lambda p: p.read_text().splitlines() if p.exists() else []  # noqa: E731
        return {
            "result": result,
            "calls": read(log_path),
            "runs": read(run_path),
            "sent": send_path.read_text() if send_path.exists() else None,
            "leftover": sorted(p.name for p in tmp_dir.iterdir()),
        }


class TestHerdrComposeLaunch(unittest.TestCase):
    def test_splits_right_and_runs_edit_mode_for_source_pane(self):
        r = run_compose([])
        self.assertEqual(r["result"].returncode, 0, r["result"].stderr)
        self.assertIn("pane split --pane w1:p1 --direction right --ratio 0.5 --focus", r["calls"])
        edit_runs = [c for c in r["runs"] if "--edit" in c]
        self.assertEqual(len(edit_runs), 1)
        self.assertIn("herdr-compose-split.sh --edit w1:p1; exit", edit_runs[0])

    def test_splits_down_and_runs_edit_mode_for_source_pane(self):
        r = run_compose(["down"])
        self.assertEqual(r["result"].returncode, 0, r["result"].stderr)
        self.assertIn("pane split --pane w1:p1 --direction down --ratio 0.5 --focus", r["calls"])
        self.assertIn("herdr-compose-split.sh --edit w1:p1; exit", r["runs"][-1])

    def test_invalid_direction_exits_2_without_calling_herdr(self):
        r = run_compose(["left"])
        self.assertEqual(r["result"].returncode, 2)
        self.assertEqual(r["calls"], [])
        self.assertEqual(r["runs"], [])

    def test_empty_active_pane_id_exits_2_without_calling_herdr(self):
        r = run_compose([], active_pane_id="")
        self.assertEqual(r["result"].returncode, 2)
        self.assertEqual(r["calls"], [])

    def test_split_failure_exits_1_without_running_anything(self):
        r = run_compose([], SPLIT_EXIT=1)
        self.assertEqual(r["result"].returncode, 1)
        self.assertEqual(r["runs"], [])


class TestHerdrComposeEdit(unittest.TestCase):
    def test_sends_multiline_body_as_bracketed_paste_without_trailing_newline(self):
        r = run_compose(["--edit", "w1:p1"], NVIM_CONTENT="line one\nline two\n\n")
        self.assertEqual(r["result"].returncode, 0, r["result"].stderr)
        self.assertEqual(r["sent"], "\x1b[200~line one\nline two\x1b[201~")
        self.assertEqual(r["leftover"], [])

    def test_send_targets_source_pane(self):
        r = run_compose(["--edit", "w7:p3"], NVIM_CONTENT="x")
        self.assertIn("pane send-text w7:p3", r["calls"])

    def test_empty_draft_sends_nothing(self):
        for content in ("", "  \n\t\n"):
            with self.subTest(content=content):
                r = run_compose(["--edit", "w1:p1"], NVIM_CONTENT=content)
                self.assertEqual(r["result"].returncode, 0, r["result"].stderr)
                self.assertIsNone(r["sent"])
                self.assertEqual(r["leftover"], [])

    def test_nonzero_nvim_exit_sends_nothing_and_propagates_code(self):
        r = run_compose(["--edit", "w1:p1"], NVIM_CONTENT="text", NVIM_EXIT=3)
        self.assertEqual(r["result"].returncode, 3)
        self.assertIsNone(r["sent"])
        self.assertEqual(r["leftover"], [])

    def test_send_failure_keeps_draft_and_prints_its_path(self):
        r = run_compose(["--edit", "w1:p1"], NVIM_CONTENT="keep me", SEND_EXIT=1)
        self.assertEqual(r["result"].returncode, 1)
        self.assertEqual(len(r["leftover"]), 1)
        self.assertTrue(r["leftover"][0].endswith(".md"))
        self.assertIn(r["leftover"][0], r["result"].stderr)

    def test_edit_without_target_exits_2(self):
        r = run_compose(["--edit"])
        self.assertEqual(r["result"].returncode, 2)
        self.assertEqual(r["calls"], [])


if __name__ == "__main__":
    unittest.main()
