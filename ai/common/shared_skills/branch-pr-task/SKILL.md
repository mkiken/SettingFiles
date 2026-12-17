---
name: branch-pr-task
description: Implement a request on a new branch cut from a proposed parent branch, then open a PR to that parent. Use for `$branch-pr-task` or an explicit branch-to-PR workflow.
---

# Branch PR Task

Invoke as `$branch-pr-task <implementation request>`. Treat the text after the invocation as the implementation request. If it is empty, ask for it through the platform's user-confirmation mechanism before changing anything.

Work in a newly created worktree, leaving the invoking worktree unchanged. Defer the ambient post-implementation commit/push confirmation until this workflow finishes; the single confirmation below replaces it.

## Preconditions

Stop and report if `git symbolic-ref --short HEAD` fails (detached `HEAD`).

Record the invoking worktree path, branch, HEAD, and `git status --porcelain` (including untracked files). If dirty, list the changed paths and ask exactly these choices through the platform's user-confirmation mechanism before creating anything:

1. `そのまま進める`
2. `中止する`

Continue only on explicit `そのまま進める`. Never stash, clean, reset, or commit the invoking worktree's changes to proceed.

## Choose the parent branch and branch name

1. `git fetch origin`.
2. Use branch names relative to `origin` for display, comparison, and `<parent>`. List the current branch if it exists on `origin`, then the default branch named by `refs/remotes/origin/HEAD`, then up to 2 other `origin` branches by descending committer date. Strip only the `refs/remotes/origin/` prefix from remote refs, skip symbolic refs in the listing, and keep the first occurrence of each name.
3. Pick one recommendation from the request: a branch or feature the request names, else the current branch when it is not the default branch, else the default branch.
4. Derive `<type>/<kebab-slug>` (`feat`, `fix`, `refactor`, `docs`, `chore`) from the request. If the local or `origin` branch exists, append `-2`, `-3`, and so on.
5. Ask through the platform's user-confirmation mechanism in one call with two separate questions:
   - Parent branch: the recommended parent first, then the other candidates.
   - Branch name: the derived name first, plus one alternative derived name (e.g. a different type or shorter slug).

   The user corrects either through that question's free-form input.

## Create the worktree

Resolve the main worktree path from `git worktree list --porcelain`. In its parent directory, form the new worktree path from the confirmed branch name, replacing `/` with `-`. Display the resolved path before creation. If the path already exists, preserve it and stop.

Create the branch and worktree from the confirmed parent, not from the invoking `HEAD`:

```bash
git worktree add --track -b <branch> <path> origin/<parent>
```

Record the expected `origin/<parent>` commit before creation. Verify that exactly one registered worktree has the intended path and branch, and that its `HEAD` equals that commit. On path collision, creation failure, or verification mismatch, stop and report the remaining path, branch, and observed state; do not retry with a different base or clean up ambiguous state.

In Herdr, register the verified worktree for the invoking tab using the command in task-completion’s **Check the Herdr lazygit target**. Continue on failure and check again before confirmation. Whenever cleanup verifies removal of this worktree, follow worktree-task’s **Clear Herdr task-worktree context**.

Run implementation, tests, commit, push, and PR creation from the verified worktree.

## Implement

Apply the request, obeying the repository's instructions (`CLAUDE.md` / `AGENTS.md`). Verify with the repository's documented test command scoped to the changed paths; if none exists, run the narrowest command that exercises the change and say so when nothing is executable. Remove only temporary artifacts created during this run. Do not commit during implementation.

If the worktree is clean and its `HEAD` remains at the recorded starting commit, remove the worktree with `git worktree remove <path>`, then delete the branch with `git branch -d <branch>`. Verify independently that both are absent and report the empty result; skip every step below. If no task changes remain but additional commits exist, preserve the worktree and branch and report them instead.

## Confirm once

Show the changed paths, verification results, the commit message (following the repository's convention), the PR title, and the PR body. Run task-completion’s **Check the Herdr lazygit target** with the verified task worktree before presenting the choices. Ask exactly these options through the platform's user-confirmation mechanism:

1. `はい、作成する`
2. `titleを修正したい`
3. `bodyを修正したい`
4. `キャンセル`

On a modification choice, collect the correction, re-display, and ask again. On `キャンセル`, leave all changes uncommitted in the new worktree, report its path and branch, and stop. Commit, push, and PR creation happen only after `はい、作成する`.

### PR title and body

Write the title and body per the `pr-create-by-branch` skill's Determine Title and Generate Body sections, including its PR Body Format, Task-Based Pull Requests, and Review Focus Points rules. Take the content from this task's changes (not a branch comparison), and finish the Review Focus Points check before `Confirm once`.

## Commit, push, and create the PR

1. Stage only the paths changed for this task with explicit `git add <paths>`; never `git add -A` or `git add .`.
2. Verify the staged diff holds only intended hunks, then commit in the repository's message convention. On failure, preserve the state, report, and stop.
3. Push the new branch without force: `git push -u origin <branch>`. On failure, report and stop.
4. Create the PR with the body on stdin:

```bash
/bin/cat <<'PREOF' | gh pr create --base <parent> --title "<title>" --body-file -
<PR body>
PREOF
```

Verify independently: `git log -1`, `git ls-remote origin <branch>` equals the local `HEAD`, and `gh pr view --json url,baseRefName` reports base `<parent>`. Report an unmet check instead of claiming success.

After all checks pass, confirm the worktree is clean and its `HEAD` is the verified pushed commit. Remove only that worktree with `git worktree remove <path>` and independently verify its registered entry is absent and the PR branch still exists. Keep the branch. On cancellation, failure, remaining files, or additional commits, preserve and report the worktree path and branch. Never use force for cleanup.

## Report

Display the PR URL, then always display 「リマインド: PRのレビュワー設定を忘れないでください。」 Do not check whether reviewers are already assigned and do not offer to set them. Follow the full post-creation procedure in the Task-Based Pull Requests section of the `pr-create-by-branch` skill's PR Body Format for each related task.
