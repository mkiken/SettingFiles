import tomllib
import unittest

from support import REPO_ROOT


SKILL_PATH = REPO_ROOT / "ai/codex/skills/plan-model-handoff/SKILL.md"


class PlanModelHandoffSkillContractTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.skill = SKILL_PATH.read_text(encoding="utf-8")
        cls.normalized_skill = " ".join(cls.skill.split())

    def test_frontmatter_uses_the_cross_platform_subset(self):
        frontmatter = self.skill.split("---", 2)[1]
        keys = [line.split(":", 1)[0] for line in frontmatter.splitlines() if ":" in line]
        self.assertEqual(keys, ["name", "description"])
        self.assertIn("name: plan-model-handoff", frontmatter)

    def test_detects_the_latest_model_from_the_current_thread(self):
        for required in (
            "${CODEX_THREAD_ID:-}",
            '"$HOME/.codex/sessions"',
            '"*-${CODEX_THREAD_ID}.jsonl"',
            '.type == "turn_context"',
            '.type == "world_state"',
            ".payload.model // .payload.state.model // empty",
            "tail -1",
            "is `gpt-6.3-astra`",
            'match `*-sol`',
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.normalized_skill)

    def test_execution_entry_timing_keeps_new_plans_marker_free(self):
        for required in (
            "when beginning execution of an accepted plan",
            "before starting any task-specific workflow or repository operation",
            "Do not write an implementation-model marker into a newly finalized plan.",
            "completed `<proposed_plan>` before choosing how implementation runs",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.normalized_skill)

        # Exclusions ensure model selection follows plan review instead of
        # interrupting Plan Mode before the complete plan is visible.
        for excluded in (
            "Immediately before emitting the final `<proposed_plan>` in Plan Mode.",
            "At the Plan Mode checkpoint",
            "Implementation model: parent/<detected-sol-model-id>",
            "Implementation model: worker/<selected-runtime-model-id>",
        ):
            with self.subTest(excluded=excluded):
                self.assertNotIn(excluded, self.skill)

    def test_legacy_plan_markers_are_removed(self):
        for excluded in (
            "Implementation model: parent/<model-id>",
            "Implementation model: worker/<model-id>",
            "valid legacy marker",
            "For backward compatibility",
        ):
            with self.subTest(excluded=excluded):
                self.assertNotIn(excluded, self.skill)

    def test_recommendation_follows_task_conditions_in_priority_order(self):
        conditions = (
            "Prose plan, regardless of the change size: Sol when the detected model is `gpt-6.3-astra`; the current model when it matches `*-sol`.",
            "Luna: otherwise, a simple task requiring only a small code change.",
            "Terra: otherwise, the implementation approach is fully decided and no implementation decisions remain.",
            "Sol: otherwise, including when classification is uncertain.",
        )
        positions = [self.normalized_skill.index(condition) for condition in conditions]
        self.assertEqual(positions, sorted(positions))
        self.assertIn("Give the recommendation's reason in one sentence.", self.normalized_skill)

    def test_prose_plan_definition_covers_writing_and_excludes_mechanical_edits(self):
        for required in (
            "main work is writing or rewording natural language (AI prompts, skills, agent definitions, docs, articles)",
            "Incidental comment/doc edits in a code plan, typo fixes, and replacements whose exact wording the plan already fixes do not count.",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.normalized_skill)

    def test_choice_order_for_each_recommendation(self):
        expected = {
            "Luna": ["Luna", "current model", "Terra", "Sol"],
            "Terra": ["Terra", "current model", "Sol", "Luna"],
            "Sol": ["Sol", "current model", "Terra", "Luna"],
            "Current model": ["current model", "Sol", "Terra", "Luna"],
        }
        for model, choices in expected.items():
            with self.subTest(model=model):
                self.assertIn(f"{model} recommended: {' / '.join(choices)}.", self.skill)
                self.assertEqual(len(set(choices)), 4)
        for required in (
            "recommended choice first with `(Recommended)`",
            "current model second",
            "When the current model is the recommendation, list the rest in Sol, Terra, Luna order",
            "remaining models in Terra, Sol, Luna order",
            "parent session remains on the detected model",
            "exactly one Sol `worker` subagent owns the entire accepted-plan execution",
            "exactly one Terra `worker` subagent owns the entire accepted-plan execution",
            "exactly one Luna `worker` subagent owns the entire accepted-plan execution",
            "Resolve Sol, Terra, and Luna only from callable runtime metadata",
            "If the selected tier is unavailable, make no implementation change",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.normalized_skill)

    def test_current_model_route_skips_worker_setup_and_preserves_specialists(self):
        for required in (
            "no implementation subagent is launched",
            "the parent session keeps the detected model and owns the entire accepted-plan execution",
            "For the current-model route, skip delegation-model availability checks and worker creation",
            "then begin the accepted task workflow in the parent session",
            "Specialist subagents required by that workflow remain allowed.",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.normalized_skill)

    def test_confirmation_ui_preserves_all_four_choices_in_one_question(self):
        for required in (
            "Follow the always-on `# User Confirmation` rules for presentation and number-only replies",
            "List all four choices in the question and expose the first two in the choice UI.",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.normalized_skill)

        self.assertNotIn("1 = Terra, 2 = current model, 3 = Sol, 4 = Luna", self.skill)

    def test_other_routes_model_names_without_assuming_a_parent_switch(self):
        self.assertNotIn("request_user_input_async", self.skill)
        for required in (
            'In the question text, say that `Other` can specify "continue with the current model" or "switch the parent model manually".',
            "A supported model name without an explicit parent-switch request delegates to that model's `worker`",
            "including free-form answers such as `I want to use Sol`",
            "Do not interpret free-form `Other` as a manual parent-model switch by default.",
            "If the route is unclear, ask the user to clarify before making any implementation change.",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.normalized_skill)

    def test_other_preserves_current_luna_and_explicit_parent_switch_routes(self):
        for required in (
            "A request to continue with the current model keeps execution in the parent session.",
            "A Terra or Luna request delegates the full lifecycle to exactly one `worker` subagent of the selected tier.",
            "Only an explicit request to switch the parent-session model starts the manual-switch flow.",
            "Make no implementation change while waiting for that switch.",
            "wait until the user confirms the switch",
            "rerun detection on the next implementation attempt.",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.normalized_skill)

    def test_worker_owns_the_full_execution_lifecycle(self):
        for required in (
            '`fork_turns="none"`',
            "The accepted plan verbatim, the original task request, and every accepted user decision.",
            "including an explicit `$worktree-task ...` entry when present",
            "task-workflow setup and state capture",
            "implementation, verification, user confirmations, commits, merges",
            "in-scope PR or issue replies and resolution",
            "independent side-effect verification, and the final report",
            "delegation grants no new authority",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.normalized_skill)

    def test_worker_effort_is_explicit_for_each_selected_model(self):
        for required in (
            'Set `reasoning_effort` explicitly: Sol `medium`, Terra `high`, Luna `high`.',
            'Apply this mapping to both menu and free-form selections.',
            'stop and report it without substituting another value.',
            'For the current-model route, skip delegation-model availability checks and worker creation',
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.normalized_skill)

    def test_parent_only_relays_and_never_takes_over(self):
        for required in (
            "send the exact question and authored choices to the parent",
            "The parent relays them unchanged",
            "makes no decision on the worker's behalf",
            "must not independently inspect or change the repository",
            "run verification, integrate changes, commit, push",
            "must not retry, spawn a replacement, or continue with the detected parent model",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.normalized_skill)

    def test_implementation_fallback_and_detection_failure_are_non_blocking(self):
        for required in (
            "beginning execution of an accepted plan",
            "Apply the selected execution route to the current task",
            "Implementation-model check skipped: active model detection failed.",
            "continue without asking",
            "continue silently without asking",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.skill)

    def test_lifecycle_worker_can_orchestrate_one_specialist_level(self):
        config = tomllib.loads(
            (REPO_ROOT / "ai/codex/config.toml").read_text(encoding="utf-8")
        )
        self.assertEqual(config["agents"]["max_depth"], 2)
        self.assertEqual(config["agents"]["max_threads"], 6)
        for required in (
            "the parent is depth 0 and the lifecycle worker is depth 1",
            "specialists required by the applicable workflow at depth 2",
            "those specialists must not spawn further agents",
            "Do not delegate the lifecycle again",
            "The worker owns specialist scheduling, overlap checks, workflow state, and user confirmations",
            "using the parent relay below when needed",
            "Use only the child-agent slots available at runtime",
        ):
            with self.subTest(required=required):
                self.assertIn(required, self.normalized_skill)
        for name in ("audit-fix", "review-fix"):
            root = REPO_ROOT / "ai/codex/skills" / name
            for filename in ("skill_head.md", "SKILL.md"):
                with self.subTest(skill=name, filename=filename):
                    text = " ".join((root / filename).read_text(encoding="utf-8").split())
                    for required in (
                        "The session running this skill owns orchestration, overlap checks, workflow state, and user confirmations",
                        "depth-1 lifecycle worker under `agents.max_depth = 2`",
                        ("considerers, designers, and implementers must not spawn further agents"
                         if name == "audit-fix" else "designers and implementers must not spawn further agents"),
                        "relay the exact question and authored choices through the parent",
                        "resume only with that answer",
                    ):
                        self.assertIn(required, text)
                    # The former blanket ban prevents a lifecycle worker from
                    # running the specialist workflow it was assigned.
                    self.assertNotIn("Subagents cannot spawn subagents", text)

if __name__ == "__main__":
    unittest.main()
