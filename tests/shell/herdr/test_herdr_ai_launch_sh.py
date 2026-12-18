import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO_ROOT

LAUNCH_SCRIPT = REPO_ROOT / "shell/herdr/herdr-ai-launch.sh"

SPLIT_CALL = "pane split --pane w1:p1 --direction right --ratio 0.5 --focus --cwd /work"
AGENT_WAIT_CALL = "agent wait w1:p9 --until idle --until done --timeout 60000"

HERDR_STUB = """#!/bin/bash
printf '%s\\n' "$*" >> "$HERDR_LOG"
case "$1 $2" in
  "pane split")
    for arg in "$@"; do
      case "$arg" in
        SETTINGFILES_HERDR_LAUNCH=*) printf '%s' "${arg#*=}" > "$HERDR_LOG.launch" ;;
      esac
    done
    if [[ "${SPLIT_EXIT:-0}" -ne 0 ]]; then
      exit "$SPLIT_EXIT"
    fi
    printf '%s' "$SPLIT_JSON"
    ;;
  "agent wait")
    if [[ -n "${AGENT_WAIT_DELAY:-}" ]]; then sleep "$AGENT_WAIT_DELAY"; fi
    # AI検出前は agent_not_found で即失敗する実挙動を、最初のN回だけ再現する
    wait_count=$(( $(cat "$AGENT_WAIT_COUNT_FILE" 2>/dev/null || echo 0) + 1 ))
    printf '%s' "$wait_count" > "$AGENT_WAIT_COUNT_FILE"
    if (( wait_count <= ${AGENT_WAIT_NOT_FOUND_COUNT:-0} )); then
      printf '%s' '{"error":{"code":"agent_not_found","message":"agent target w1:p9 not found"}}'
      exit 1
    fi
    if [[ "${AGENT_WAIT_EXIT:-0}" -ne 0 ]]; then
      printf '%s' "$AGENT_WAIT_ERROR"
      exit "$AGENT_WAIT_EXIT"
    fi
    exit 0
    ;;
  "pane run")
    if [[ "$4" == _herdr_receive_launch ]]; then
      launch_dir=$(cat "$HERDR_LOG.launch")
      /bin/cp "$launch_dir/command" "$HERDR_LOG.payload"
      /bin/mv "$launch_dir/command" "$launch_dir/started"
    fi
    ;;
  "pane wait-output"|"pane send-keys")
    exit 0
    ;;
esac
"""


def run_launch_script(
    args: list[str],
    *,
    split_exit: int = 0,
    split_json: str = '{"result":{"pane":{"pane_id":"w1:p9"}}}',
    agent_wait_exit: int = 0,
    agent_wait_not_found: int = 0,
    agent_wait_delay: str = "",
    detect_seconds: int = 30,
) -> tuple[subprocess.CompletedProcess, list[str]]:
    """PATH先頭にスタブherdrを置いてスクリプトを実行し、(結果, herdr呼び出しログ) を返す。"""
    with tempfile.TemporaryDirectory() as temp_dir:
        temp_path = Path(temp_dir)
        log_path = temp_path / "herdr_calls.log"
        wait_count_path = temp_path / "agent_wait_count"
        fake_bin = temp_path / "fake_bin"
        fake_bin.mkdir()
        stub = fake_bin / "herdr"
        stub.write_text(HERDR_STUB)
        stub.chmod(0o755)

        env = {
            "PATH": f"{fake_bin}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            "HOME": temp_dir,
            "HERDR_LOG": str(log_path),
            "SPLIT_EXIT": str(split_exit),
            "SPLIT_JSON": split_json,
            "AGENT_WAIT_EXIT": str(agent_wait_exit),
            "AGENT_WAIT_NOT_FOUND_COUNT": str(agent_wait_not_found),
            "AGENT_WAIT_DELAY": agent_wait_delay,
            "AGENT_WAIT_COUNT_FILE": str(wait_count_path),
            "AGENT_WAIT_ERROR": '{"error":{"code":"timeout","message":"timed out waiting for agent status"}}',
            # 待ち時間を潰すための上書き（本番の既定は 0.3 秒 / 30 秒）
            "HERDR_AI_LAUNCH_POLL_INTERVAL": "0.05",
            "HERDR_AI_LAUNCH_DETECT_SECONDS": str(detect_seconds),
        }
        result = subprocess.run(
            ["bash", str(LAUNCH_SCRIPT), *args],
            cwd=REPO_ROOT,
            env=env,
            text=True,
            capture_output=True,
            check=False,
        )
        calls = log_path.read_text().splitlines() if log_path.exists() else []
        payload = log_path.with_suffix(".log.payload")
        if payload.exists():
            assert payload.read_text() == args[2] + "\n"
        return result, calls


class HerdrAiLaunchTest(unittest.TestCase):
    def test_success_splits_runs_command_waits_idle_and_prints_pane_id(self):
        result, calls = run_launch_script(["w1:p1", "/work", "cxs"])

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "w1:p9\n")
        self.assertTrue(calls[0].startswith(SPLIT_CALL + " --env SETTINGFILES_HERDR_LAUNCH="))
        # 共有ヘルパーの ctrl+u で行バッファを空にしてから本命コマンドを投入する
        self.assertLess(calls.index("pane send-keys w1:p9 ctrl+u"), calls.index("pane run w1:p9 _herdr_receive_launch"))
        self.assertEqual(calls[-2:], ["pane run w1:p9 _herdr_receive_launch", AGENT_WAIT_CALL])

    def test_command_with_quoted_effort_argument_is_passed_as_one_line(self):
        command = """cxa -c 'model_reasoning_effort="high"'"""
        result, calls = run_launch_script(["w1:p1", "/work", command])

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("pane run w1:p9 _herdr_receive_launch", calls)

    def test_split_failure_does_not_run_command(self):
        result, calls = run_launch_script(["w1:p1", "/work", "cxs"], split_exit=1)

        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")
        self.assertFalse(any(c.startswith("pane run") for c in calls), calls)

    def test_split_result_without_pane_id_does_not_run_command(self):
        result, calls = run_launch_script(["w1:p1", "/work", "cxs"], split_json='{"result":{"pane":{}}}')

        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("pane_id", result.stderr)
        self.assertFalse(any(c.startswith("pane run") for c in calls), calls)

    def test_agent_wait_retries_until_agent_is_detected(self):
        # pane run 直後は AI 未検出で agent wait が即 agent_not_found になる（実機で再現した不具合）
        result, calls = run_launch_script(
            ["w1:p1", "/work", "cls"], agent_wait_not_found=2, agent_wait_delay="0.6"
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "w1:p9\n")
        self.assertEqual(calls.count(AGENT_WAIT_CALL), 3)

    def test_agent_never_detected_fails_with_reason_and_prints_nothing(self):
        result, calls = run_launch_script(
            ["w1:p1", "/work", "cls"], agent_wait_not_found=10_000, detect_seconds=1
        )

        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("w1:p9", result.stderr)
        self.assertIn("agent_not_found", result.stderr)
        self.assertGreater(calls.count(AGENT_WAIT_CALL), 1)

    def test_agent_wait_error_other_than_not_found_is_not_retried(self):
        result, calls = run_launch_script(["w1:p1", "/work", "cls"], agent_wait_exit=1)

        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("w1:p9", result.stderr)
        self.assertIn("timeout", result.stderr)
        self.assertEqual(calls.count(AGENT_WAIT_CALL), 1)

    def test_wrong_argument_count_is_usage_error_without_herdr_calls(self):
        result, calls = run_launch_script(["w1:p1", "/work"])

        self.assertEqual(result.returncode, 2)
        self.assertIn("usage", result.stderr)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
