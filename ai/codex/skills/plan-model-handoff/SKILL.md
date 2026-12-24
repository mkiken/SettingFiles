---
name: plan-model-handoff
description: Detect whether the active Codex model is Astra or Sol and choose how to execute an accepted plan. Use only when beginning accepted-plan execution, before any task-specific workflow or repository operation.
---

# Plan Model Handoff

Run only when beginning execution of an accepted plan, before starting any
task-specific workflow or repository operation for that plan.

Do not write an implementation-model marker into a newly finalized plan. The user must be able to inspect the completed `<proposed_plan>` before choosing how implementation runs.

## Detect the active model

Run this through the host shell:

```zsh
codex_session_file=""
codex_active_model=""
if [[ -n ${CODEX_THREAD_ID:-} ]]; then
  codex_session_file=$(find "$HOME/.codex/sessions" -type f -name "*-${CODEX_THREAD_ID}.jsonl" -print -quit 2>/dev/null)
fi
if [[ -n $codex_session_file ]]; then
  codex_active_model=$(
    jq -r 'select(.type == "turn_context" or .type == "world_state") |
      .payload.model // .payload.state.model // empty' "$codex_session_file" 2>/dev/null |
      tail -1
  )
fi
print -r -- "$codex_active_model"
```

If the result is empty, report `Implementation-model check skipped: active model detection failed.` and continue without asking. If the result is not `gpt-6.3-astra` and does not match `*-sol`, continue silently without asking.

## Choose the implementation route

A prose plan is one whose main work is writing or rewording natural language
(AI prompts, skills, agent definitions, docs, articles). Incidental comment/doc
edits in a code plan, typo fixes, and replacements whose exact wording the plan
already fixes do not count.

When the detected model is `gpt-6.3-astra`, or matches `*-sol`, select the
recommendation from the accepted plan and request, in this user-specified order:

- Prose plan, regardless of the change size: Sol when the detected model is
  `gpt-6.3-astra`; the current model when it matches `*-sol`.
- Luna: otherwise, a simple task requiring only a small code change.
- Terra: otherwise, the implementation approach is fully decided and no implementation decisions remain.
- Sol: otherwise, including when classification is uncertain.

Give the recommendation's reason in one sentence. Follow the always-on
`# User Confirmation` rules for presentation and number-only replies. List all
four choices in the question and expose the first two in the choice UI. Put the
recommended choice first with `(Recommended)`, the current model second, and the
remaining models in Terra, Sol, Luna order. When the current model is the
recommendation, list the rest in Sol, Terra, Luna order:

- Luna recommended: Luna / current model / Terra / Sol.
- Terra recommended: Terra / current model / Sol / Luna.
- Sol recommended: Sol / current model / Terra / Luna.
- Current model recommended: current model / Sol / Terra / Luna.

Label model choices `Use <model> subagent` and the current-model choice
`Continue with current model`. For each model choice, the parent session remains on the detected model; exactly one Sol `worker` subagent owns the entire accepted-plan execution when Sol is selected, exactly one Terra `worker` subagent owns the entire accepted-plan execution when Terra is selected, and exactly one Luna `worker` subagent owns the entire accepted-plan execution when Luna is selected. For the current-model choice, no implementation subagent is launched; the parent session keeps the detected model and owns the entire accepted-plan execution.

In the question text, say that `Other` can specify
"continue with the current model" or "switch the parent
model manually". Include the same routes and examples in the numbered fallback.

For the current-model route, skip delegation-model availability checks and
worker creation, then begin the accepted task workflow in the parent session.
Specialist subagents required by that workflow remain allowed.

Resolve Sol, Terra, and Luna only from callable runtime metadata, never local
configuration. If the selected tier is unavailable, make no implementation
change, report the unavailable tier, and offer the choice again.

Interpret a free-form answer by its stated route:

- A supported model name without an explicit parent-switch request delegates to
  that model's `worker`, including free-form answers such as `I want to use Sol`.
- A request to continue with the current model keeps execution in the parent
  session.
- A Terra or Luna request delegates the full lifecycle to exactly one `worker`
  subagent of the selected tier.
- Only an explicit request to switch the parent-session model starts the
  manual-switch flow. Make no implementation change while waiting for that
  switch. Ask the user to switch the parent session model manually, wait until
  the user confirms the switch, then rerun detection on the next implementation
  attempt.

Do not interpret free-form `Other` as a manual parent-model switch by default.
If the route is unclear, ask the user to clarify before making any implementation
change.

Apply the selected execution route to the current task without rewriting the accepted plan.

## Delegate the full execution lifecycle

For Sol, Terra, or Luna, spawn exactly one `worker` with the selected runtime model
override and `fork_turns="none"`. Set `reasoning_effort` explicitly: Sol
`medium`, Terra `high`, Luna `high`. Apply this mapping to both menu and
free-form selections. If the runtime cannot accept the selected model or effort,
stop and report it without substituting another value. Give the worker a
self-contained prompt containing:

- The accepted plan verbatim, the original task request, and every accepted user decision.
- Every implementation handoff from the plan, including an explicit `$worktree-task ...` entry when present.
- Instructions to load current applicable skills before acting and to treat the plan as its complete scope and acceptance criteria.
- Notice that other work may coexist in the repository and it must preserve changes it does not own.

Assign the worker the whole task lifecycle: task-workflow setup and state
capture, implementation, verification, user confirmations, commits, merges,
pushes, in-scope PR or issue replies and resolution, cleanup, independent
side-effect verification, and the final report. The worker must follow every
applicable workflow and confirmation boundary; delegation grants no new
authority.

With `agents.max_depth = 2`, the parent is depth 0 and the lifecycle worker is
depth 1. The worker may launch the specialists required by the applicable
workflow at depth 2; those specialists must not spawn further agents. Do not
delegate the lifecycle again. The worker owns specialist scheduling, overlap
checks, workflow state, and user confirmations, using the parent relay below
when needed. Use only the child-agent slots available at runtime; use waves
when the workflow needs more slots.

The worker should surface required user confirmations itself. If its thread
cannot surface a confirmation, it must send the exact question and authored
choices to the parent. The parent relays them unchanged, sends the user's
answer back to the worker, and makes no decision on the worker's behalf.

While the worker runs, the parent may wait, forward new user instructions, and
relay confirmations or results. It must not independently inspect or change
the repository, run verification, integrate changes, commit, push, post or
resolve PR or issue content, or take over any unfinished task work.

If the worker fails, stops, or reports a blocker, the parent relays its failure
and preserved-state report, then stops. It must not retry, spawn a replacement,
or continue with the detected parent model unless the user gives a new explicit
instruction.
