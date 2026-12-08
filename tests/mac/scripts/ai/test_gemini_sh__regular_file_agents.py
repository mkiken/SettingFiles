import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO_ROOT, sanitized_env


SCRIPT = REPO_ROOT / "mac/scripts/ai/gemini.sh"
PR_DIMENSIONS = ("bugs", "claims", "design", "history", "performance", "security", "tests")
AUDIT_DIMENSIONS = ("default", "conflict", "overlap", "patch", "ambiguity", "concise")
ROLES = (
    tuple(f"pr-reviewer-{dimension}" for dimension in PR_DIMENSIONS)
    + ("pr-review-verifier",)
    + tuple(f"config-auditor-{dimension}" for dimension in AUDIT_DIMENSIONS)
    + ("audit-fix-considerer", "audit-fix-designer", "audit-fix-implementer")
)


class GeminiRegularFileAgentsTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "repo/ai/gemini/agents"
        self.source.mkdir(parents=True)
        self.destination = self.root / "home/.gemini/agents"
        self.destination.mkdir(parents=True)
        for role in ROLES:
            name = f"{role}.md"
            (self.source / name).write_bytes((REPO_ROOT / "ai/gemini/agents" / name).read_bytes())

    def install(self):
        return subprocess.run(
            ["zsh", "-c", 'Repo="$4/"; source "$3"; Repo="$1/"; HOME="$2"; setup_gemini_regular_file_agents',
             "test", str(self.root / "repo"), str(self.root / "home"), str(SCRIPT), str(REPO_ROOT)],
            env=sanitized_env(), text=True, capture_output=True,
        )

    def test_managed_links_become_regular_files(self):
        for source in self.source.iterdir():
            (self.destination / source.name).symlink_to(source)
        result = self.install()
        self.assertEqual(result.returncode, 0, result.stderr)
        for source in self.source.iterdir():
            destination = self.destination / source.name
            self.assertFalse(destination.is_symlink())
            self.assertTrue(destination.is_file())
            self.assertEqual(destination.read_bytes(), source.read_bytes())

    def test_unchanged_file_stays_and_changed_source_syncs(self):
        self.assertEqual(self.install().returncode, 0)
        for role in ROLES:
            with self.subTest(role=role):
                source = self.source / f"{role}.md"
                destination = self.destination / source.name
                before = destination.stat()
                self.assertEqual(self.install().returncode, 0)
                self.assertEqual(destination.stat().st_mtime_ns, before.st_mtime_ns)
                self.assertEqual(destination.stat().st_ino, before.st_ino)
                source.write_text(source.read_text() + chr(10) + "<!-- changed generation -->" + chr(10))
                self.assertEqual(self.install().returncode, 0)
                self.assertEqual(destination.read_bytes(), source.read_bytes())

    def test_invalid_source_preserves_all_destinations(self):
        self.assertEqual(self.install().returncode, 0)
        before = {p.name: p.read_bytes() for p in self.destination.iterdir()}
        (self.source / "pr-review-verifier.md").write_text("---" + chr(10) + "name: changed" + chr(10) + "---" + chr(10))
        result = self.install()
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual({p.name: p.read_bytes() for p in self.destination.iterdir()}, before)

    def test_unexpected_destinations_are_preserved(self):
        custom = self.destination / "pr-review-verifier.md"
        foreign = self.root / "other.md"
        foreign.write_text("---" + chr(10) + "name: other" + chr(10) + "---" + chr(10))
        for setup in (
            lambda: custom.write_text("---" + chr(10) + "name: custom" + chr(10) + "---" + chr(10)),
            lambda: custom.symlink_to(foreign),
            lambda: custom.mkdir(),
        ):
            with self.subTest():
                if custom.is_symlink() or custom.is_file():
                    custom.unlink()
                elif custom.is_dir():
                    custom.rmdir()
                setup()
                self.assertNotEqual(self.install().returncode, 0)
                self.assertEqual(list(self.destination.iterdir()), [custom])

    def test_entrypoints_exclude_agents_from_symlink_loop_and_use_return_in_update(self):
        init_text = (REPO_ROOT / "mac/initialization/ai/gemini.sh").read_text(encoding="utf-8")
        update_text = (REPO_ROOT / "mac/updates/gemini.sh").read_text(encoding="utf-8")
        self.assertIn("setup_gemini_regular_file_agents || exit 1", init_text)
        self.assertIn("setup_gemini_regular_file_agents || return 1", update_text)
        for text in (init_text, update_text):
            self.assertIn("for item in commands hooks policies; do", text)
            self.assertNotIn("for item in agents commands hooks policies; do", text)


if __name__ == "__main__":
    unittest.main()
