---
name: pr-review
allowed-tools: Bash(gh:*), Bash(git:*), Bash(/bin/cat:*), Bash(bash ~/.config/ai-pr/bin/fetch_existing_comments.sh:*), Bash(bash ~/.config/ai-pr/bin/format_pr_diff_with_line_numbers.sh:*), Bash(bash ~/.config/ai-pr/bin/ai_review_run_dir.sh --last-reviewed:*), Bash(bash ~/.config/ai-pr/bin/ai_review_run_dir.sh --mark-reviewed:*), Read, Glob, Task
description: "Comprehensive PR review using gh command; detects the current branch's PR when no number is given"
model: opus
argument-hint: "[prNumber] [additionalInstructions...]"
disable-model-invocation: true
---

## Instructions

Use the gh command to fetch and analyze the target PR for comprehensive code review, then report findings in the structured format defined in the core rules below.

Inputs: parse `$ARGUMENTS` as `[prNumber] [additionalInstructions...]`. If the first token is a PR number (`123` or `#123`) or PR URL, use it as `<PR_NUMBER>` and treat the rest as `<ADDITIONAL_INSTRUCTIONS>`. Otherwise, resolve the current branch's PR and treat all arguments as `<ADDITIONAL_INSTRUCTIONS>`:

```bash
gh pr view --json number --jq .number
```

Use only `<PR_NUMBER>` in gh commands. If `<ADDITIONAL_INSTRUCTIONS>` is non-empty, apply it as review emphasis without overriding mandatory duplicate detection, line-number, safety, or output-format rules.

### Local vs Remote File Access

Determine the file access mode before starting:

1. `git branch --show-current` — current local branch
2. `gh pr view <PR_NUMBER> --json title,body,files,commits,baseRefName,baseRefOid,headRefName,headRefOid --jq '{title,body,baseRefName,baseRefOid,headRefName,headRefOid,files:[.files[]|{path,additions,deletions,changeType}],commits:[.commits[]|{oid,messageHeadline}]}'` — bounded PR metadata
3. `git rev-parse HEAD` — current local revision
4. `git cat-file -e '<baseRefOid>^{commit}'` — check that the exact PR base commit is available locally

Commit bodies, authors, and dates are intentionally omitted. If a headline needs investigation, fetch that commit on demand with `git show <oid> --no-patch` (local mode) or `gh api repos/{owner}/{repo}/commits/{oid}` (remote mode).

**Local mode** requires all three checks: current branch equals `headRefName`, local HEAD equals `headRefOid`, and the exact base commit exists. Investigate with the `Read` tool (faster, includes uncommitted local changes) and the `Glob` tool (e.g. `Glob("src/**/*.ts")`); anchor findings to the exact PR revisions and diff.

**Remote mode** applies if any check fails (e.g. a matching branch name whose local HEAD lags the PR head). Use `headRefOid` for all PR-head reads with gh api:

- `gh api repos/{owner}/{repo}/contents/{path}?ref={headRefOid} --jq '.content' | base64 -d` — read any file
- `gh api repos/{owner}/{repo}/git/trees/{headRefOid}?recursive=1` — explore file structure

### Review Workflow

Fetch primary review materials (PR metadata is already fetched above):

- `gh pr diff <PR_NUMBER>` — complete diff (file path arguments are not supported; always fetch the full diff and filter locally if needed)
- `bash ~/.config/ai-pr/bin/fetch_existing_comments.sh <PR_NUMBER>` — existing PR comments as NDJSON (inline, issue, and review-summary with resolved/outdated status)
- `bash ~/.config/ai-pr/bin/format_pr_diff_with_line_numbers.sh <PR_NUMBER>` — line-numbered diff; the authoritative source for review line numbers (see Line Number Source in the core rules)

For deeper investigation (files outside the diff, surrounding context), use the access mode determined above.

For the adversarial verification stage in the core below, the verifier sub-agent is **pr-review-verifier**: launch it once as a fresh Task sub-agent with exactly the payload the core specifies, only when findings exist.

### Core Review Rules

!`/bin/cat ~/.claude/common/pr_review_core.md`

!`/bin/cat ~/.claude/common/pr_review_scope.md`

!`/bin/cat ~/.claude/common/pr_review_verify.md`

!`/bin/cat ~/.claude/common/pr_review_finding_format.md`

### Post-Review: Clean Up & Post to GitHub

If at least one actionable finding remains, display the following message after outputting the review results and cleaning up:

> To post any findings as GitHub PR comments, run:
> `/pr-comment-post <item numbers>` (e.g., `/pr-comment-post 1 3 5`)
