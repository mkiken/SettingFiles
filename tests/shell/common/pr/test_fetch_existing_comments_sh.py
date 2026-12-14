import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO_ROOT, sanitized_env


SCRIPT = REPO_ROOT / "shell/common/pr/fetch_existing_comments.sh"
README = SCRIPT.with_name("README.md")

FAKE_GH = """#!/bin/bash
case "$*" in
  'repo view --json owner,name') echo '{"owner":{"login":"owner"},"name":"repo"}' ;;
  'api user --jq .login') echo reviewer ;;
  'api graphql '*) echo '[]' ;;
  'api repos/owner/repo/issues/1/comments --paginate')
    echo '[{"id":11,"body":"Issue comment","html_url":"https://github.example/owner/repo/pull/1#issuecomment-11"},{"id":12,"body":"Missing link"}]' ;;
  'api repos/owner/repo/pulls/1/reviews --paginate')
    echo '[{"id":21,"body":"Review body","html_url":"https://github.example/owner/repo/pull/1#pullrequestreview-21"}]' ;;
  'api repos/owner/repo/pulls/1/comments --paginate')
    echo '[{"id":31,"body":"Inline comment","html_url":"https://github.example/owner/repo/pull/1#discussion_r31"}]' ;;
  *) exit 1 ;;
esac
"""


class FetchExistingCommentsTest(unittest.TestCase):
    def test_comment_links_are_preserved_for_all_kinds(self):
        jq = shutil.which("jq")
        self.assertIsNotNone(jq, "jq is required by the comment fetcher")
        with tempfile.TemporaryDirectory() as directory:
            bin_dir = Path(directory)
            (bin_dir / "jq").symlink_to(jq)
            fake_gh = bin_dir / "gh"
            fake_gh.write_text(FAKE_GH)
            fake_gh.chmod(0o755)
            result = subprocess.run(
                ["/bin/bash", str(SCRIPT), "1"],
                env=sanitized_env(PATH=directory),
                capture_output=True,
                text=True,
            )

        self.assertEqual(result.returncode, 0, result.stderr)
        rows = [json.loads(line) for line in result.stdout.splitlines()]
        pr = "https://github.example/owner/repo/pull/1"
        self.assertEqual(
            [(row["id"], row["kind"], row["html_url"]) for row in rows],
            [
                (11, "issue", f"{pr}#issuecomment-11"),
                (12, "issue", None),
                (21, "review_summary", f"{pr}#pullrequestreview-21"),
                (31, "inline", f"{pr}#discussion_r31"),
            ],
        )
        self.assertEqual(rows[1]["body"], "Missing link")

    def test_output_schema_documents_nullable_link(self):
        self.assertIn(r"| `html_url` | string\|null |", README.read_text())
