import json
import shlex
import subprocess
import unittest

from support import REPO_ROOT, sanitized_env


class CodexReviewAliasTest(unittest.TestCase):
    def test_launch_bypasses_hook_trust_and_preserves_arguments_and_exit_code(self):
        for command, arguments in (
            ("cx 'two words'", ["two words"]),
            ("cxs 'two words'", ["--model", "gpt-6.2-sol", "two words"]),
            ("cxa 'two words'", ["--model", "gpt-6.3-astra", "two words"]),
            ("cxt 'two words'", ["--model", "gpt-6.1-terra", "two words"]),
            ("cxseh 'two words'", ["--model", "gpt-6.2-sol", "-c", 'model_reasoning_effort="high"', "two words"]),
            ("cxaeh 'two words'", ["--model", "gpt-6.3-astra", "-c", 'model_reasoning_effort="high"', "two words"]),
            ("cxleh 'two words'", ["--model", "gpt-6-luna", "-c", 'model_reasoning_effort="high"', "two words"]),
            ("cxteh 'two words'", ["--model", "gpt-6.1-terra", "-c", 'model_reasoning_effort="high"', "two words"]),
            ("cxmx 'two words'", ["--model", "gpt-6.3-astra", "-c", 'model_reasoning_effort="high"', "two words"]),
            ("cxl 'two words'", ["--model", "gpt-6-luna", "two words"]),
            ("cxr 'session id'", ["resume", "session id"]),
            ("cxsr 'session id'", ["--model", "gpt-6.2-sol", "resume", "session id"]),
            ("cxar 'session id'", ["--model", "gpt-6.3-astra", "resume", "session id"]),
            ("cxtr 'session id'", ["--model", "gpt-6.1-terra", "resume", "session id"]),
            ("cxlr 'session id'", ["--model", "gpt-6-luna", "resume", "session id"]),

        ):
            for exit_code in (0, 7):
                with self.subTest(command=command, exit_code=exit_code):
                    script = f'''
source {shlex.quote(str(REPO_ROOT / "shell/zsh/alias/ai/codex.zsh"))}
no_notify() {{ "$@"; }}
homebrew_run() {{
    python3 -c 'import json,sys; print(json.dumps(sys.argv[1:]))' "$@"
    return {exit_code}
}}
{command}
'''
                    result = subprocess.run(
                        ["zsh", "-fc", script],
                        cwd=REPO_ROOT,
                        env=sanitized_env(),
                        capture_output=True,
                        text=True,
                        check=False,
                    )
                    self.assertEqual(result.returncode, exit_code, result.stderr)
                    self.assertEqual(
                        json.loads(result.stdout),
                        ["codex", "--dangerously-bypass-hook-trust", *arguments],
                    )

    def run_command(self, command, exit_code=0):
        script = f'''
source {shlex.quote(str(REPO_ROOT / "shell/zsh/alias/ai/codex.zsh"))}
cx() {{
    python3 -c 'import json,sys; print(json.dumps(sys.argv[1:]))' "$@"
    return {exit_code}
}}
{command}
'''
        return subprocess.run(
            ["zsh", "-fc", script],
            cwd=REPO_ROOT,
            env=sanitized_env(),
            capture_output=True,
            text=True,
            check=False,
        )

    def test_review_merge_uses_terra_high_and_preserves_exit_code(self):
        for exit_code in (0, 7):
            with self.subTest(exit_code=exit_code):
                result = self.run_command("cx-review-merge 'run with spaces'", exit_code)
                self.assertEqual(result.returncode, exit_code, result.stderr)
                self.assertEqual(json.loads(result.stdout), [
                    "--model", "gpt-6.1-terra", "-c", 'model_reasoning_effort="high"',
                    "--dangerously-bypass-approvals-and-sandbox", "$review-merge run with spaces",
                ])

    def test_review_post_selects_sol_and_passes_skill_arguments(self):
        for arguments, suffix in (
            ("", ""),
            ("'run with spaces' '1,3'", "run with spaces 1,3"),
        ):
            with self.subTest(arguments=arguments):
                result = self.run_command(f"cx-review-post {arguments}")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(
                    json.loads(result.stdout),
                    [
                        "--model", "gpt-6.2-sol",
                        "--dangerously-bypass-approvals-and-sandbox",
                        f"$review-post {suffix}",
                    ],
                )

    def test_review_post_preserves_codex_exit_code(self):
        result = self.run_command("cx-review-post", exit_code=7)
        self.assertEqual(result.returncode, 7)

    def test_migrated_workflows_use_cxs_without_reasoning_override(self):
        cases = (
            (
                "cx-pr-body 'two words'",
                ["--dangerously-bypass-approvals-and-sandbox"],
                "$pr-body PR #123 のbodyを生成して two words",
            ),
            (
                "cx-review-post 'run with spaces' '1,3'",
                ["--dangerously-bypass-approvals-and-sandbox"],
                "$review-post run with spaces 1,3",
            ),
            (
                "_cx-pr-comment-implement 'https://github.com/acme/widget/pull/42#discussion_r123' 'two words'",
                [],
                "$pr-comment-implement https://github.com/acme/widget/pull/42#discussion_r123 two words",
            ),
        )
        for command, flags, prompt in cases:
            for model in ("gpt-6.2-sol", "test-sol"):
                for exit_code in (0, 7):
                    with self.subTest(command=command, model=model, exit_code=exit_code):
                        setup = 'gh() { print -r -- 123; }\n'
                        # Trap Terra calls; replacing cxs proves callers share its model selection.
                        setup += 'cxt() { return 98; }\ncxteh() { return 99; }\n'
                        if model == "test-sol":
                            setup += 'cxs() { cx --model test-sol "$@"; }\n'
                        result = self.run_command(setup + command, exit_code=exit_code)
                        self.assertEqual(result.returncode, exit_code, result.stderr)
                        self.assertEqual(
                            json.loads(result.stdout),
                            ["--model", model, *flags, prompt],
                        )

    def test_review_fix_selects_sol_and_passes_skill_arguments(self):
        for arguments, suffix in (
            ("", ""),
            ("'run with spaces' '1,3'", "run with spaces 1,3"),
        ):
            with self.subTest(arguments=arguments):
                result = self.run_command(f"cx-review-fix {arguments}")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(
                    json.loads(result.stdout),
                    ["--model", "gpt-6.2-sol", f"$review-fix {suffix}"],
                )

    def test_review_fix_preserves_codex_exit_code(self):
        result = self.run_command("cx-review-fix", exit_code=7)
        self.assertEqual(result.returncode, 7)

    def test_audit_fix_selects_sol_and_passes_skill_arguments(self):
        for arguments, suffix in (("", ""), ("'run with spaces'", "run with spaces")):
            with self.subTest(arguments=arguments):
                result = self.run_command(f"cx-audit-fix {arguments}")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(
                    json.loads(result.stdout),
                    ["--model", "gpt-6.2-sol", f"$audit-fix {suffix}"],
                )

    def test_review_consider_arguments_and_exit_code(self):
        for arguments, suffix in (("", ""), ("'run with spaces'", "run with spaces")):
            for exit_code in (0, 7):
                with self.subTest(arguments=arguments, exit_code=exit_code):
                    result = self.run_command(f"cx-review-consider {arguments}", exit_code)
                    self.assertEqual(result.returncode, exit_code)
                    self.assertEqual(json.loads(result.stdout), [
                        "--model", "gpt-6.2-sol", f"$review-consider {suffix}",
                    ])
