import json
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

args = sys.argv[1:]
with open(os.environ["CALLS"], "a") as log:
    log.write(json.dumps(args) + "\\n")
if args[:2] == ["pane", "get"]:
    print(os.environ["PANE"])
elif args[:2] == ["pane", "split"]:
    print('{"result":{"pane":{"pane_id":"w1:p2"}}}')
elif args[:2] == ["agent", "start"]:
    sys.exit(int(os.environ["START_STATUS"]))
elif args[:2] != ["agent", "focus"]:
    sys.exit(99)
"""


class TestHerdrForkSession(unittest.TestCase):
    def run_fork(self, agent, session_id=SESSION_ID, start_status=0, cwd_exists=True):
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
                "foreground_cwd": str(cwd),
                "agent_session": {
                    "agent": agent, "source": f"herdr:{agent}", "kind": "id", "value": session_id,
                },
            }
            calls_path = root / "calls"
            trace = root / "trap-trace"
            result = subprocess.run(
                [str(SCRIPT)],
                env=sanitized_env(
                    PATH=f"{root}:/usr/bin:/bin",
                    HERDR_BIN_PATH=str(stub),
                    HERDR_ACTIVE_PANE_ID="w1:p1",
                    CALLS=str(calls_path),
                    TRAP_TRACE=str(trace),
                    PANE=json.dumps({"result": {"pane": pane}}),
                    START_STATUS=str(start_status),
                ),
                capture_output=True,
                text=True,
                timeout=10,
            )
            self.assertFalse(trace.exists())
            return result, [json.loads(line) for line in calls_path.read_text().splitlines()], str(cwd)

    def test_forks_the_active_session_and_focuses_the_new_pane(self):
        for agent, args in {
            "codex": ["fork", SESSION_ID],
            "claude": ["--resume", SESSION_ID, "--fork-session"],
        }.items():
            with self.subTest(agent=agent):
                result, calls, cwd = self.run_fork(agent)
                self.assertEqual(result.returncode, 0, result.stderr)
                get, split, start, focus = calls
                self.assertEqual(get, ["pane", "get", "w1:p1"])
                self.assertEqual(
                    split, ["pane", "split", "--pane", "w1:p1", "--direction", "right",
                            "--cwd", cwd, "--no-focus"]
                )
                self.assertEqual(start[:2], ["agent", "start"])
                self.assertEqual(start[3:], ["--kind", agent, "--pane", "w1:p2", "--", *args])
                self.assertEqual(focus, ["agent", "focus", "w1:p2"])

    def test_rejects_unsupported_agent_missing_or_invalid_id_and_unavailable_cwd(self):
        for agent, session_id, cwd_exists in [
            ("gemini", SESSION_ID, True),
            ("codex", None, True),
            ("claude", "--continue", True),
            ("claude", SESSION_ID, False),
        ]:
            with self.subTest(agent=agent, session_id=session_id, cwd_exists=cwd_exists):
                result, calls, _ = self.run_fork(agent, session_id, cwd_exists=cwd_exists)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("AI conversation fork:", result.stderr)
                self.assertEqual(calls, [["pane", "get", "w1:p1"]])

    def test_start_failure_leaves_new_pane_without_focusing_it(self):
        result, calls, _ = self.run_fork("codex", start_status=7)
        self.assertEqual(result.returncode, 7, result.stderr)
        self.assertEqual([call[:2] for call in calls],
                         [["pane", "get"], ["pane", "split"], ["agent", "start"]])
