---
name: review-fix
description: >
  Fix merged-review items marked 修正する, each in its own task worktree. Accepts
  a run directory and item numbers; defaults to the current branch's latest PR run.
---

Parse the arguments after the skill name: a token containing `/` is <RUN_DIR>; numeric tokens (space/comma separated) are <ITEM_NUMBERS>. If <RUN_DIR> is absent, resolve the current branch's PR via `gh pr view --json number --jq .number` and run `bash ~/.config/ai-pr/bin/ai_review_run_dir.sh --latest <PR_NUMBER>`.

For every user confirmation, follow the always-on `# User Confirmation` rules and wait for the reply: the initial confirmation when one is needed, resume-or-discard, each rolling design confirmation (承認 / 修正依頼 / スキップ), each group's four-choice commit/merge confirmation when required, the two-choice merge-conflict confirmation, and the PR body update confirmation.

<WORKTREE_TASK_DOC> = `~/.codex/skills/worktree-task/SKILL.md`.

<PR_BODY_DOCS> = `~/.codex/skills/pr-body/SKILL.md`.

Subagent launch: use the registered subagents `review_fix_designer` and `review_fix_implementer` — their role instructions are baked into their definitions, so pass only the payload each role defines; the implementer payload includes <WORKTREE_PATH>. Designers and implementers alike parallelize up to the child-agent slots available at runtime; if they exceed the slots, use waves. Process each completed design as it returns; if the runtime surfaces results only per wave, degrade to wave-batch order. Confirm & Merge stays strictly serial regardless. The session running this skill owns orchestration, overlap checks, workflow state, and user confirmations. It may be the depth-1 lifecycle worker under `agents.max_depth = 2`; its designers and implementers must not spawn further agents. If that worker cannot surface a confirmation, relay the exact question and authored choices through the parent, wait for the user's answer, and resume only with that answer.

Fix selected review items from a merge run directory in the confirmed working tree. Respond in Japanese.

## Inputs

- <RUN_DIR>: run directory containing `merged.json` (see adapter for resolution).
- <ITEM_NUMBERS>: optional space- or comma-separated item ids, overriding state.json.

## Incremental considered fixes

This entry is used only when review-consider explicitly owns the rolling workflow. It overrides normal Item Selection, Grouping and Mode Selection, Setup reset, design dispatch and the per-group push/Finish behavior below; ordinary review-fix invocations remain unchanged. The parent reads this platform's adapter for worktree-task, implementation-agent launch and PR body documentation. Do not invoke a separate review-fix orchestrator per item.

Initialize once before research starts: record worktree-task's original state and verify its prerequisites, then create or read `fix/fix_state.json`. Require schema version 2, matching resolved run_dir, valid merged-item ids and recorded branch/worktree identities. On an existing non-terminal run, ask resume or discard as in Setup; discard never deletes retained worktrees or commits, and requires explicit confirmation before replacing outcome records. Preserve terminal outcomes, all existing groups and item records even when adding new items. If legacy inline state lacks group/base information, stop and request reconciliation rather than guessing its provenance.

Add optional `expected_parent_oid` to fix_state, initialized from the calling HEAD. On resume require the calling branch and HEAD to match its recorded base_branch and expected_parent_oid; never re-baseline an unexplained change; a calling HEAD change made by review-consider's **Head drift** merge is explained and updates it. Store it after every verified local merge, preserving base_oid as the original snapshot. Require a clean calling worktree before every merge as usual. A crash between a merge and the state write requires reconciliation from recorded group commit OIDs and ancestry; do not merge again on an unexplained mismatch.

Each approved `action: fix` item is appended once as stable group `consider-<id>`; union its id into selected_ids without resetting other groups. Require the consideration-results validation below and a complete approved design. Use `consider/item-<id>.md` as the design file when it contains the approved exact edits and exhaustive `## Files to edit`; otherwise obtain the missing design detail and approval for that item before implementation. Preserve the accepted policy as a constraint. Initialize the new group as `approved`, its item as `pending`, copy the exhaustive `## Files to edit` list into group `files`, and record its design_file, item_ids and file. Validate and atomically save state before overlap checks or dispatch. Enter Subagent Flow at **Worktree Implementation (parallel)**, even for one item, and use its implementer payload and registered/platform implementation agent. No repeated initial-selection or design confirmation is needed for the same approved content.

Retain file-overlap serialization: waiting groups begin only after overlapping predecessors are actually merged or skipped/rejected. A commit-only predecessor remains an overlap blocker, despite its terminal status; ask the user to integrate it or defer the dependent item, rather than implementing against a base that lacks it. New groups branch from the then-current parent HEAD. If implementation reveals material design changes, return that item to draft and obtain renewed approval. Unrelated groups continue.

Use **Confirm & Merge (serial)** with these three authored choices, in this order: `コミット & 親ブランチにマージ` / `コミットのみ` / `コミットしない`, mapping to `commit_merge`, `commit_only`, `no_commit`. This considered-entry exception deliberately defers push; never offer or execute per-group push. Follow worktree-task's staging, commit, clean-parent, merge/conflict and independent cleanup checks. Apply source-repository commit/fetch gates. Local merges may proceed while other investigations and implementations run. After each verified merge, atomically update expected_parent_oid and fix outcomes, then reconsider waiting groups. Resume skips recorded completed outcomes; do not reset or reimplement them automatically.

Use review-consider's **Progress line** instead of the one below; `selected_ids` grows with each approval here and is not the total. Return control to review-consider between transitions so it can process new research completions and user decisions. The same parent alone writes state, commits and merges, with one confirmation and one merge active at a time. Defer **Finish**, **Temp worktree cleanup**, final integrated tests, the single final push confirmation and PR body update to review-consider; its final push uses worktree-task by reference. No intermediate remote-head update is authorized.

## Item Selection

1. Read `<RUN_DIR>/merged.json`. `items[].id` are the serial numbers — never renumber.
2. Read `<RUN_DIR>/state.json` when present, including with explicit ids. If <ITEM_NUMBERS> is non-empty, select those ids. Otherwise select from `<RUN_DIR>/state.json` by its `schema_version`: `2` → `items` is keyed by id string with `{"decision": "fix"|"post"|"consider"|"dismiss"|null}` with optional string `note`; select ids whose `decision` is `"fix"`. `1` (legacy) → `items` values are `{"reviewed": bool, "adopt": bool}`; select ids with `adopt: true`. Any other `schema_version` → stop and report it. If state.json is missing and no numbers were given, list the available items and ask the user which ids to fix. If state.json exists but selects no ids, report that no item is marked fix and stop, so the user re-selects in the browser and reruns.
3. If a selected id has no matching item, stop and report the mismatch instead of guessing.
4. For each selected id, read its optional `state.json` v2 `items[id].note` regardless of the saved decision. Missing or whitespace-only notes need no action. If a selected note is present and is not a string, stop before editing or posting and ask the user to save the report again. Use each note to shape the proposed fix and show how it is addressed in the initial listing. Apply it in Inline Flow and PR Body Fix Flow, and include it by item id in the group's designer `<CONSTRAINTS>` so the approved design carries it to the implementer. If the note conflicts with an approved consideration policy or the available evidence, resolve the conflict with the user before editing.

## Grouping and Mode Selection

Group the selected items by their `file` field; items whose `area`/`summary` clearly share one root cause may be merged into one group. Number groups `g1..gN` in first-appearance order.

First, if every selected finding explicitly requests only a PR body correction, present the items and grouping, then use **PR Body Fix Flow** without a code worktree check.

Otherwise: 1 group → Inline Flow; 2+ groups → Subagent Flow. Before the initial listing, resolve the target PR from `merged.json` (prefer `pr_url`; otherwise use `repository.name` and `pr_number`). Use `gh pr view` to verify the PR head repository and branch. Compare them with the current worktree's repository and attached branch, using the branch's upstream remote to identify a fork when applicable. If they differ, use `git worktree list --porcelain` to locate and verify an existing worktree for the PR head branch. If the PR or a matching worktree cannot be verified, ask for the correct working tree before proceeding. Never automatically switch branches or create a checkout to resolve a mismatch.

Present the selected items (`id. [file:line_spec] priority | area: summary`) with their grouping before editing; the grouping is informational and needs no approval. Ask an initial confirmation only when a decision remains: the verified target is a different worktree (include its exact path and branch and ask whether to proceed there or stop; once approved, use that worktree as the calling worktree for the entire fix workflow), Inline Flow is offered as below, or a note or policy conflicts with the evidence. Otherwise proceed to the selected flow without asking.

When every item is a small, local fix with no open design decision, offer Inline Flow as the recommended choice in an initial confirmation and let the user pick.

## Consideration results

If `<RUN_DIR>/consider/consider_state.json` is absent, retain the existing behavior. Otherwise read it before acting. Require `schema_version: 1`, its resolved `run_dir` to equal the resolved <RUN_DIR>, and every key in `items` to match an id in merged.json. For each selected item with a result, require `status: approved`, nonempty string `rationale` and `policy`, a null or string `post_body`, and the file's `head_ref_oid` to equal merged.json's `head_ref_oid`. Obtain the current PR head via `gh pr view <PR_NUMBER> --json headRefOid --jq .headRefOid`; stop if it cannot be obtained. If it differs from `checked_head_oid` (use `head_ref_oid` when absent), do not stop: apply review-consider's **Head drift** procedure to the selected items first, then continue. Stop and ask for renewed consideration if any other check fails. A selected item without a result retains existing behavior. Never change state.json or merged.json.

Apply each approved `policy` as an implementation constraint. Include it in the initial listing and in the relevant designer payload `<CONSTRAINTS>`; the inline flow must follow it too. If the policy cannot be followed, stop that item and ask the user rather than silently substituting another approach.

## PR Body Fix Flow

Use the PR identified in `merged.json`. Read its current body and diff, and check the actual code or tests cited by the findings. Apply approved consideration policies. Draft only the corrections the findings support, even within existing Review Focus Points; preserve unrelated text, including the author's verification instructions.

Read <PR_BODY_DOCS> and follow its full Confirmation Flow, including the complete draft, colored and plain diffs, and explicit approval before applying. Run this flow directly, independent of the code worktree, commit, and push workflow. If the PR head or body changes after drafting, refresh the context and show the revised draft and diff for approval before applying.

Record terminal outcomes using Inline Flow's `fix/fix_state.json` format. Mark an item `fixed` only after re-fetching the PR body and verifying the approved correction. Record declined, already addressed, ambiguous, or unverified items as `skipped` with the reason. Preserve existing outcomes for other items and existing group records. Summarize each outcome with the PR link, then run **Temp worktree cleanup** below.

## fix_state.json

Durable per-item outcome record, read by the next run's review-merge for carryover; keep outcomes and reasons accurate. Subagent Flow updates it immediately at every status transition and re-reads it before every transition and after any interruption or context compaction — never trust memory. Inline Flow writes it once at the end, with terminal statuses only.

Group status: `designing|designed|approved|waiting|implementing|implemented|committed|fixed|skipped|rejected`. `waiting` means the design is approved but a still-unmerged group edits an overlapping file; `implemented` means the implementer finished and the commit/merge confirmation is pending; `committed` means the user chose commit-only, so the task worktree and branch survive; `fixed` means the group's commit is merged into the calling branch (or, for `commit_only`, committed).

Item status stays `pending|fixed|skipped|rejected` — review-merge's carryover reads it. Mark items `fixed` when the group reaches `fixed` or `committed`, and `skipped` with a reason when the user chooses `no_commit`.

```json
{
  "schema_version": 2,
  "run_dir": "/abs/path/to/run/",
  "base_branch": "feature/example",
  "base_oid": "<calling worktree HEAD at Setup>",
  "selected_ids": [3, 5, 7],
  "groups": {
    "g1": {
      "file": "src/auth.ts",
      "item_ids": [3, 5],
      "status": "implementing",
      "design_file": "fix/design-g1-auth.ts.md",
      "files": ["src/auth.ts", "tests/auth.test.ts"],
      "worktree": {
        "path": "/abs/path/to/task-worktree",
        "branch": "task/review-fix-g1-20260726T101200",
        "created_from_oid": "<base OID this worktree branched from>"
      },
      "commit_oid": null,
      "merge_action": null,
      "reason": null,
      "updated_at": "2026-07-26T10:12:00+09:00"
    }
  },
  "items": {
    "3": { "group": "g1", "status": "fixed", "note": "null guard added" },
    "5": { "group": "g1", "status": "pending", "note": null }
  }
}
```

`files` is copied from the design file's `## Files to edit` once the design completes. `merge_action` is `commit_merge_push|commit_merge|commit_only|no_commit|null`. Inline Flow's single implicit group needs no `groups` entry, no `worktree`, and no base fields — write `schema_version: 2`, `run_dir`, `selected_ids`, and `items`.

## Progress line

In Subagent Flow, show `【進捗】判断 5/12・完了 3/12（今回: 項目7）` as the first line of the `question` text in every group confirmation (design, commit, conflict), and again when reporting that a group was just decided or completed. Omit it from other updates such as a finished design or implementation.

Recount from the state files each time, after saving any transition; never increment from memory. Count items, not groups, and list every item of the current group (`今回: 項目3, 5`):

- Denominator: all `selected_ids`, including items finished before a resume.
- 判断: items whose group is past design confirmation, i.e. any status except `designing` and `designed`. A group sent back to design no longer counts.
- 完了: items `fixed`, `skipped` or `rejected`.

Inline Flow has no per-item decision and writes state only at the end: after each item is fixed or skipped, report `【進捗】完了 3/12（今回: 項目7）` counted from this session's outcomes. PR Body Fix Flow shows no progress line.

## Inline Flow

For ordinary review-fix, record Git targets before edits using task-completion’s **Reuse approved implementation decisions**. In Subagent Flow, record them in **Setup**, for the calling branch.

1. Fix the items one by one. For each item: read the file and enough surrounding context, use every source's detail text as guidance, apply the fix. If the finding looks wrong, already fixed, or the fix is genuinely ambiguous, skip it and record the reason — never guess. Report the **Progress line** after each item.
2. After all items, run the repository's relevant tests (follow the project's documented test command).
3. Write `<RUN_DIR>/fix/fix_state.json` per the schema above with the final per-item outcomes (terminal statuses only) — the next merge run reads it for carryover.
4. Final summary in Japanese: per item — 修正済み (what changed, files touched) or スキップ (why); then `git diff --stat` output. Leave Git finalization to the session's normal workflow. Pass along the explicitly approved fix design when available, with the final diff and verification. Selecting items or Inline Flow alone does not approve the design.
5. Run **Temp worktree cleanup** below.

## Subagent Flow

Designers run in parallel and read-only; each approved group is implemented in its own task worktree, so implementers run in parallel too. Commit, merge, and every user confirmation stay in this orchestrator session — subagents never commit. Large content moves through files under `<RUN_DIR>/fix/`, never through conversation text. Never write `<RUN_DIR>/state.json` — the browser owns it.

Phases: Setup → Design (parallel) → Rolling Confirmation → Worktree Implementation (parallel) → Confirm & Merge (strictly serial) → Finish.

### Worktree mechanics come from worktree-task

Read <WORKTREE_TASK_DOC> (the adapter defines the path) before creating the first worktree and follow it by reference — do not restate its steps here. Apply these of its sections per group: *Record the original state*, *Create the task worktree*, *Handle any post-invocation failure*, *Confirm and create the commit*, *Require a clean invoking worktree before merging*, *Merge and verify cleanup*, *Handle other `wtm` failures*, *Handle merge conflicts*, and *Finish the selected merge action*.

Exceptions for this flow:

- Do not derive a slug via `herdr-tab-label` and do not set a tab label. Follow the repository's branch naming rules, defaulting to `task/review-fix-<group>-<timestamp>` when no rule applies. Apply worktree-task's uniqueness suffix rule if the branch already exists.
- *Preserve the workflow through plan mode* does not apply; this skill is already an approved, explicit invocation.
- Apply the existing four-choice commit confirmation per group when the approval cannot be reused (see the adapter).
- The commit is created by this session inside the task worktree, never by the implementer.

### Setup

Create `<RUN_DIR>/fix/` if missing. If `<RUN_DIR>/fix/fix_state.json` already exists with any non-terminal group, ask the user: resume (keep it; skip groups already terminal) or discard and start over. If every group is already terminal, start over without asking. Otherwise initialize it with every group `designing` and every item `pending`.

Then run worktree-task's *Record the original state* once for the whole flow: record the calling worktree's top-level path, its attached branch, and its exact `HEAD` OID, and verify `wtc`/`wtm` are available. Write the branch and OID to fix_state's `base_branch` / `base_oid`. A dirty calling worktree does not block design or implementation; the clean requirement applies per group at merge time.

### Design Phase (parallel)

Spawn one design subagent per group, all in parallel (the adapter defines the launch primitive and slot limit). Payload per designer: <RUN_DIR>, group id, group file, item ids (the designer reads merged.json itself for detail), output path `<RUN_DIR>/fix/design-<group>-<basename>.md`, and optional <CONSTRAINTS> containing accepted user decisions that are not in merged.json; on a redesign round, also include the user's feedback. Designers return only a 1-2 line Japanese summary; all detail lives in the design file.

### Rolling Confirmation

As each design completes — do not wait for the rest — set the group `designed`, read the design file's `## Files to edit` yourself, record it as the group's `files`, and present the **Progress line**, the returned summary and that file list to the user: approve / request changes / skip. Request changes → back to `designing`; respawn the designer with the feedback in the payload. Skip → group and its items `skipped` with reason. Approve → the overlap check below.

### Worktree Implementation (parallel)

On approval, compare the group's `files` against the `files` of every group that is approved, `waiting`, `implementing`, `implemented`, or `committed` — i.e. every group whose edits are not yet merged into the calling branch.

- No overlap → create its task worktree immediately, based on the calling branch's *current* `HEAD` (re-read it; earlier merges have advanced it), record `worktree.path`/`branch`/`created_from_oid`, launch the implementer, and set `implementing`.
- Overlap → set `waiting`. Start it only after every overlapping predecessor reaches a terminal state, and only then create its worktree from the by-then updated base. This serializes overlapping groups; the implementer's "re-adapt to current code" rule absorbs the drift, and worktree-task's conflict handling is the last line of defence.

Implementer payload: <RUN_DIR>, group id, design file path, <WORKTREE_PATH>. When one finishes, set `implemented` and summarize its reply plus `git diff --stat` taken in that worktree by this session. Re-evaluate the `waiting` queue after every merge.

### Confirm & Merge (serial)

Begin each confirmation with the **Progress line** and report it again once the group is terminal. Handle finished groups in completion order, one at a time — never overlap two groups' commit/merge sequences, and never start the next before the current one reaches a terminal state.

For ordinary review-fix, compare this group's final diff with the exact design the user approved in **Rolling Confirmation**, then apply task-completion's **Reuse approved implementation decisions** via worktree-task's *Confirm and create the commit*. If approval cannot be reused, ask the four existing choices. For the incremental considered entry, use its three choices and deferred push rule above.

For any action except `コミットしない`, stage only the design's `## Files to edit` paths explicitly inside the task worktree, verify the staged diff, commit with the repository's message convention, and record `commit_oid` and `merge_action`.

- Before merging, save the group's patch: `git diff <created_from_oid>..<commit_oid> -- <files>` into `<RUN_DIR>/fix/patch-<group>.diff`, so the group stays reverse-appliable as one unit after the merge.
- `commit_merge` / `commit_merge_push`: apply *Require a clean invoking worktree before merging* (a failure downgrades the group to `commit_only` semantics → `committed`), then *Merge and verify cleanup*, then the independent ancestor and cleanup checks. Success → `fixed`. Push only for `commit_merge_push`, via *Finish the selected merge action*.
- `commit_only` → `committed`; report the preserved worktree path, branch, and commit.
- `コミットしない` (`no_commit`) → group and its items `skipped` with the reason; report the preserved worktree, branch, and uncommitted changes.

Update fix_state.json at every transition and re-read it before each one — never trust memory.

### Finish

After this finish and any PR body update, run **Temp worktree cleanup** below once. When invoked by review-consider, its parent owns that check.

When every group is terminal (`fixed`/`committed`/`skipped`/`rejected`), run the repository's relevant tests once in the calling worktree. Final summary in Japanese: per item — 修正済み (what changed, files touched) or スキップ/却下 (why); per group — the merge outcome (マージ済み / コミットのみ + preserved branch and worktree path / 未コミット); then `git diff --stat` from the calling worktree.

#### PR body update

After the summary, evaluate this offer only if at least one group's `merge_action` is `commit_merge_push` and its push succeeded. In Inline Flow, evaluate it only if the session's post-implementation workflow then pushes successfully. Otherwise skip silently.

Before asking, resolve <PR_NUMBER> from the adapter's PR resolution or `gh pr view --json number --jq .number` in the calling worktree, gather `gh pr view <PR_NUMBER> --json body,url`, `gh pr diff <PR_NUMBER>`, and whether `.github/PULL_REQUEST_TEMPLATE.md` exists.

Compare the current body with the verified pushed changes. Propose only
additions or corrections that materially help the reviewer assess the PR's
purpose, behavior, scope, risk, or how to reproduce or verify it. Omit
incidental formatting, behavior-preserving lint fixes, test-count-only changes,
and details already covered accurately. A lint or test-only change can qualify
if it changes behavior or materially changes what reviewers can verify.
Include only the reviewer-relevant changes when mixed with incidental edits.

If fetching the body or diff fails, retry the failed fetch once. In the summary,
report the reason and skip the offer if the assessment still cannot be made.
Skip the offer and record the PR body as skipped if no candidates remain.

Before asking, show `### PR bodyへの反映候補` with a concise bullet list
explaining what to add or correct and why it matters for review.

Otherwise ask once `今回の変更に合わせてPR bodyを更新しますか？` with exactly `PR bodyを更新する` / `更新しない`.

On `PR bodyを更新する`, read <PR_BODY_DOCS> (adapter-defined) and follow its Drafting Rules and Confirmation Flow in full. Limit the draft to the proposed candidates. Never shorten the flow: show the `--color=always` colored diff, paste the `--no-color` diff verbatim in a ````diff block, list `### 変更点の概要`, check for removed manual content, re-show the diff after any revision, and verify the applied body. Never ask to apply a body from a summary alone. Report the result (更新済み / スキップ / ⚠️ failure) as the last summary line.

## Temp worktree cleanup

As the last step (after the PR body update when it applies), run `python3 ~/.config/ai-pr/bin/ai_review_finish.py check <RUN_DIR>` and branch on its exit code:

- `3`: no review temp worktree is recorded; do nothing.
- `0`: every item is handled and the temp worktree is clean and pushed. Read the first line of `<RUN_DIR>/temp_worktree`; if unreadable or empty, retain it and report the issue. Otherwise show the worktree basename and absolute path, then ask once with exactly `一時worktreeとレポートサーバーを削除する` / `残す`, stating that the report server stops too and that the current directory disappears if it is that worktree. On approval run `python3 ~/.config/ai-pr/bin/ai_review_finish.py cleanup <RUN_DIR>` and report its output.
- `1`: print its pending-item lines, then `一時worktreeは残置。不要なら review-cleanup <RUN_DIR>`.
- `4`: report `全項目対応済みだが一時worktreeに未コミット変更か未pushコミットあり。解消後に review-cleanup <RUN_DIR>`.

Skip this step when review-consider drives this skill; it runs the check once at its own Finish.
