import json
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO_ROOT, sanitized_env


SCRIPT = REPO_ROOT / "shell/herdr/herdr-fork-session.sh"
SESSION_ID = "00000000-0000-4000-8000-000000000000"
STUB = """#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

args = sys.argv[1:]
calls_path = Path(os.environ["CALLS"])
calls = [json.loads(line) for line in calls_path.read_text().splitlines()] if calls_path.exists() else []
with calls_path.open("a") as log:
    log.write(json.dumps(args) + "\\n")
if args[:2] == ["pane", "get"]:
    print(os.environ["PANE"])
elif args[:2] == ["tab", "create"]:
    print('{"result":{"root_pane":{"pane_id":"w1:p2"}}}')
elif args[:2] == ["pane", "wait-output"]:
    if not any(call[:2] == args[:2] for call in calls):
        sys.exit(1)
elif args[:2] == ["pane", "run"] and args[-1] == "_herdr_receive_launch":
    if os.environ["DROP_LAUNCH"] == "1" or calls.count(args) == 0:
        sys.exit(0)
    create = next(call for call in calls if call[:2] == ["tab", "create"])
    launch_dir = Path(create[-1].split("=", 1)[1])
    command = launch_dir / "command"
    Path(os.environ["EXECUTED"]).write_text(command.read_text())
    command.rename(launch_dir / "started")
elif args[:2] not in (["pane", "run"], ["pane", "send-keys"]):
    sys.exit(99)
"""


class TestHerdrForkSession(unittest.TestCase):
    def run_fork(self, agent, session_id=SESSION_ID, drop_launch=False, cwd_exists=True, workspace_id="w1"):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            stub = root / "fake-herdr"
            stub.write_text(STUB)
            stub.chmod(0o755)
            trap = root / "herdr"
            trap.write_text('#!/bin/sh\ntouch "$TRAP_TRACE"\nexit 99\n')
            trap.chmod(0o755)
            cwd = root / "project with spaces"
            if cwd_exists:
                cwd.mkdir()
            pane = {
                "agent": agent,
                "workspace_id": workspace_id,
                "foreground_cwd": str(cwd),
                "agent_session": {
                    "agent": agent, "source": f"herdr:{agent}", "kind": "id", "value": session_id,
                },
            }
            calls_path = root / "calls"
            trace = root / "trap-trace"
            symlink = root / SCRIPT.name
            symlink.symlink_to(SCRIPT)
            executed = root / "executed"
            result = subprocess.run(
                [str(symlink)],
                env=sanitized_env(
                    PATH=f"{root}:/usr/bin:/bin",
                    HERDR_BIN_PATH=str(stub),
                    HERDR_ACTIVE_PANE_ID="w1:p1",
                    CALLS=str(calls_path),
                    TRAP_TRACE=str(trace),
                    PANE=json.dumps({"result": {"pane": pane}}),
                    TMPDIR=str(root),
                    EXECUTED=str(executed),
                    DROP_LAUNCH=str(int(drop_launch)),
                    AI_REVIEW_POLL_COUNT="1",
                    AI_REVIEW_POLL_INTERVAL="0",
                ),
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertFalse(trace.exists())
            self.assertEqual(list(root.glob("herdr-launch.*")), [])
            calls = [json.loads(line) for line in calls_path.read_text().splitlines()]
            return result, calls, str(cwd), shlex.split(executed.read_text()) if executed.exists() else []

    def test_forks_after_shell_is_ready_and_retries_dropped_input(self):
        for agent, args in {
            "codex": ["fork", SESSION_ID],
            "claude": ["--resume", SESSION_ID, "--fork-session"],
        }.items():
            with self.subTest(agent=agent):
                result, calls, cwd, executed = self.run_fork(agent)
                self.assertEqual(result.returncode, 0, result.stderr)
                get, create, *launch = calls
                self.assertEqual(get, ["pane", "get", "w1:p1"])
                self.assertEqual(
                    create[:-1], ["tab", "create", "--workspace", "w1",
                                  "--cwd", cwd, "--focus", "--env"]
                )
                self.assertTrue(create[-1].startswith("SETTINGFILES_HERDR_LAUNCH="))
                self.assertEqual([call[:2] for call in launch], [
                    ["pane", "run"], ["pane", "wait-output"],
                    ["pane", "run"], ["pane", "wait-output"], ["pane", "send-keys"],
                    ["pane", "run"], ["pane", "send-keys"], ["pane", "run"],
                ])
                self.assertEqual(launch[-3], ["pane", "run", "w1:p2", "_herdr_receive_launch"])
                self.assertEqual(launch[-1], launch[-3])
                self.assertEqual(executed, ["command", agent, *args])

    def test_rejects_unsupported_agent_missing_or_invalid_id_and_unavailable_cwd(self):
        for agent, session_id, cwd_exists in [
            ("gemini", SESSION_ID, True),
            ("codex", None, True),
            ("claude", "--continue", True),
            ("claude", SESSION_ID, False),
        ]:
            with self.subTest(agent=agent, session_id=session_id, cwd_exists=cwd_exists):
                result, calls, _, _ = self.run_fork(agent, session_id, cwd_exists=cwd_exists)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("AI conversation fork:", result.stderr)
                self.assertEqual(calls, [["pane", "get", "w1:p1"]])

    def test_rejects_missing_workspace_id_before_creating_a_tab(self):
        result, calls, _, _ = self.run_fork("claude", workspace_id=None)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("AI conversation fork:", result.stderr)
        self.assertEqual(calls, [["pane", "get", "w1:p1"]])

    def test_missing_execution_marker_fails_and_leaves_the_new_tab_open(self):
        result, calls, _, executed = self.run_fork("codex", drop_launch=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("AI conversation fork:", result.stderr)
        self.assertEqual(calls.count(["pane", "run", "w1:p2", "_herdr_receive_launch"]), 3)
        self.assertNotIn("close", [call[1] for call in calls])
        self.assertEqual(executed, [])
