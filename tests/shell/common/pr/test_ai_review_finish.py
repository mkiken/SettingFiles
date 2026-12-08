import json
import os
import pty
import select
import signal
import time
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from support import REPO_ROOT, sanitized_env

SCRIPT = REPO_ROOT / "shell" / "common" / "pr" / "ai_review_finish.py"


class FinishTest(unittest.TestCase):
    """使い捨てのbare remote + cloneだけを相手にする（実リポジトリは触らない）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name).resolve()
        self.env = sanitized_env(
            GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
            GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
            GIT_CONFIG_GLOBAL="/dev/null", GIT_CONFIG_SYSTEM="/dev/null",
        )
        remote, self.main, self.worktree = base / "origin.git", base / "main", base / "review-wt"
        self.run_dir = base / "run"
        self.run_dir.mkdir()
        self.git(base, "init", "-q", "--bare", "-b", "main", str(remote))
        self.git(base, "clone", "-q", str(remote), str(self.main))
        (self.main / "a.txt").write_text("a\n")
        self.git(self.main, "add", "a.txt")
        self.git(self.main, "commit", "-q", "-m", "init")
        self.git(self.main, "push", "-q", "origin", "main")
        self.git(self.main, "switch", "-q", "-c", "pr-branch")
        self.git(self.main, "push", "-q", "origin", "pr-branch")
        self.git(self.main, "switch", "-q", "main")
        self.git(self.main, "worktree", "add", "-q", str(self.worktree), "pr-branch")
        (self.run_dir / "temp_worktree").write_text(f"{self.worktree}\npr-branch\n")
        self.write_json("merged.json", {"items": [{"id": 1}, {"id": 2}]})

    def git(self, cwd, *args):
        return subprocess.run(
            ["git", *args], cwd=cwd, env=self.env, check=True, capture_output=True, text=True
        ).stdout

    def write_json(self, name, payload):
        path = self.run_dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload), encoding="utf-8")

    def write_state(self, decisions):
        self.write_json("state.json", {
            "schema_version": 2,
            "items": {str(i): {"decision": d} for i, d in decisions.items()},
        })

    def run_script(self, mode="check"):
        return subprocess.run(
            ["python3", "-I", str(SCRIPT), mode, str(self.run_dir)],
            env=self.env, capture_output=True, text=True,
        )

    def assert_check(self, code, output_contains=""):
        result = self.run_script()
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        self.assertIn(output_contains, result.stdout)

    def test_no_marker_does_nothing(self):
        (self.run_dir / "temp_worktree").unlink()
        self.assert_check(3)

    def test_all_dismissed_with_clean_worktree(self):
        self.write_state({1: "dismiss", 2: "dismiss"})
        self.assert_check(0)

    def test_undecided_item_is_pending(self):
        self.write_state({1: "dismiss", 2: None})
        self.assert_check(1, "#2 None: 未判断")

    def test_fix_requires_terminal_fix_state(self):
        self.write_state({1: "fix", 2: "dismiss"})
        self.assert_check(1, "#1 fix:")  # fix_state.jsonが無い
        self.write_json("fix/fix_state.json", {"items": {"1": {"status": "pending"}}})
        self.assert_check(1, "#1 fix:")
        self.write_json("fix/fix_state.json", {"items": {"1": {"status": "fixed"}}})
        self.assert_check(0)

    def test_post_requires_post_state(self):
        self.write_state({1: "post", 2: "dismiss"})
        self.assert_check(1, "#1 post:")
        self.write_json("post/post_state.json", {"items": {"1": {"status": "posted"}}})
        self.assert_check(0)

    def test_consider_follows_approved_action(self):
        self.write_state({1: "consider", 2: "dismiss"})
        self.write_json("consider/consider_state.json", {"items": {"1": {"status": "draft", "action": None}}})
        self.assert_check(1, "#1 consider:")
        self.write_json("consider/consider_state.json", {"items": {"1": {"status": "approved", "action": "dismiss"}}})
        self.assert_check(0)
        self.write_json("consider/consider_state.json", {"items": {"1": {"status": "approved", "action": "fix"}}})
        self.assert_check(1, "#1 consider:")
        self.write_json("fix/fix_state.json", {"items": {"1": {"status": "fixed"}}})
        self.assert_check(0)

    def test_missing_or_invalid_state_is_pending(self):
        self.assert_check(1, "state.json")
        (self.run_dir / "state.json").write_text("{broken")
        self.assert_check(1, "state.json")

    def test_uncommitted_change_in_worktree_blocks(self):
        self.write_state({1: "dismiss", 2: "dismiss"})
        (self.worktree / "dirty.txt").write_text("x\n")
        self.assert_check(4, "未コミット")

    def test_unpushed_commit_in_worktree_blocks(self):
        self.write_state({1: "dismiss", 2: "dismiss"})
        (self.worktree / "c.txt").write_text("c\n")
        self.git(self.worktree, "add", "c.txt")
        self.git(self.worktree, "commit", "-q", "-m", "local")
        self.assert_check(4, "未push")

    def test_cleanup_without_server_removes_worktree(self):
        result = self.run_script("cleanup")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.worktree.exists())
        self.assertFalse((self.run_dir / "temp_worktree").exists())

    def test_cleanup_with_live_server_shuts_it_down(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("serve_review_report", SCRIPT.parent / "serve_review_report.py")
        serve = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(serve)
        server = serve.ReviewServer(self.run_dir, idle_timeout=60)
        server.write_server_info()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        result = self.run_script("cleanup")
        thread.join(timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(thread.is_alive(), "shutdownでサーバーが止まる")
        self.assertFalse(self.worktree.exists())

    def handoff_run(self):
        cache = self.main.parent / "cache"
        env = dict(self.env, AI_REVIEW_CACHE_ROOT=str(cache), AI_REVIEW_RUN_ID="20261208-0001")
        create = SCRIPT.parent / "ai_review_run_dir.sh"
        def run(*args):
            return subprocess.run(["bash", str(create), *args], cwd=self.main,
                                  env=env, check=True, capture_output=True, text=True).stdout.strip()
        source = Path(run("123"))
        (self.run_dir / "temp_worktree").rename(source / "temp_worktree")
        env["AI_REVIEW_RUN_ID"] = "20261208-0002"
        self.run_dir = Path(run("123", "--from-run", str(source)))
        self.write_json("merged.json", {"items": [{"id": 1}, {"id": 2}]})
        self.write_state({1: "dismiss", 2: "dismiss"})
        (self.run_dir / "report.html").write_text("report")

    def test_handoff_finish_checks_clean_dirty_and_unpushed(self):
        self.handoff_run()
        self.assert_check(0)
        dirty = self.worktree / "dirty.txt"
        dirty.write_text("x")
        self.assert_check(4, "未コミット")
        self.git(self.worktree, "add", "dirty.txt")
        self.git(self.worktree, "commit", "-q", "-m", "local")
        self.assert_check(4, "未push")

    def test_handoff_ctrl_c_prompts_and_respects_answer(self):
        self.handoff_run()
        for answer in ("n", "y"):
            master, slave = pty.openpty()
            proc = subprocess.Popen(
                ["python3", "-I", str(SCRIPT.parent / "serve_review_report.py"), str(self.run_dir)],
                stdin=slave, stdout=slave, stderr=slave, env=self.env, start_new_session=True,
            )
            os.close(slave)
            try:
                output = b""
                deadline = time.monotonic() + 10
                while b"http://" not in output and time.monotonic() < deadline:
                    if select.select([master], [], [], 1)[0]:
                        output += os.read(master, 4096)
                self.assertIn(b"http://", output)
                os.kill(proc.pid, signal.SIGINT)
                while b"[y/N]" not in output and time.monotonic() < deadline:
                    if select.select([master], [], [], 1)[0]:
                        output += os.read(master, 4096)
                self.assertIn(str(self.worktree).encode(), output)
                self.assertIn(b"[y/N]", output)
                os.write(master, (answer + "\n").encode())
                self.assertEqual(proc.wait(timeout=10), 0)
                self.assertEqual(self.worktree.exists(), answer == "n")
                self.assertEqual((self.run_dir / "temp_worktree").exists(), answer == "n")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                os.close(master)

    def test_bad_arguments(self):
        result = subprocess.run(["python3", "-I", str(SCRIPT)], capture_output=True, text=True)
        self.assertEqual(result.returncode, 2)


if __name__ == "__main__":
    unittest.main()
