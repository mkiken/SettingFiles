import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path


from support import REPO_ROOT
COMMON_SH = REPO_ROOT / "mac/scripts/common.sh"
SHARED_SKILL = REPO_ROOT / "ai/common/shared_skills/worktree-task"
PLATFORM_LINK_TARGET = Path("../../common/shared_skills/worktree-task")


class WorktreeTaskSkillDeploymentTest(unittest.TestCase):
    def test_selective_platform_links_resolve_to_shared_skill(self):
        for platform in ("claude", "codex", "gemini"):
            with self.subTest(platform=platform):
                link = REPO_ROOT / f"ai/{platform}/skills/worktree-task"
                self.assertTrue(link.is_symlink())
                self.assertEqual(Path(os.readlink(link)), PLATFORM_LINK_TARGET)
                self.assertEqual(link.resolve(), SHARED_SKILL.resolve())
                self.assertTrue((link / "SKILL.md").is_file())

    def test_setup_ai_skills_deploys_regular_and_symlinked_directories(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            skills_root = root / "skills"
            shared_root = root / "shared"
            destination = root / "destination"
            (skills_root / "regular-skill").mkdir(parents=True)
            (skills_root / "regular-skill/SKILL.md").write_text("regular\n", encoding="utf-8")
            (shared_root / "selective-skill").mkdir(parents=True)
            (shared_root / "selective-skill/SKILL.md").write_text("selective\n", encoding="utf-8")
            (skills_root / "selective-skill").symlink_to(
                Path("../shared/selective-skill"), target_is_directory=True
            )

            shell = "\n".join(
                [
                    f"source {shlex.quote(str(COMMON_SH))}",
                    "setup_ai_skills "
                    f"{shlex.quote(str(destination))} {shlex.quote(str(skills_root))}",
                ]
            )
            result = subprocess.run(
                ["zsh", "-c", shell], capture_output=True, text=True, check=False
            )

            self.assertEqual(result.returncode, 0, result.stderr)
            regular = destination / "regular-skill"
            selective = destination / "selective-skill"
            self.assertTrue(regular.is_symlink())
            self.assertTrue(selective.is_symlink())
            self.assertEqual(regular.resolve(), (skills_root / "regular-skill").resolve())
            self.assertEqual(
                selective.resolve(), (shared_root / "selective-skill").resolve()
            )

    def test_source_maps_distinguish_all_platform_and_selective_sharing(self):
        claude_md = (REPO_ROOT / "CLAUDE.md").read_text(encoding="utf-8")
        improvement_skill = (
            REPO_ROOT / "ai/common/skills/prompt-self-improvement/SKILL.md"
        ).read_text(encoding="utf-8")

        for source, content in (
            ("CLAUDE.md", claude_md),
            ("prompt-self-improvement", improvement_skill),
        ):
            with self.subTest(source=source):
                self.assertIn("ai/common/skills/", content)
                self.assertIn("ai/common/shared_skills/", content)
                self.assertIn("selective", content.lower())


class WorktreeTaskSkillContentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.content = (SHARED_SKILL / "SKILL.md").read_text(encoding="utf-8")

    def test_metadata_and_ui_configuration_exist(self):
        self.assertIn("name: worktree-task", self.content)
        self.assertIn("$worktree-task <task prompt>", self.content)

        openai_yaml = (SHARED_SKILL / "agents/openai.yaml").read_text(encoding="utf-8")
        self.assertIn('display_name: "Worktree Task"', openai_yaml)
        self.assertIn("$worktree-task", openai_yaml)

    def test_worktree_creation_and_state_guards_are_explicit(self):
        for required in (
            "git status --porcelain",
            "Stop if `HEAD` is detached",
            "Record that the final `refs/heads/<task-branch>` is absent",
            "git worktree list --porcelain",
            "Work only inside the recorded task worktree",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.content)

    def test_dirty_invoking_worktree_requires_creation_consent_and_clean_merge(self):
        normalized_content = " ".join(self.content.split())

        # Creating a worktree from a dirty invoking worktree is safe because the
        # task branch starts from the recorded commit. Creation needs consent;
        # merging still requires a clean invoking worktree.
        recording = self.content.split("## Record the original state", 1)[1].split(
            "## Create the task worktree", 1
        )[0]
        normalized_recording = " ".join(recording.split())
        for required in (
            "including untracked files",
            "If nonempty, report the changed paths",
            "uncommitted work stays behind in the invoking worktree",
            "Before creating any branch or worktree",
            "ask exactly these two authored choices",
            "`そのまま進める`",
            "`中止する` — stop without creating a branch or worktree or changing the invoking worktree",
            "Wait for an explicit answer; continue only for `そのまま進める`",
            "A clean invoking worktree needs no creation confirmation",
            "The clean requirement applies later, at `Require a clean invoking worktree before merging`",
        ):
            with self.subTest(required=required):
                self.assertIn(required, normalized_recording)

        for required in (
            "## Require a clean invoking worktree before merging",
            "`no_commit` and `commit_only` never touch the invoking worktree",
            "re-read the invoking worktree immediately before invoking `wtm`",
            "It is attached to the recorded original branch",
            "`git status --porcelain` is empty, including untracked files",
            "If any requirement fails, do not invoke `wtm`",
            "Downgrade to `commit_only` semantics",
            "merging can be retried once the invoking worktree is clean",
        ):
            with self.subTest(required=required):
                self.assertIn(required, normalized_content)

        # The bypass ban has to survive the gate move; otherwise relaxing
        # creation would read as license to clean the invoking worktree.
        self.assertIn(
            "Do not stash, clean, reset, or otherwise alter the invoking worktree "
            "to bypass these checks or the later merge gate",
            normalized_content,
        )
        self.assertIn(
            "Do not stash, clean, reset, or commit the invoking worktree's changes "
            "to satisfy this gate",
            normalized_content,
        )

        # The merge gate must precede the section that actually runs wtm.
        self.assertLess(
            self.content.index("## Require a clean invoking worktree before merging"),
            self.content.index("## Merge and verify cleanup"),
        )

    def test_plan_mode_handoff_reinvokes_the_workflow_after_context_reset(self):
        normalized_content = " ".join(self.content.split())
        for required in (
            "When invoked while the active conversation is in plan mode, plan only",
            "Do not record repository state, invoke `wtc`, create a branch or worktree, or edit files",
            "## Worktree Task Handoff",
            "Implementation entry: `$worktree-task <self-contained task prompt>`",
            "Treat the approved plan as the implementation scope and acceptance criteria",
            "Before any repository mutation, load the current `worktree-task` instructions",
            "without relying on planning context outside the approved artifact",
            "Always include the explicit invocation even when implementation may continue",
            "execute the stateful workflow exactly once, only after plan approval",
            "After a context reset, treat the handoff as a fresh explicit invocation",
            "from `Record the original state` through its remaining checkpoints",
        ):
            with self.subTest(required=required):
                self.assertIn(required, normalized_content)

    def test_configured_zsh_functions_use_safe_positional_boundaries(self):
        for required in (
            "zsh -ic 'builtin cd -q -- \"${1}\" && type wtc >/dev/null && type wtm >/dev/null' zsh \"$original_path\"",
            "zsh -ic 'builtin cd -q -- \"${1}\" && wtc \"${2}\" --base \"${3}\" --no-cd' zsh \"$original_path\" \"$task_branch\" \"$original_branch\"",
            "zsh -ic 'builtin cd -q -- \"${1}\" && wtm \"${2}\"' zsh \"$task_path\" \"$original_branch\"",
            "keep the `-c` script literal",
            "pass paths and branches only as positional arguments",
            "Never interpolate task-derived values into the script string",
            "executes exactly `wtc <task-branch> --base <original-branch> --no-cd` semantics",
            "executes exactly `wtm <original-branch>` semantics",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.content)
        # Claude Code rewrites bare $N in a skill body when the skill is invoked with args.
        self.assertNotRegex(self.content, r"\$[0-9]")

    def test_slug_drives_shared_herdr_tab_label(self):
        normalized_content = " ".join(self.content.split())
        for required in (
            "Load `herdr-tab-label`",
            "using its shared rules",
            "both the branch name and the later tab-label attempt",
            "After validation succeeds",
            "apply `herdr-tab-label` from the invoking path",
            "Use the slug alone—not the `task/` namespace or timestamp",
            "preserves any non-default tab label",
            "continue the implementation",
            "record the validated task worktree for the invoking tab",
            "set_herdr_task_worktree_context",
            "## Clear Herdr task-worktree context",
            "clear_herdr_task_worktree_context",
            "After confirming that the task worktree entry is absent",
        ):
            with self.subTest(required=required):
                self.assertIn(required, normalized_content)

        self.assertNotIn("lowercase ASCII letters, digits, and hyphens only", self.content)
        self.assertNotIn("set_herdr_task_tab_label", self.content)

    def test_any_post_wtc_failure_cleanup_is_fail_safe(self):
        for required in (
            "If it is nonzero, use the failure handling below",
            "never assume a failed `wtc` created nothing",
            "For any failure after the `wtc` invocation",
            "including a nonzero `wtc` exit or subsequent path uniqueness, branch, or `HEAD` validation failure",
            "assume it may have partially created a branch or worktree",
            "Clean up only if all of these facts are proven",
            "The pre-creation check showed `refs/heads/<task-branch>` absent",
            "The task branch ref and candidate worktree `HEAD` both equal",
            "empty `git status --porcelain` output",
            "If any condition is false or cannot be proven, preserve all state",
            "Never delete ambiguous or changed state",
            "Report the exact candidate worktree paths, refs and object IDs",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.content)

    def test_approved_design_uses_existing_merge_and_push_path(self):
        text = (REPO_ROOT / "ai/common/shared_skills/worktree-task/SKILL.md").read_text()
        decisions = text.split("## Confirm and create the commit\n", 1)[1]
        for requirement in (
            "Reuse approved implementation decisions",
            "If eligible, record `commit_merge_push`",
            "same staging, merge, and push checks",
            "Otherwise use the existing menu below",
        ):
            with self.subTest(requirement=requirement):
                self.assertIn(requirement, decisions)

    def test_confirmation_contract_has_four_way_finalization_and_conflict_gate(self):
        normalized_content = " ".join(self.content.split())
        for label in (
            "`コミット & 親ブランチにマージ & push`",
            "`コミット & 親ブランチにマージ`",
            "`コミットのみ`",
            "`コミットしない`",
            "`提案を適用`",
            "`自分で解決`",
        ):
            with self.subTest(label=label):
                self.assertEqual(self.content.count(label), 1)

        for required in (
            "Ask exactly these four authored choices",
            # A dirty invoking worktree now reaches the four-way choice, so the
            # merge options must not be picked believing they will succeed.
            "If the invoking worktree is currently dirty, say so in that summary",
            "record the final selection and do not reconfirm push",
            "For Codex, follow the always-on `# User Confirmation` rules",
            "For other platforms, if the UI cannot present four authored choices",
            "use a plain-text ordered list",
            "For `commit_only`",
            "stop before merge",
            "For `commit_merge`",
            "stop without pushing",
            "Continue with the push steps only for `commit_merge_push`",
        ):
            with self.subTest(required=required):
                self.assertIn(required, normalized_content)

        # Push is selected in the initial four-way gate, so a second push gate
        # would make the supposedly final choice ambiguous.
        self.assertNotIn("`プッシュする`", self.content)
        self.assertNotIn("`プッシュしない`", self.content)

    def test_conflict_handoff_merge_cleanup_and_push_safety_are_explicit(self):
        for required in (
            "git diff --name-only --diff-filter=U",
            "git ls-files -u",
            "preserve the merge state",
            "verify merge and cleanup independently",
            "If the remote is ahead or the histories diverged",
            "Never automatically pull, rebase, merge, or force-push",
            "Immediately before pushing, re-read",
            "require its object ID to equal the pushed local commit",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.content)

    def test_push_targets_same_name_branch_and_repairs_upstream_when_equal(self):
        for required in (
            "Stop on detached HEAD",
            "Stop rather than guessing if no upstream is configured",
            "Use the current local branch name as the remote branch name",
            "If that remote branch does not exist, create it with the push below",
            "Run `git push -u` without force",
            "retaining the configured upstream remote explicitly when needed",
            "Push even if the same-name remote branch is already equal",
            "Verify the configured upstream is that same remote branch",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.content)

    def test_non_conflict_wtm_failure_preserves_state_until_retry_is_safe(self):
        normalized_content = " ".join(self.content.split())
        for required in (
            "## Handle other `wtm` failures",
            "Use the conflict workflow below only when they identify unmerged paths",
            "check whether the recorded task commit is already an ancestor",
            "If it is, do not retry the merge",
            "If the task commit is not merged, preserve the invoking worktree, task worktree, and task branch",
            "Record the exact `wtm` failure output",
            "both worktrees' branches, `HEAD` values, `git status --porcelain` output",
            "Report the blocking state and the preserved task path, branch, and commit",
            "Never stash, reset, clean, commit, or otherwise alter unrelated invoking worktree changes",
            "Do not retry automatically",
            "only after the blocker is confirmed resolved",
            "revalidated as clean, attached to the recorded original branch, and safe to merge",
        ):
            with self.subTest(required=required):
                self.assertIn(required, normalized_content)


if __name__ == "__main__":
    unittest.main()
