import re
import subprocess
import unittest
from pathlib import Path


from support import REPO_ROOT
CLAUDE_ALIASES = REPO_ROOT / "shell/zsh/alias/ai/claude.zsh"
CODEX_ALIASES = REPO_ROOT / "shell/zsh/alias/ai/codex.zsh"
CLAUDE_COMMON = REPO_ROOT / "shell/common/alias/claude.sh"
GEMINI_ALIASES = REPO_ROOT / "shell/zsh/alias/ai/gemini.zsh"


def run_zsh(script: str, command: str) -> list[str]:
    """Run an alias after sourcing it and return the stubbed CLI arguments."""
    result = subprocess.run(
        ["zsh", "-fc", script],
        cwd=REPO_ROOT,
        env={
            "PATH": "/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
            "TEST_COMMAND": command,
        },
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        raise AssertionError(result.stderr)
    return [match.group(1) for match in re.finditer(r"^<(.*)>$", result.stdout, re.MULTILINE)]


# _ai_pci_route（shell/zsh/filter/ai.zsh）はHerdr外では実装関数をそのまま呼ぶ。
# ルーティング自体はtest_ai_zsh__pci_route.pyが検証するため、ここでは素通しにする。
PCI_ROUTE_PASSTHROUGH = '_ai_pci_route() { local impl_func="$1"; shift; "$impl_func" "$@"; }'


def run_claude_alias(command: str) -> list[str]:
    return run_zsh(
        f'''source "{CLAUDE_ALIASES}"
no_notify() {{ printf '<%s>\\n' "$@"; }}
{PCI_ROUTE_PASSTHROUGH}
eval "$TEST_COMMAND"''',
        command,
    )


def run_codex_alias(command: str) -> list[str]:
    return run_zsh(
        f'''source "{CODEX_ALIASES}"
cx() {{ printf '<%s>\\n' "$@"; }}
source "{REPO_ROOT / 'shell/zsh/alias/ai/ai.zsh'}"
{PCI_ROUTE_PASSTHROUGH}
eval "$TEST_COMMAND"''',
        command,
    )


def run_codex_command(command: str) -> list[str]:
    return run_zsh(
        f'''source "{CODEX_ALIASES}"
no_notify() {{ printf '<%s>\\n' "$@"; }}
remove_tmux_window_icon() {{ :; }}
eval "$TEST_COMMAND"''',
        command,
    )


def run_gemini_command(command: str) -> list[str]:
    return run_zsh(
        f'''source "{GEMINI_ALIASES}"
no_notify() {{ printf '<%s>\\n' "$@"; }}
eval "$TEST_COMMAND"''',
        command,
    )


def frontmatter_value(path: Path, field: str) -> str:
    match = re.search(rf"^{re.escape(field)}: ?(.+)$", path.read_text(encoding="utf-8"), re.MULTILINE)
    if match is None:
        raise AssertionError(f"{field} is missing from {path}")
    return match.group(1).strip().strip('"')


def toml_header_value(path: Path, field: str) -> str:
    match = re.search(
        rf'^{re.escape(field)} = "([^"]+)"$', path.read_text(encoding="utf-8"), re.MULTILINE
    )
    if match is None:
        raise AssertionError(f"{field} is missing from {path}")
    return match.group(1)


def toml_header_has_field(path: Path, field: str) -> bool:
    return re.search(rf"^{re.escape(field)} = ", path.read_text(encoding="utf-8"), re.MULTILINE) is not None


class ClPrBodyPlanModeTest(unittest.TestCase):
    def test_cl_pr_body_starts_in_plan_mode_without_model_or_bypass_override(self):
        captured = run_claude_alias("gh() { echo 123; }; cl-pr-body extra")

        self.assertEqual(
            captured[:4],
            ["claude", "--allow-dangerously-skip-permissions", "--permission-mode", "plan"],
        )
        self.assertNotIn("--model", captured)
        self.assertNotIn("--dangerously-skip-permissions", captured)
        self.assertEqual(captured[-1], "/pr-body 123 extra")


class ClReviewPostFixAliasTest(unittest.TestCase):
    def test_cl_review_consider_uses_sonnet(self):
        for argument in ("", "'run with spaces'"):
            captured = run_claude_alias(f"cl-review-consider {argument}")
            self.assertEqual(captured[captured.index("--model") + 1], "sonnet")
            self.assertNotIn("--dangerously-skip-permissions", captured)
            self.assertEqual(captured[-1], f"/review-consider {argument.strip(chr(39))}")

    def test_cl_review_post_uses_sonnet(self):
        captured = run_claude_alias("cl-review-post RUN")

        self.assertEqual(captured[captured.index("--model") + 1], "sonnet")
        self.assertIn("--dangerously-skip-permissions", captured)
        self.assertEqual(captured[-1], "/review-post RUN")

    def test_cl_review_merge_uses_sonnet_at_high_effort(self):
        captured = run_claude_alias("cl-review-merge RUN")

        self.assertEqual(captured[captured.index("--model") + 1], "sonnet")
        self.assertEqual(captured[captured.index("--effort") + 1], "high")
        self.assertIn("--dangerously-skip-permissions", captured)
        self.assertEqual(captured[-1], "/review-merge RUN")

    def test_cl_review_fix_starts_in_plan_mode(self):
        captured = run_claude_alias("cl-review-fix RUN")

        # review-fixはclp経由。planモードのみでモデル・effortの上書きは無い。
        self.assertNotIn("--model", captured)
        self.assertNotIn("--effort", captured)
        self.assertEqual(captured[captured.index("--permission-mode") + 1], "plan")
        self.assertNotIn("--dangerously-skip-permissions", captured)
        self.assertEqual(captured[-1], "/review-fix RUN")

    def test_cl_audit_fix_starts_in_plan_mode(self):
        captured = run_claude_alias("cl-audit-fix RUN")

        self.assertNotIn("--model", captured)
        self.assertEqual(captured[captured.index("--permission-mode") + 1], "plan")
        self.assertNotIn("--dangerously-skip-permissions", captured)
        self.assertEqual(captured[-1], "/audit-fix RUN")


class ClaudeResumeAliasTest(unittest.TestCase):
    def test_model_resume_aliases_forward_arguments(self):
        for command, model in (("clsr", "sonnet"), ("clhr", "haiku")):
            with self.subTest(command=command):
                self.assertEqual(
                    run_claude_alias(f"{command} 'session id'"),
                    ["claude", "--allow-dangerously-skip-permissions", "--model", model, "--resume", "session id"],
                )


class PrCommentImplementAliasTest(unittest.TestCase):
    URL = "https://github.com/acme/widget/pull/42#discussion_r123"
    EXTRA = "fix only the failing path"

    ALIASES = (
        ("cl-pr-comment-implement", "_cl-pr-comment-implement", "light"),
        ("cl-pci", "_cl-pr-comment-implement", "light"),
        ("clmx-pr-comment-implement", "_clmx-pr-comment-implement", "high"),
        ("clmx-pci", "_clmx-pr-comment-implement", "high"),
        ("cx-pr-comment-implement", "_cx-pr-comment-implement", "sol"),
        ("cx-pci", "_cx-pci", "light"),
        ("cxeh-pci", "_cxeh-pci", "default-high"),
        ("cxs-pci", "_cx-pr-comment-implement", "sol"),
        ("cxmx-pr-comment-implement", "_cxmx-pr-comment-implement", "high"),
        ("cxmx-pci", "_cxmx-pr-comment-implement", "high"),
    )

    def test_all_public_aliases_retain_noglob_and_dispatch_policy(self):
        claude_aliases = CLAUDE_ALIASES.read_text(encoding="utf-8")
        codex_aliases = CODEX_ALIASES.read_text(encoding="utf-8")

        for alias, helper, tier in self.ALIASES:
            with self.subTest(alias=alias):
                aliases = claude_aliases if alias.startswith("cl") else codex_aliases
                self.assertIn(f"alias {alias}='noglob _ai_pci_route {helper}'", aliases)

                captured = (
                    run_claude_alias(f'{alias} "{self.URL}" "{self.EXTRA}"')
                    if alias.startswith("cl")
                    else run_codex_alias(f'{alias} "{self.URL}" "{self.EXTRA}"')
                )
                prompt_prefix = "/" if alias.startswith("cl") else "$"
                prompt = f"{prompt_prefix}pr-comment-implement {self.URL} {self.EXTRA}"

                self.assertEqual(captured[-1], prompt)
                self.assertEqual(captured.count(prompt), 1)
                if alias.startswith("cl"):
                    self.assertEqual(captured[:2], ["claude", "--allow-dangerously-skip-permissions"])
                    if tier == "light":
                        # cl-pciはclp経由。planモードのみでモデル・effortの上書きは無い。
                        self.assertNotIn("--model", captured)
                        self.assertNotIn("--effort", captured)
                        self.assertEqual(captured[2:4], ["--permission-mode", "plan"])
                    else:
                        # clmx-pciはclmxp経由（cloeh -> planモード）。
                        self.assertEqual(
                            captured[2:8],
                            ["--model", "opus", "--effort", "high", "--permission-mode", "plan"],
                        )
                else:
                    if tier == "light":
                        self.assertNotIn("--model", captured)
                        self.assertNotIn("-c", captured)
                    elif tier == "default-high":
                        self.assertNotIn("--model", captured)
                        self.assertEqual(captured[:2], ["-c", 'model_reasoning_effort="high"'])
                    elif tier == "sol":
                        self.assertEqual(captured[:2], ["--model", "gpt-6.2-sol"])
                        # Sol workflows inherit the user's reasoning setting.
                        self.assertNotIn("-c", captured)
                    else:
                        self.assertEqual(captured[:2], ["--model", "gpt-6.3-astra"])
                        self.assertEqual(captured[2:4], ["-c", 'model_reasoning_effort="high"'])


class CodexModelSelectionTest(unittest.TestCase):
    def test_commands_select_the_expected_model(self):
        cases = (
            ("cx task", ["task"]),
            ("cx --model custom-model task", ["--model", "custom-model", "task"]),
            ("cx --model=custom-model task", ["--model=custom-model", "task"]),
            ("cx -m custom-model task", ["-m", "custom-model", "task"]),
            ("cx", []),
            ("cx 'two words'", ["two words"]),
            ("cxr --last", ["resume", "--last"]),
            ("cxs task", ["--model", "gpt-6.2-sol", "task"]),
            ("cxa task", ["--model", "gpt-6.3-astra", "task"]),
            ("cxt task", ["--model", "gpt-6.1-terra", "task"]),
            (
                "cxteh task",
                ["--model", "gpt-6.1-terra", "-c", 'model_reasoning_effort="high"', "task"],
            ),
            ("cxl task", ["--model", "gpt-6-luna", "task"]),
            (
                "cxeh task",
                ["-c", 'model_reasoning_effort="high"', "task"],
            ),
            (
                "cxmx task",
                ["--model", "gpt-6.3-astra", "-c", 'model_reasoning_effort="high"', "task"],
            ),
        )

        for command, expected in cases:
            with self.subTest(command=command):
                captured = run_codex_command(command)
                self.assertEqual(
                    captured[:3], ["homebrew_run", "codex", "--dangerously-bypass-hook-trust"]
                )
                self.assertEqual(captured[3:], expected)


class ClaudeModelSelectionTest(unittest.TestCase):
    def test_commands_select_the_expected_model(self):
        cases = (
            ("clo task", "opus"),
            ("cls task", "sonnet"),
            ("clf task", "fable"),
            ("clh task", "haiku"),
        )

        for command, model in cases:
            with self.subTest(command=command):
                captured = run_claude_alias(command)
                self.assertEqual(
                    captured,
                    ["claude", "--allow-dangerously-skip-permissions", "--model", model, "task"],
                )

    def test_cleh_sets_high_effort_without_model(self):
        # モデルは settings の既定 (opusplan) に任せるため --model を渡さない
        self.assertEqual(
            run_claude_alias("cleh task"),
            ["claude", "--allow-dangerously-skip-permissions", "--effort", "high", "task"],
        )

    def test_high_effort_aliases_remain_explicit(self):
        cases = (
            ("cloeh task", "opus"),
            ("clseh task", "sonnet"),
            ("clfeh task", "fable"),
            ("clheh task", "haiku"),
            ("clmx task", "opus"),
        )

        for command, model in cases:
            with self.subTest(command=command):
                captured = run_claude_alias(command)
                self.assertEqual(
                    captured,
                    [
                        "claude",
                        "--allow-dangerously-skip-permissions",
                        "--model",
                        model,
                        "--effort",
                        "high",
                        "task",
                    ],
                )


class GeminiModelSelectionTest(unittest.TestCase):
    def test_commands_select_the_expected_model(self):
        cases = (
            ("gmh task", "gemini-4-hydrogen"),
            ("gmn task", "gemini-4-neon"),
            ("gmc task", "gemini-4-carbon"),
            ("gmmx task", "gemini-4-carbon"),
        )

        for command, model in cases:
            with self.subTest(command=command):
                captured = run_gemini_command(command)
                self.assertEqual(captured, ["homebrew_run", "gemini", "--approval-mode", "yolo", "--model", model, "task"])

    def test_workflow_commands_route_to_expected_gemini_models(self):
        cases = (
            ("gm-pr-review 123", "gemini-4-neon"),
            ("gmmx-pr-review 123", "gemini-4-carbon"),
            ("gm-pr-review-subagent 123", "gemini-4-hydrogen"),
            ("gm-pr-comment-review https://github.com/acme/widget/pull/42#discussion_r123", "gemini-4-neon"),
            ("gm-pcr https://github.com/acme/widget/pull/42#discussion_r123", "gemini-4-neon"),
            ("gm-pr-body 123", "gemini-4-hydrogen"),
            ("gm-pr-comment-implement https://github.com/acme/widget/pull/42#discussion_r123", "gemini-4-hydrogen"),
            ("gm-pci https://github.com/acme/widget/pull/42#discussion_r123", "gemini-4-hydrogen"),
            ("gm-web-summary https://example.com", "gemini-4-hydrogen"),
        )

        for command, model in cases:
            with self.subTest(command=command):
                captured = run_zsh(
                    f'''source "{GEMINI_ALIASES}"
source "{REPO_ROOT / 'shell/zsh/alias/ai/ai.zsh'}"
{PCI_ROUTE_PASSTHROUGH}
no_notify() {{ printf '<%s>\n' "$@"; }}
eval "$TEST_COMMAND"''',
                    command,
                )
                self.assertEqual(captured[captured.index("--model") + 1], model)


class AliasNamingTest(unittest.TestCase):
    def test_legacy_h_aliases_are_undefined(self):
        sources = (
            (CLAUDE_COMMON, r"(clhp|cloh|clsh)"),
            (CODEX_ALIASES, r"(cxh|cxhr|cxth)"),
            (GEMINI_ALIASES, r"(gmf|gmp|gml|gmfp|gmpp|gmlp|gmpr)"),
        )

        for path, aliases in sources:
            with self.subTest(path=path):
                self.assertNotRegex(
                    path.read_text(encoding="utf-8"),
                    rf"(?m)^({aliases})\\(\\)",
                )


class ReviewEntrypointEffortPolicyTest(unittest.TestCase):
    def test_claude_review_roles_use_the_expected_effort(self):
        cases = (
            # cl-pr-reviewは軽量版: effortは渡さず、settings.jsonのeffortLevel（medium）に任せる。
            ("cl-pr-review 123 focus on errors", "opus", None, "/pr-review 123 focus on errors"),
            ("clmx-pr-review 123 focus on errors", "opus", "high", "/pr-review 123 focus on errors"),
            # pr-review-subagentsはオーケストレーター専用（diff取得・並列起動・結果マージのみ）で
            # 実レビューはopus固定のサブエージェントが担うため、エイリアス側でsonnetを指定する。
            ("cl-pr-review-subagents 123 focus on errors", "sonnet", "high", "/pr-review-subagents 123 focus on errors"),
            ("cl-pcr https://github.com/acme/widget/pull/42#discussion_r123 focus", "opus", "high", "/pr-comment-review https://github.com/acme/widget/pull/42#discussion_r123 focus"),
        )

        for command, model, effort, prompt in cases:
            with self.subTest(command=command):
                captured = run_claude_alias(command)
                model_index = captured.index("--model")
                self.assertEqual(captured[model_index + 1], model)
                if effort is None:
                    self.assertNotIn("--effort", captured)
                else:
                    effort_index = captured.index("--effort")
                    self.assertEqual(captured[effort_index + 1], effort)
                self.assertEqual(captured[-1], prompt)
                self.assertNotIn("ultrathink", prompt)

    def test_launcher_owned_effort_skills_have_no_effort_frontmatter(self):
        # effortは起動alias側が持つ。skill側にも書くと二重指定になる。
        for name in ("pr-review", "pr-comment-review"):
            with self.subTest(skill=name):
                text = (REPO_ROOT / f"ai/claude/skills/{name}/SKILL.md").read_text(encoding="utf-8")
                frontmatter = text.split("---", 2)[1]
                self.assertNotRegex(frontmatter, r"(?m)^effort:")

    def test_pr_review_subagents_skill_has_no_model_frontmatter(self):
        # オーケストレーターのモデルは呼び出し元セッションに委ねる方針のため、
        # SKILL.mdでmodelを固定しないことをピンする（固定するとどのモデルから呼んでも上書きされる）。
        skill = REPO_ROOT / "ai/claude/skills/pr-review-subagents/SKILL.md"
        self.assertNotRegex(skill.read_text(encoding="utf-8"), r"(?m)^model: ?")

    def test_codex_pr_create_uses_sol_high_for_body(self):
        captured = run_zsh(
            f'''source "{CODEX_ALIASES}"
            cx() {{ printf '<%s>\\n' "$@"; }}
            br_fmt() {{ print main; }}
            gh() {{ [[ "$1 $2" == "pr view" ]] && print 123; return 0; }}
            pr_reviewer_reminder() {{ :; }}
            cx-pr-create title''',
            "",
        )
        self.assertEqual(captured[:4], ["--model", "gpt-6.2-sol", "-c", 'model_reasoning_effort="high"'])
        self.assertEqual(captured[-1], "$pr-body PR #123 のbodyを生成して")

    def test_codex_review_roles_use_the_expected_effort(self):
        cases = (
            # cx-pr-reviewは軽量版（Sol・medium）、cxmx-pr-reviewは従来のAstra・high。
            ("cx-pr-review 123 focus on errors", "gpt-6.2-sol", "medium", "$pr-review PR #123 をレビューして focus on errors"),
            ("cxmx-pr-review 123 focus on errors", "gpt-6.3-astra", "high", "$pr-review PR #123 をレビューして focus on errors"),
            ("cx-pr-review-subagent 123 focus on errors", "gpt-6.2-sol", "high", "$pr-review-subagents PR #123 をレビューして focus on errors"),
            ("cx-pcr https://github.com/acme/widget/pull/42#discussion_r123 focus", "gpt-6.2-sol", "medium", "$pr-comment-review https://github.com/acme/widget/pull/42#discussion_r123 focus"),
            ("cxs-pcr https://github.com/acme/widget/pull/42#discussion_r123 focus", "gpt-6.2-sol", "medium", "$pr-comment-review https://github.com/acme/widget/pull/42#discussion_r123 focus"),
            ("cx-pr-comment-review https://github.com/acme/widget/pull/42#discussion_r123 focus", "gpt-6.2-sol", "medium", "$pr-comment-review https://github.com/acme/widget/pull/42#discussion_r123 focus"),
        )

        for command, model, effort, prompt in cases:
            with self.subTest(command=command):
                captured = run_codex_alias(command)
                self.assertEqual(captured[:2], ["--model", model])
                self.assertEqual(captured[2:4], ["-c", f'model_reasoning_effort="{effort}"'])
                self.assertIn("--dangerously-bypass-approvals-and-sandbox", captured)
                self.assertEqual(captured[-1], prompt)


class SelfReviewAliasTest(unittest.TestCase):
    def test_claude_self_review_aliases(self):
        # 修正承認フローがあるため権限バイパスは付けない。
        cases = (
            ("cl-self-review focus", "opus", None, "/pr-self-review focus"),
            ("cl-self-review", "opus", None, "/pr-self-review"),
            ("cl-self-review-subagents focus", "sonnet", "high", "/pr-self-review-subagents focus"),
        )
        for command, model, effort, prompt in cases:
            with self.subTest(command=command):
                captured = run_claude_alias(command)
                self.assertEqual(captured[captured.index("--model") + 1], model)
                if effort is None:
                    self.assertNotIn("--effort", captured)
                else:
                    self.assertEqual(captured[captured.index("--effort") + 1], effort)
                self.assertNotIn("--dangerously-skip-permissions", captured)
                self.assertEqual(captured[-1], prompt)

    def test_codex_self_review_aliases(self):
        cases = (
            ("cx-self-review focus", "gpt-6.2-sol", None, "$pr-self-review focus"),
            ("cx-self-review-subagents focus", "gpt-6.1-terra", "high", "$pr-self-review-subagents focus"),
        )
        for command, model, effort, prompt in cases:
            with self.subTest(command=command):
                captured = run_codex_alias(command)
                self.assertEqual(captured[:2], ["--model", model])
                if effort is None:
                    self.assertNotIn("-c", captured)
                else:
                    self.assertEqual(captured[2:4], ["-c", f'model_reasoning_effort="{effort}"'])
                self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", captured)
                self.assertEqual(captured[-1], prompt)


class PrCommentImplementBatchAliasTest(unittest.TestCase):
    def test_claude_batch_aliases(self):
        cases = (
            ("cl-pr-comment-implement-batch focus", "/pr-comment-implement-batch focus"),
            ("cl-pcib focus", "/pr-comment-implement-batch focus"),
            ("cl-pcib", "/pr-comment-implement-batch"),
        )
        for command, prompt in cases:
            with self.subTest(command=command):
                captured = run_claude_alias(command)
                self.assertEqual(captured[captured.index("--model") + 1], "opus")
                self.assertNotIn("--effort", captured)
                self.assertNotIn("--dangerously-skip-permissions", captured)
                self.assertEqual(captured[-1], prompt)

    def test_codex_batch_aliases(self):
        for command in ("cx-pr-comment-implement-batch focus", "cx-pcib focus"):
            with self.subTest(command=command):
                captured = run_codex_alias(command)
                self.assertEqual(captured[:2], ["--model", "gpt-6.2-sol"])
                self.assertNotIn("-c", captured)
                self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", captured)
                self.assertEqual(captured[-1], "$pr-comment-implement-batch focus")


class PrCommentImplementBatchSelfAliasTest(unittest.TestCase):
    def test_claude_batch_self_aliases(self):
        cases = (
            ("cl-pr-comment-implement-batch-self focus", "/pr-comment-implement-batch-self focus"),
            ("cl-pcibs focus", "/pr-comment-implement-batch-self focus"),
            ("cl-pcibs", "/pr-comment-implement-batch-self"),
        )
        for command, prompt in cases:
            with self.subTest(command=command):
                captured = run_claude_alias(command)
                self.assertEqual(captured[captured.index("--model") + 1], "opus")
                self.assertNotIn("--effort", captured)
                self.assertNotIn("--dangerously-skip-permissions", captured)
                self.assertEqual(captured[-1], prompt)

    def test_codex_batch_self_aliases(self):
        for command in ("cx-pr-comment-implement-batch-self focus", "cx-pcibs focus"):
            with self.subTest(command=command):
                captured = run_codex_alias(command)
                self.assertEqual(captured[:2], ["--model", "gpt-6.2-sol"])
                self.assertNotIn("-c", captured)
                self.assertNotIn("--dangerously-bypass-approvals-and-sandbox", captured)
                self.assertEqual(captured[-1], "$pr-comment-implement-batch-self focus")


class ReviewerAgentEffortPolicyTest(unittest.TestCase):
    DIMENSIONS = (
        "bugs",
        "security",
        "design",
        "history",
        "tests",
        "performance",
        "claims",
    )

    def test_claude_reviewer_sources_and_generated_agents_match(self):
        for dimension in self.DIMENSIONS:
            with self.subTest(dimension=dimension):
                source = REPO_ROOT / f"ai/claude/agents_src/head_{dimension}.md"
                generated = REPO_ROOT / f"ai/claude/agents/pr-reviewer-{dimension}.md"
                self.assertEqual(frontmatter_value(source, "effort"), "high")
                self.assertEqual(frontmatter_value(generated, "effort"), "high")
                self.assertEqual(frontmatter_value(generated, "model"), frontmatter_value(source, "model"))

    def test_codex_reviewer_sources_and_generated_agents_match(self):
        for dimension in self.DIMENSIONS:
            with self.subTest(dimension=dimension):
                source = REPO_ROOT / f"ai/codex/agents_src/head_{dimension}.toml"
                generated = REPO_ROOT / f"ai/codex/agents/pr_reviewer_{dimension}.toml"
                self.assertEqual(toml_header_value(source, "model"), "gpt-6.2-sol")
                self.assertEqual(toml_header_value(generated, "model"), "gpt-6.2-sol")
                self.assertEqual(toml_header_value(source, "model_reasoning_effort"), "high")
                self.assertEqual(toml_header_value(generated, "model_reasoning_effort"), "high")

    def test_claude_verifier_source_and_generated_agent_match(self):
        source = REPO_ROOT / "ai/claude/agents_src/pr_review_verify/head_verifier.md"
        generated = REPO_ROOT / "ai/claude/agents/pr-review-verifier.md"
        self.assertEqual(frontmatter_value(source, "effort"), "high")
        self.assertEqual(frontmatter_value(generated, "effort"), "high")
        self.assertEqual(frontmatter_value(generated, "model"), frontmatter_value(source, "model"))

    def test_codex_verifier_uses_sol_high(self):
        source = REPO_ROOT / "ai/codex/agents_src/pr_review_verify/head_verifier.toml"
        generated = REPO_ROOT / "ai/codex/agents/pr_review_verifier.toml"
        self.assertEqual(toml_header_value(source, "model"), "gpt-6.2-sol")
        self.assertEqual(toml_header_value(generated, "model"), "gpt-6.2-sol")
        self.assertEqual(toml_header_value(source, "model_reasoning_effort"), "high")
        self.assertEqual(toml_header_value(generated, "model_reasoning_effort"), "high")

    def test_codex_config_audit_and_audit_fix_agents_use_sol(self):
        for directory, roles in (
            ("config_audit", ("ambiguity", "concise", "conflict", "default", "overlap", "patch")),
            ("audit_fix", ("designer", "implementer", "considerer")),
        ):
            for role in roles:
                with self.subTest(directory=directory, role=role):
                    source = REPO_ROOT / f"ai/codex/agents_src/{directory}/head_{role}.toml"
                    generated_prefix = "config_auditor" if directory == "config_audit" else "audit_fix"
                    generated = REPO_ROOT / f"ai/codex/agents/{generated_prefix}_{role}.toml"
                    self.assertEqual(toml_header_value(source, "model"), "gpt-6.2-sol")
                    self.assertEqual(toml_header_value(generated, "model"), "gpt-6.2-sol")

    def test_gemini_reviewer_sources_and_generated_agents_match(self):
        for dimension in self.DIMENSIONS:
            with self.subTest(dimension=dimension):
                source = REPO_ROOT / f"ai/gemini/agents_src/head_{dimension}.md"
                generated = REPO_ROOT / f"ai/gemini/agents/pr-reviewer-{dimension}.md"
                self.assertEqual(frontmatter_value(source, "model"), "gemini-4-neon")
                self.assertEqual(frontmatter_value(generated, "model"), "gemini-4-neon")

    def test_gemini_verifier_uses_neon(self):
        source = REPO_ROOT / "ai/gemini/agents_src/pr_review_verify/head_verifier.md"
        generated = REPO_ROOT / "ai/gemini/agents/pr-review-verifier.md"
        self.assertEqual(frontmatter_value(source, "model"), "gemini-4-neon")
        self.assertEqual(frontmatter_value(generated, "model"), "gemini-4-neon")

    def test_gemini_config_audit_and_audit_fix_agents_use_neon(self):
        for directory, roles in (
            ("config_audit", ("ambiguity", "concise", "conflict", "default", "overlap", "patch")),
            ("audit_fix", ("designer", "implementer", "considerer")),
        ):
            for role in roles:
                with self.subTest(directory=directory, role=role):
                    source = REPO_ROOT / f"ai/gemini/agents_src/{directory}/head_{role}.md"
                    generated_prefix = "config-auditor" if directory == "config_audit" else "audit-fix"
                    generated = REPO_ROOT / f"ai/gemini/agents/{generated_prefix}-{role}.md"
                    self.assertEqual(frontmatter_value(source, "model"), "gemini-4-neon")
                    self.assertEqual(frontmatter_value(generated, "model"), "gemini-4-neon")

    def test_codex_review_fix_agents_inherit_caller_model_and_effort(self):
        for role in ("designer", "implementer"):
            with self.subTest(role=role):
                source = REPO_ROOT / f"ai/codex/agents_src/review_fix/head_{role}.toml"
                generated = REPO_ROOT / f"ai/codex/agents/review_fix_{role}.toml"
                # Review-fix agents must not override the caller's execution settings.
                for field in ("model", "model_reasoning_effort"):
                    self.assertFalse(toml_header_has_field(source, field))
                    self.assertFalse(toml_header_has_field(generated, field))


if __name__ == "__main__":
    unittest.main()
