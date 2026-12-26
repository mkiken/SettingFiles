import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO_ROOT, sanitized_env
SCRIPT = REPO_ROOT / "shell" / "common" / "pr" / "ai_review_run_dir.sh"


class AiReviewRunDirTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.work = base / "work"
        self.cache = base / "cache"
        self.bin = base / "bin"
        self.trash_log = base / "trash.log"
        self.work.mkdir()
        self.bin.mkdir()
        # trashスタブ: 呼び出しをログに追記し、実体をmvで退避する(rm系は使わない)
        trash_stub = self.bin / "trash"
        trash_stub.write_text(
            "#!/bin/bash\n"
            f'printf \'%s\\n\' "$@" >> "{self.trash_log}"\n'
            f'mkdir -p "{base}/trashed"\n'
            f'mv "$@" "{base}/trashed/"\n'
        )
        trash_stub.chmod(trash_stub.stat().st_mode | stat.S_IEXEC)
        subprocess.run(["git", "init", "-q"], cwd=self.work, check=True)

    def run_script(self, *args, remote="git@github.com:owner/repo.git", run_id="20260726-0000"):
        subprocess.run(
            ["git", "remote", "remove", "origin"],
            cwd=self.work, capture_output=True,
        )
        subprocess.run(
            ["git", "remote", "add", "origin", remote],
            cwd=self.work, check=True,
        )
        env = sanitized_env(
            PATH=f"{self.bin}:{os.environ['PATH']}",
            AI_REVIEW_CACHE_ROOT=str(self.cache),
            AI_REVIEW_RUN_ID=run_id,
        )
        return subprocess.run(
            ["bash", str(SCRIPT), *args],
            cwd=self.work, env=env, capture_output=True, text=True,
        )

    def test_create_outputs_run_dir_and_latest_link(self):
        result = self.run_script("123")
        self.assertEqual(result.returncode, 0, result.stderr)
        run_dir = Path(result.stdout.strip())
        self.assertTrue(run_dir.is_dir())
        self.assertEqual(run_dir.name, "20260726-0000")
        self.assertEqual(run_dir.parent.name, "pr-123")
        self.assertEqual(run_dir.parent.parent.name, "owner__repo")
        latest = run_dir.parent / "latest"
        self.assertTrue(latest.is_symlink())
        self.assertEqual(os.readlink(latest), "20260726-0000")

    def test_repo_slug_parsing(self):
        cases = [
            ("git@github.com:owner/repo.git", "owner__repo"),
            ("https://github.com/owner/repo.git", "owner__repo"),
            ("https://github.com/owner/repo", "owner__repo"),
            ("ssh://git@github.com/owner/repo.git", "owner__repo"),
        ]
        for index, (remote, expected) in enumerate(cases):
            with self.subTest(remote=remote):
                result = self.run_script("7", remote=remote, run_id=f"20260726-{index:04d}")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"/{expected}/pr-7/", result.stdout)

    def test_latest_resolves_newest_run(self):
        self.run_script("123", run_id="20260726-0000")
        self.run_script("123", run_id="20260726-0100")
        result = self.run_script("--latest", "123")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.strip().endswith("pr-123/20260726-0100"))

    def test_latest_fails_when_no_runs(self):
        result = self.run_script("--latest", "999")
        self.assertNotEqual(result.returncode, 0)

    def test_retention_trashes_only_beyond_keep(self):
        # 境界値: keep=5 に対して 4, 5, 7 ラン
        cases = [(4, 0), (5, 0), (7, 2)]
        for total, expected_trashed in cases:
            with self.subTest(total=total):
                if self.trash_log.exists():
                    self.trash_log.unlink()
                for i in range(total):
                    self.run_script(str(1000 + total), run_id=f"20260726-{i:04d}")
                trashed = (
                    self.trash_log.read_text().strip().splitlines()
                    if self.trash_log.exists() else []
                )
                self.assertEqual(len(trashed), expected_trashed)
                if expected_trashed:
                    # 最古のランから順にtrashされる
                    self.assertTrue(trashed[0].endswith("20260726-0000"))

    def test_handoff_moves_marker_and_preserves_results(self):
        source = Path(self.run_script("123", run_id="20260726-0001").stdout.strip())
        (source / "temp_worktree").write_text("/tmp/example worktree\nfeature\n")
        (source / "codex.md").write_text("findings")
        result = self.run_script("123", "--from-run", str(source), run_id="20260726-0002")
        self.assertEqual(result.returncode, 0, result.stderr)
        target = Path(result.stdout.strip())
        self.assertEqual((target / "temp_worktree").read_text(), "/tmp/example worktree\nfeature\n")
        self.assertFalse((source / "temp_worktree").exists())
        self.assertEqual((source / "codex.md").read_text(), "findings")

    def test_handoff_without_marker_and_other_pr_rejected(self):
        source = Path(self.run_script("123", run_id="20260726-0001").stdout.strip())
        result = self.run_script("123", "--from-run", str(source), run_id="20260726-0002")
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.run_script("124", "--from-run", str(source), run_id="20260726-0003")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.cache / "owner__repo" / "pr-124" / "latest").exists())

    def test_collision_preserves_marker_and_latest(self):
        source = Path(self.run_script("123", run_id="20260726-0001").stdout.strip())
        (source / "temp_worktree").write_text("/tmp/example\nbranch\n")
        result = self.run_script("123", "--from-run", str(source), run_id="20260726-0001")
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue((source / "temp_worktree").exists())
        self.assertEqual(os.readlink(source.parent / "latest"), source.name)

    def test_retention_preserves_source_and_marked_runs(self):
        source = Path(self.run_script("123", run_id="20260726-0000").stdout.strip())
        (source / "temp_worktree").write_text("/tmp/a\na\n")
        other = Path(self.run_script("123", run_id="20260726-0001").stdout.strip())
        (other / "temp_worktree").write_text("/tmp/b\nb\n")
        for i in range(2, 6):
            self.run_script("123", run_id=f"20260726-{i:04d}")
        result = self.run_script("123", "--from-run", str(source), run_id="20260726-0006")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(source.is_dir())
        self.assertTrue((other / "temp_worktree").exists())
        self.assertTrue((Path(result.stdout.strip()) / "temp_worktree").exists())

    def test_move_failure_preserves_source_and_latest(self):
        source = Path(self.run_script("123", run_id="20260726-0001").stdout.strip())
        (source / "temp_worktree").write_text("/tmp/example\nbranch\n")
        stub = self.bin / "mv"
        stub.write_text("#!/bin/bash\nexit 1\n")
        stub.chmod(0o755)
        result = self.run_script("123", "--from-run", str(source), run_id="20260726-0002")
        self.assertNotEqual(result.returncode, 0)
        self.assertTrue((source / "temp_worktree").exists())
        self.assertEqual(os.readlink(source.parent / "latest"), source.name)

    def test_latest_failure_reports_record_location(self):
        source = Path(self.run_script("123", run_id="20260726-0001").stdout.strip())
        (source / "temp_worktree").write_text("/tmp/example\nbranch\n")
        stub = self.bin / "ln"
        stub.write_text("#!/bin/bash\nexit 1\n")
        stub.chmod(0o755)
        result = self.run_script("123", "--from-run", str(source), run_id="20260726-0002")
        target = source.parent / "20260726-0002"
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(str(target), result.stderr)
        self.assertTrue((target / "temp_worktree").exists())
        self.assertFalse((source / "temp_worktree").exists())

    def test_missing_pr_number_fails(self):
        result = self.run_script()
        self.assertNotEqual(result.returncode, 0)

    SHA_A = "a" * 40
    SHA_B = "b" * 40

    def test_self_reviewed_returns_only_records_of_the_same_commit(self):
        for sha, kind in ((self.SHA_A, "self-review"), (self.SHA_B, "self-review"),
                          (self.SHA_A, "self-review-subagents")):
            result = self.run_script("--mark-self-reviewed", "123", sha, kind)
            self.assertEqual(result.returncode, 0, result.stderr)
        result = self.run_script("--self-reviewed", "123", self.SHA_A)
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = [line.split("\t") for line in result.stdout.splitlines()]
        self.assertEqual([row[:2] for row in rows],
                         [[self.SHA_A, "self-review"], [self.SHA_A, "self-review-subagents"]])
        for row in rows:
            self.assertRegex(row[2], r"^\d{4}-\d\d-\d\d \d\d:\d\d$")

    def test_self_reviewed_is_empty_success_without_matching_record(self):
        for marked in (False, True):
            with self.subTest(marked=marked):
                if marked:
                    self.run_script("--mark-self-reviewed", "123", self.SHA_B, "self-review")
                result = self.run_script("--self-reviewed", "123", self.SHA_A)
                self.assertEqual((result.returncode, result.stdout), (0, ""), result.stderr)

    def test_mark_self_reviewed_rejects_invalid_values_without_writing(self):
        for args in (("abc123", "self-review"), (self.SHA_A, "self review"),
                     (self.SHA_A, ""), (self.SHA_A + "\n", "self-review"), (self.SHA_A,)):
            with self.subTest(args=args):
                result = self.run_script("--mark-self-reviewed", "123", *args)
                self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse(self.cache.exists())

    def test_self_review_records_survive_run_pruning(self):
        self.run_script("--mark-self-reviewed", "123", self.SHA_A, "self-review")
        for i in range(7):
            result = self.run_script("123", run_id=f"20260726-000{i}")
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.trash_log.exists())
        self.assertIn("self-review", self.run_script("--self-reviewed", "123", self.SHA_A).stdout)

    def last_reviewed(self, ai):
        result = self.run_script("--last-reviewed", "123", ai)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def test_last_reviewed_returns_the_newest_commit_of_the_same_ai(self):
        cases = [
            ("記録なし", None, ""),
            ("他のAIの記録だけ", (self.SHA_B, "codex"), ""),
            ("自分の記録", (self.SHA_A, "claude"), self.SHA_A),
            ("後の記録を優先", (self.SHA_B, "claude"), self.SHA_B),
            ("他のAIは影響しない", (self.SHA_A, "gemini"), self.SHA_B),
        ]
        for name, record, expected in cases:
            with self.subTest(name):
                if record:
                    result = self.run_script("--mark-reviewed", "123", *record)
                    self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.last_reviewed("claude"), expected)

    def test_reviewed_commands_reject_invalid_arguments_without_writing(self):
        cases = [
            ("--mark-reviewed", "123", "abc123", "claude"),
            ("--mark-reviewed", "123", self.SHA_A, "other"),
            ("--mark-reviewed", "123", self.SHA_A),
            ("--last-reviewed", "123", "other"),
            ("--last-reviewed", "123"),
        ]
        for args in cases:
            with self.subTest(args=args):
                result = self.run_script(*args)
                self.assertEqual(result.returncode, 2, result.stderr)
        # 引数不足がランの新規作成に流れないことも確認する
        self.assertFalse(self.cache.exists())

    def test_reviewed_records_survive_run_pruning(self):
        self.run_script("--mark-reviewed", "123", self.SHA_A, "claude")
        for i in range(7):
            result = self.run_script("123", run_id=f"20260726-000{i}")
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(self.trash_log.exists())
        self.assertEqual(self.last_reviewed("claude"), self.SHA_A)


if __name__ == "__main__":
    unittest.main()
