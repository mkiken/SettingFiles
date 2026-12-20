---
name: task-completion
description: End-of-task procedure — temp file cleanup, commit/push confirmation, and the improvement-proposal check.
---

# Task Completion

Run in this order when finishing a task: Temp File Cleanup, then Worktree Cleanup, then the Post-Implementation Workflow, then PR Findings Handoff, then the Opportunistic Improvement Proposals Completion-Time Check.

## Temp File Cleanup

At task completion, before the Post-Implementation Workflow even when skipped, clean up this session's AI-created non-deliverable temp files (scratch scripts, debug output, sample data, logs, dumps, notes). Exclude requested source, tests, docs, fixtures, or config changes and existing files edited in place.

- Establish provenance before deleting a temp-looking file: use a pre-task baseline or direct evidence that this session created it. Never infer ownership from its name, contents, or timestamps alone; if provenance is uncertain, leave it in place and report it.
- Before calling `trash`, resolve and validate each target as a non-empty, existing, explicit path; never pass unset or empty variables or rely on the current working directory. If validation fails, leave the target untouched and report it.
- Delete them all without asking — invoke `trash` directly — and briefly report what was deleted in the completion response. Whether or not any temp files existed, then continue to the Post-Implementation Workflow.

## Worktree Cleanup

At task completion, list the worktrees this session created and apply the worktree cleanup rules in the always-on instructions (`Cross-Repository Work`): remove a clean self-initiated temporary worktree and its branch, ask before removing any other, and leave worktrees this session did not create untouched. Briefly report what was removed or kept; skip silently when none exist. Then continue to the Post-Implementation Workflow.

## Reuse approved implementation decisions

At task start, record the repository, intended integration branch, push remote, and destination branch under the owning workflow's normal rules. At completion, use this decision in the normal workflow, worktree-task, or ordinary review-fix.

- Reuse explicit user approval of the implementation approach: a Plan Mode plan, the actual repair design in ordinary review-fix, or an approach the AI presented in conversation (what to change and how) that the user explicitly accepted. A request alone, with no presented approach the user confirmed, is not approval. Item selection, workflow choice, an implementer's summary, and a status label alone do not establish approval. Compare the final task diff with the latest approved scope and verify that required checks passed. Behavior-preserving local coding choices delegated by the approved approach are in scope.
- If implementation needs a material design change, stop that part and ask before proceeding. If any unapproved change to behavior, scope, or verification remains in the final diff, or if approval or conformance is unverified after resume or handoff, describe the gap and use the owning workflow's existing confirmation. A revised decision explicitly approved by the user counts as part of the approved design.
- Honor explicit limits on Git actions and any separate approval required by the repository or owning workflow. Before skipping confirmation, verify the commit and integration targets and resolve the normal push target again. Use the existing confirmation if the target is unknown or changed, or if the push would include commits outside the approved scope. Recheck the outgoing commits and destination immediately before the push. If they changed after the decision, stop and confirm before pushing.
- When eligible, announce the changes, verification, current branch and push destination, then commit and push through the existing workflow. For a dedicated task worktree, use the existing merge and cleanup sequence before pushing. An explicit commit-only instruction limits the action to a commit. Keep all staging, branch-state, verification, and conflict-resolution checks.

## Post-Implementation Workflow

Skip this workflow when no commit is needed: read-only work, planning, investigation, review-only work, no repository deliverable changes, only deleted temp files, or explicit "do not commit/use git".

When implementation is complete and a commit is needed, inspect the working tree and apply **Reuse approved implementation decisions**. When confirmation is required, ask whether to commit and push, commit only, or leave changes uncommitted via the platform-specific `# User Confirmation` mechanism. Before asking, display the current branch, push remote, and destination branch; mark any unresolved value as unknown instead of guessing. Resolve the destination from the planned push: do not infer the destination branch from the upstream when the planned push uses the current branch name. Also run **Check the Herdr lazygit target** before asking. For Claude and Gemini, present exactly:

1. **コミットしてプッシュ** — コミットを作成し、リモートへプッシュする
2. **コミットのみ** — コミットを作成するがプッシュはしない
3. **コミットしない** — 変更をコミットせずそのまま残す

Stage only the paths this session changed or created — explicit `git add <paths>` with literal paths as a standalone command (no pipelines, `xargs`, or `&&` chains, which bypass permission allow rules), never `git add -A`/`git add .`. Before committing:

- Unrelated changes in `git status` (e.g. a parallel session's): leave unstaged, mention them to the user.
- An unrelated path shown as staged: run `git log -1` first — the same "M" marker covers both staged-but-uncommitted and a parallel session's mid-session commit, and one command settles which.
- Re-check `git diff --cached --name-only`: if it lists paths you did not stage, unstage them (`git restore --staged <paths>` — note this touches a parallel session's staging) and commit with no pathspec; a pathspec-scoped commit captures working-tree content — including another session's unstaged edits and a rebuilt index blob — bypassing the partial index.
- Skim `git diff --cached` hunk by hunk for any file touched elsewhere this session and confirm this session authored every hunk. A path check alone misses this: a parallel session's commit captures the whole working tree, including this session's unsaved edits to that file.

Run push only after the commit call has returned successfully and `git log -1` shows the new commit; never batch commit and push in one parallel tool call.

Perform the selected git action, then continue to PR Findings Handoff.

### Check the Herdr lazygit target

When `HERDR_ENV=1`, pass the verified absolute Git worktree root where the commit will be made:

```bash
zsh -ilc 'exec bash "$HOME/.herdr/scripts/herdr-open-lazygit.sh" --prepare-review "${1}"' zsh "$commit_worktree"
```

Exit zero needs no extra message. On failure, put the actual target branch (or detached HEAD short ID) and absolute worktree path in ordinary text directly above the commit choices, and say the lazygit target could not be confirmed. Continue to the existing confirmation without changing its options.

## PR Findings Handoff

Run when this session verified or investigated a specific GitHub PR and produced at least one concrete result about it — a command or test executed against the PR's code with its outcome, or an investigation conclusion backed by cited evidence (file:line, log, API output), even if the Post-Implementation Workflow was skipped, and even if a PR skill already asked about posting or editing. Skip when no PR is identified, there are no results, or the results are a review (any review skill or ad-hoc review), with or without findings.

1. Determine ownership: compare `gh pr view <PR> --repo <owner/repo> --json author --jq .author.login` with `gh api user --jq .login`. If either value is unavailable, ask the user once whether it is their own PR.
2. Draft the findings: conclusion, steps or commands run, results, and unverified items. Exclude secrets and real private data.
3. Ask via the platform's `# User Confirmation` mechanism, with the full draft inside the question. For Claude and Gemini, present exactly: own PR — `PR本文に追記する` / `修正する` / `記載しない`; others' PR — `コメント投稿する` / `修正する` / `投稿しない`. Codex follows its `# User Confirmation` rules instead of this fixed menu. On `修正する`, revise the draft and ask again.
4. Own PR: re-read the latest body immediately before writing, append a `## 検証結果 (YYYY-MM-DD)` section after the existing body, update with `gh pr edit <PR> --repo <owner/repo> --body-file <file>`, then re-fetch the body and confirm it matches. Others' PR: `gh pr comment <PR> --repo <owner/repo> --body-file <file>`, then confirm the comment via `gh pr view --json comments`.
5. On failure, do not retry automatically; report what is unconfirmed.

Then run the Opportunistic Improvement Proposals Completion-Time Check.

## Opportunistic Improvement Proposals

### When to propose

Propose only with verifiable evidence of at least one:

- A reusable friction appeared, even once: a tool call or command failed or had to be retried because a prompt, skill, or config gave wrong or missing guidance, or the user had to supply information the configuration should have provided.
- A reusable workflow the user followed is undocumented.
- Configuration files conflict, or a rule contradicts observed behavior.
- A skill, command, or agent should have activated but did not because its trigger failed.
- A rule is stale, ambiguous, or mismatched with real usage.
- The AI made an execution mistake the user had to correct (wrong post, mismatched item, skipped step, and the like), and a prompt/skill/config change could prevent its recurrence — a defect, not a preference, so a single occurrence qualifies.
- The user corrected the AI's approach, and the correction applies to similar tasks and can be captured in a prompt, skill, or config to prevent recurrence. One occurrence qualifies. A one-off preference or routine clarification alone does not qualify.

For one-off preferences (user taste, not a defect), keep an internal note instead of proposing.

### When not to propose

- Not mid-task; propose only at the Completion-Time Check or when the user explicitly asks (e.g. "anything else?").
- Not at conversation start.
- Not for `ai/common/characters/`.
- Not for broader automatic activation surfaces unless the user explicitly asks.
- Not after the same topic was declined or deferred in this session.
- Not for a single corrective retry in the same turn, with no additional user input, after which the original task resumes and completes. This exclusion does not apply to additional user confirmation or instructions, a second retry, a task that does not resume or is interrupted, a dangerous operation, or the same root cause recurring in the session.

### Completion-Time Check

After implementation, fix, configuration, review, or investigation-delivery tasks, and after other completed tasks with a reusable user correction of the AI's approach, check the whole session against every "When to propose" criterion and collect all qualifying candidates, not only the first. Run this after Temp File Cleanup and the Post-Implementation Workflow git action; follow the final reply format in the shared prompt.

- Any candidate qualifies (including a `### 自己改善引き継ぎ` record carried in an executed plan): load the `prompt-self-improvement` skill and follow its "Opportunistic Improvement Proposals" section for presentation, ordering, and per-proposal approval.
- None qualify: report no proposal in the shared prompt's Self-Improvement Check format, do not load the skill, and do not raise a confirmation question.
