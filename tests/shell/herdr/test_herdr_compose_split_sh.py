import hashlib
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO_ROOT, sanitized_env

COMPOSE_SCRIPT = REPO_ROOT / "shell/herdr/herdr-compose-split.sh"

HERDR_STUB = """#!/bin/bash
printf '%s\\n' "$1 $2 $3" >> "$HERDR_LOG"
case "$1 $2" in
  "pane get")
    printf '{"result":{"pane":{"agent":"%s"}}}' "${COMPOSE_AGENT:-}"
    ;;
  "pane read")
    # less -R renders the colors only when the snapshot is read as ansi
    if [[ " $* " == *" --format ansi "* ]]; then
      printf '\\033[0mConversation fixture'
    else
      printf 'Conversation fixture'
    fi
    ;;
  "pane send-keys")
    if [[ "$4" == ctrl+g && "${NATIVE_EDITOR:-}" == 1 ]]; then
      HERDR_PANE_ID="$3" bash "$COMPOSE_SCRIPT" --native-editor "$DRAFT"
      printf '%s' "$?" > "$EDITOR_EXIT_FILE"
    fi
    ;;
  "pane split")
    for arg in "$@"; do
      case "$arg" in
        SETTINGFILES_HERDR_LAUNCH=*) printf '%s' "${arg#*=}" > "$HERDR_LOG.launch" ;;
        SETTINGFILES_COMPOSE_*=*) printf 'export %q\\n' "$arg" >> "$SPLIT_ENV" ;;
      esac
    done
    [[ "${SPLIT_EXIT:-0}" -ne 0 ]] && exit "$SPLIT_EXIT"
    printf '%s\\n' "$*" >> "$HERDR_LOG"
    printf '%s' '{"result":{"pane":{"pane_id":"w1:p9"}}}'
    ;;
  "pane run")
    if [[ "$4" == _herdr_receive_launch ]]; then
      launch_dir=$(cat "$HERDR_LOG.launch")
      cat "$launch_dir/command" >> "$RUN_LOG"
      /bin/mv "$launch_dir/command" "$launch_dir/started"
      exit 0
    fi
    if [[ "$4" == *'--open-draft'* ]]; then
      source "$SPLIT_ENV"
      bash "$COMPOSE_SCRIPT" --open-draft >/dev/null 2>&1 &
    fi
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
if [[ -n "${NATIVE_EDITOR:-}" ]]; then
  draft="${!#}"
  /bin/cp "$draft" "$BEFORE_EDIT"
  if [[ -n "${SETTINGFILES_COMPOSE_SNAPSHOT:-}" ]]; then
    /bin/cp "$SETTINGFILES_COMPOSE_SNAPSHOT" "$SNAPSHOT"
  fi
  sleep 0.25
  printf '%s' "${NVIM_CONTENT:-}" > "$draft"
else
  printf '%s' "${NVIM_CONTENT:-}" > "$1"
fi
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
        getconf = fake_bin / "getconf"
        getconf.write_text('#!/bin/sh\nprintf "%s\\n" "$TMPDIR"\n')
        getconf.chmod(0o755)
        tmp_dir = temp_path / "tmp"
        tmp_dir.mkdir()
        log_path = temp_path / "herdr.log"
        run_path = temp_path / "run.log"
        send_path = temp_path / "sent"
        draft = temp_path / "draft with spaces.md"
        draft.write_text("元の下書き\n2行目")
        before = temp_path / "before-edit"
        snapshot = temp_path / "snapshot"
        if stub_env.pop("EXISTING_REQUEST", False):
            digest = hashlib.sha256(b"test-socket").hexdigest()
            (tmp_dir / f"herdr-compose.{digest}.{active_pane_id}").mkdir()
        overrides = {
            "PATH": f"{fake_bin}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": temp_dir,
            "TMPDIR": str(tmp_dir),
            "HERDR_LOG": str(log_path),
            "HERDR_SOCKET_PATH": "test-socket",
            "COMPOSE_SCRIPT": str(COMPOSE_SCRIPT),
            "EDITOR_EXIT_FILE": str(temp_path / "editor-exit"),
            "SPLIT_ENV": str(temp_path / "split-env"),
            "DRAFT": str(draft),
            "BEFORE_EDIT": str(before),
            "SNAPSHOT": str(snapshot),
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
            "draft": draft.read_text(),
            "before": before.read_text() if before.exists() else None,
            "snapshot": snapshot.read_text() if snapshot.exists() else None,
            "sent": send_path.read_text() if send_path.exists() else None,
            "editor_exit": (temp_path / "editor-exit").read_text() if (temp_path / "editor-exit").exists() else None,
            "leftover": sorted(p.name for p in tmp_dir.iterdir()),
        }


class TestHerdrComposeLaunch(unittest.TestCase):
    def test_splits_right_and_runs_edit_mode_for_source_pane(self):
        r = run_compose([])
        self.assertEqual(r["result"].returncode, 0, r["result"].stderr)
        self.assertTrue(any(call.startswith("pane split --pane w1:p1 --direction right --ratio 0.5 --focus --env ") for call in r["calls"]))
        edit_runs = [c for c in r["runs"] if "--edit" in c]
        self.assertEqual(len(edit_runs), 1)
        self.assertIn("herdr-compose-split.sh --edit w1:p1; exit", edit_runs[0])

    def test_splits_down_and_runs_edit_mode_for_source_pane(self):
        r = run_compose(["down"])
        self.assertEqual(r["result"].returncode, 0, r["result"].stderr)
        self.assertTrue(any(call.startswith("pane split --pane w1:p1 --direction down --ratio 0.5 --focus --env ") for call in r["calls"]))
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


class TestHerdrNativeEditor(unittest.TestCase):
    def test_round_trip_waits_for_editor_and_preserves_file_path(self):
        for agent, direction in (("codex", "right"), ("claude", "down"), ("gemini", "right")):
            with self.subTest(agent=agent):
                r = run_compose(
                    [direction], COMPOSE_AGENT=agent, NATIVE_EDITOR=1,
                    NVIM_CONTENT="編集後\n2行目",
                )
                self.assertEqual(r["result"].returncode, 0, r["result"].stderr)
                self.assertEqual(r["before"], "元の下書き\n2行目")
                self.assertEqual(r["draft"], "編集後\n2行目")
                expected_snapshot = "\x1b[0mConversation fixture" if agent == "claude" else None
                self.assertEqual(r["snapshot"], expected_snapshot)
                self.assertTrue(any(f"--direction {direction}" in line for line in r["calls"]))
                self.assertEqual(r["calls"].count("pane send-keys w1:p1"), 1)
                self.assertIsNone(r["sent"])
                self.assertEqual(r["leftover"], [])

    def test_native_editor_without_request_opens_neovim_inline(self):
        r = run_compose(["--native-editor", "draft with spaces.md"], NVIM_CONTENT="inline")
        self.assertEqual(r["result"].returncode, 0, r["result"].stderr)
        self.assertEqual(r["draft"], "inline")
        self.assertEqual(r["calls"], [])

    def test_unclaimed_request_times_out_without_touching_draft(self):
        r = run_compose([], COMPOSE_AGENT="gemini")
        self.assertEqual(r["result"].returncode, 1)
        self.assertEqual(r["draft"], "元の下書き\n2行目")
        self.assertEqual(r["runs"], [])
        self.assertEqual(r["leftover"], [])

    def test_duplicate_request_does_not_send_keys(self):
        r = run_compose([], COMPOSE_AGENT="codex", EXISTING_REQUEST=True)
        self.assertEqual(r["result"].returncode, 1)
        self.assertEqual(r["calls"], ["pane get w1:p1"])

    def test_editor_exit_code_reaches_cli(self):
        r = run_compose([], COMPOSE_AGENT="gemini", NATIVE_EDITOR=1, NVIM_EXIT=42)
        self.assertEqual(r["result"].returncode, 0, r["result"].stderr)
        self.assertEqual(r["editor_exit"], "42")
        self.assertEqual(r["leftover"], [])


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
