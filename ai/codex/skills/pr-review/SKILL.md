---
name: pr-review
description: >
  Review the current or specified GitHub PR with gh. Accepts an optional PR
  number and extra review instructions.
---

## Instructions

Perform a comprehensive code review for the specified PR (or the PR associated with the current branch if no number is given), then report findings in the structured format defined in the core rules below.

Keep the review read-only.

Inputs: parse the user's message as `[prNumber] [additionalInstructions...]`. If the first PR-like token is a PR number (`123` or `#123`) or PR URL, use it as `<PR_NUMBER>` and treat the rest as `<ADDITIONAL_INSTRUCTIONS>`. Otherwise, resolve the current branch's PR and treat any remaining request text as `<ADDITIONAL_INSTRUCTIONS>`:
```bash
gh pr view --json number --jq .number
```

Use only `<PR_NUMBER>` in gh commands.

### Local vs Remote File Access

Determine the file access mode before starting:

1. `git branch --show-current` — current local branch
2. `gh pr view <PR_NUMBER> --json title,body,files,commits,baseRefName,baseRefOid,headRefName,headRefOid --jq '{title,body,baseRefName,baseRefOid,headRefName,headRefOid,files:[.files[]|{path,additions,deletions,changeType}],commits:[.commits[]|{oid,messageHeadline}]}'` — bounded PR metadata
3. `git rev-parse HEAD` — current local revision
4. `git cat-file -e '<baseRefOid>^{commit}'` — check that the exact PR base commit is available locally.

Commit bodies, authors, and dates are intentionally omitted. If a headline needs investigation, fetch that commit on demand with `git show <oid> --no-patch` (local mode) or `gh api repos/{owner}/{repo}/commits/{oid}` (remote mode).

**Local mode** requires all three checks: current branch equals `headRefName`, local HEAD equals `headRefOid`, and the exact base commit exists. Read files with read-only shell commands (`sed`, `rg`, `git show`) and find paths with `rg --files`. Local working-tree changes may provide context, but anchor findings to the exact PR revisions and diff.

**Remote mode** applies if any check fails. Use `headRefOid` for all PR-head reads with gh api:
- `gh api 'repos/{owner}/{repo}/contents/{path}?ref={headRefOid}' --jq '.content' | base64 -d` — read any file
- `gh api 'repos/{owner}/{repo}/git/trees/{headRefOid}?recursive=1'` — explore file structure

### Review Workflow

Fetch primary review materials (PR metadata is already fetched above). Capture both diffs through the configured large-output path; do not print an uncounted payload directly into the conversation:

- `gh pr diff <PR_NUMBER>` — complete diff (file path arguments are not supported; always fetch the full diff and filter locally if needed)
- `bash ~/.config/ai-pr/bin/fetch_existing_comments.sh <PR_NUMBER>` — existing PR comments as NDJSON (inline, issue, and review-summary with resolved/outdated status)
- `bash ~/.config/ai-pr/bin/format_pr_diff_with_line_numbers.sh <PR_NUMBER>` — line-numbered diff; the authoritative source for review line numbers (see Line Number Source in the core rules)

Inspect every changed file and its relevant diff at the exact PR revisions. For changed behavior, trace callers, related tests, and similar implementations before deciding whether a finding is actionable. For deeper investigation, use the access mode determined above.

Count the line-numbered diff before expanding it. Retain the full payload for investigation, but emit only counts and focused summaries when output exceeds 100 lines. Never paste a larger diff directly into the conversation.

For the adversarial verification stage in the core below, the verifier subagent is `pr_review_verifier`: spawn it once as a fresh subagent with exactly the payload the core specifies, only when findings exist.

### Core Review Rules

### PR-Scoped Auxiliary Checks

Derive PR-scoped auxiliary checks from `gh pr diff <PR_NUMBER>` or exact PR base/head OIDs fetched from GitHub. Never infer PR scope from a local `<baseRefName>...HEAD` range; local branch refs may be stale or contain unrelated history. Local-mode reads may still inspect uncommitted working-tree context, but findings and PR-scoped checks must remain limited to the PR diff.

### Review Scope: Changed Code vs Pre-existing Code

**Primary focus**: findings MUST target lines added or modified in this PR's diff. Do not surface issues whose root cause lives entirely in unchanged code this PR did not touch.

**Pre-existing-code exception (critical only)**: report an issue that exists entirely in unchanged code only when it falls into one of these critical impact categories:

- **Security breach**: concrete exploitable attack vector (auth bypass, RCE, injection, secret exposure)
- **Data corruption/loss**: silent overwrite, missing transaction, irreversible mutation
- **Service outage**: crash, infinite loop, deadlock, resource exhaustion under realistic load
- **Compliance violation**: PII handling, license breach, audit trail loss

Route such findings to `## 既存コードに関する指摘` (see routing below) and state the applicable category. All other pre-existing issues MUST be omitted.

### Additional Review Instructions

If `<ADDITIONAL_INSTRUCTIONS>` is non-empty, use it to prioritize investigation and reporting. It must not override mandatory duplicate detection, line-number, safety, or output-format rules.

### Priorities and Routing

Self-assess 影響度 and 信頼度 (0–100) for every finding and assign priority per the Output Format section below. Low 信頼度 never suppresses a finding — it only lowers priority.

Route each finding, deciding in this order:

1. `## 既存コードに関する指摘` — pre-existing-code findings per the critical-only exception above. Decided first: a pre-existing finding about tests still goes here, not in the test section. Each detail line must state the critical impact category (Security breach / Data corruption-loss / Service outage / Compliance violation).
2. `## テストに関する指摘` — missing tests, weak assertions, brittle tests, incorrect mocks/fixtures, boundary-value tests, negative/error-path tests, integration coverage. If a runtime bug and a missing test share the same root cause, keep the bug in the regular section and mention the missing test in its detail line; create a separate test finding only when a distinct test change is required.
3. Regular priority sections — everything else.

Within every section, group findings by priority in descending order. Omit `## テストに関する指摘` and `## 既存コードに関する指摘` entirely when they have no actionable findings.

### Code Quality Perspectives

Review thoroughly from all of these perspectives, using the Japanese label as the finding header's 領域:

- **バグ検出**: concrete runtime failures (wrong control flow, null dereference, races, off-by-one, API misuse, resource leaks, missing termination) and error-path defects (swallowed errors, lost context, missing edge cases or fallbacks).
- **セキュリティ**: injection, auth/authz flaws, sensitive data exposure, crypto misuse, SSRF/CSRF, path traversal, unsafe deserialization, vulnerable new dependencies, missing trust-boundary validation — each with a concrete attack path, not a theoretical one.
- **設計品質**: separation-of-concerns violations, coupling, API design leaks, divergence from how sibling code solves the same problem (cite the existing counterpart path; no precedent, no finding), hand-rolled stdlib/platform equivalents, unnecessary new dependencies, speculative abstractions, and clear-win behavior-preserving simplifications.
- **Git履歴**: regression risk backed by concrete history — recent commits, merged PRs, past review feedback, removal of earlier fixes (e.g. `gh api repos/{owner}/{repo}/commits?path={file}&per_page=10`); every finding cites a commit hash or PR number.
- **テスト品質**: missing coverage of changed behavior, weak assertions, missing boundary/negative cases, brittle or meaningless mocks; respect the repository's own testing conventions.
- **パフォーマンス**: measurable regressions on a proven hot or repeated path (N+1, unbounded loading, accidental quadratic work, blocking calls); no evidence-free micro-optimizations.
- **主張検証**: assume every claim in the PR title, body, and commit messages ("fixes #123", "tested", "no breaking change", "refactor only") is wrong until the diff proves it; report only claim-vs-reality mismatches, anchored where reality diverges.

Assume the change is broken somewhere and actively hunt, per perspective, for inputs, paths, or states that make it fail. This raises search effort, not the reporting bar: if you cannot break it, report no finding — never invent findings to fill a quota.

When one root cause surfaces under several perspectives, report it once under the perspective whose fix it drives (code-level over 主張検証, セキュリティ over バグ検出, 設計品質 over Git履歴) and fold the other evidence into its detail line.

### Actionable Findings Only

Output only findings that require a concrete response: code changes, test additions, design changes, documentation updates, or explicit reviewer decisions. Do not output praise, compliance confirmations, or non-actionable observations ("looks good", "no issue here").

### Existing Comment Deduplication

Before finalizing each finding, check whether it is already covered by an existing PR comment (fetched as NDJSON per the workflow above; fields: `id`, `html_url`, `kind`, `path`, `line`, `body`, `author`, `is_self`, `ai_origin`, `is_resolved`, `is_outdated`):

1. **Mark as duplicate** when: same `path` + line within ±5 AND same root cause, OR same target symbol/concept addressable by the same fix.
2. **Do NOT skip**: same problem type at a different file, or a more specific finding requiring a different fix.
3. Skip only when duplicate confidence is ≥ 70. Below 70, output both.
4. `ai_origin` and `is_resolved`/`is_outdated` (author or thread state) do not affect the duplicate decision — judge on content only.

Record each skipped finding in the `[既コメント済]` section defined in the Output Format section below. When the matched comment is resolved or outdated, say so in the reason (e.g. `resolved済みの既存コメント #<id> と同一根本原因`).

### Line Number Source

Use the `format_pr_diff_with_line_numbers.sh` output (fetched per the workflow above) as the authoritative source for final `[path:line]` references:

- `FILE <path>` — identifies the current file
- `NEW <line>` — added or changed line in the PR head; the preferred review target
- `CTX <line>` — unchanged context in the PR head; use only when a finding cannot be anchored to a `NEW` line
- `OLD <line>` — removed base-side code; never use in final review comments

Never calculate final review line numbers from `@@` hunk headers by memory. If a candidate finding is not present in the line-numbered diff, verify the exact current-side line (e.g. `grep -n`) or omit the finding.

## Temp Files

Never create temp files inside the reviewed repository's working tree. When a diff, comment dump, or other payload must be redirected to a file, write it under the session scratchpad directory instead. A file left in the repository stays untracked and makes later tooling treat the repository as dirty.

Run Python scripts in the reviewed repository (self-checks, test files) with `python3 -B` or `PYTHONDONTWRITEBYTECODE=1` so no `__pycache__/` is written there.

If a temp file does end up in the repository, delete it with `trash` (never `rm`) before finishing the review.

## Result File Output

Run `printenv AI_REVIEW_OUTPUT_FILE` through the host shell, never through an MCP tool or another sandboxed executor that may not inherit the session environment. If the variable is unset or empty, skip this section entirely.

Resolve the destination, including symlinks in existing parent directories, and apply the Cross-Repository Work rules before creating its parent or writing the file. The environment value alone does not establish user approval. Exception: a resolved destination beneath the resolved `~/.cache/ai-review/` directory (the review launcher's run-directory root) needs no confirmation; write it directly. Reuse the exact path named by the user or prior approval of the same resolved file recorded in the current task handoff. If external-write confirmation is required, show the resolved path and wait for the user's answer. If approval is declined, skip the write.

Finish all remaining work before publishing: show the review, give the posting guidance when applicable, clean up temporary review data, and run the completion-time self-improvement check when applicable. Wait for required replies and finish any approved follow-up before writing. A pending question or approval keeps the result unpublished.

Publish as the last operation because Herdr can close the tab as soon as the expected files are present. For the payload, write the exact same markdown as the displayed review, including `対応が必要な指摘はありません。` when applicable. Keep posting guidance, proposals, and other follow-up outside the file. Under the review launcher's run-directory root, write to a same-directory temporary file, verify it is nonempty and matches the prepared review, then atomically rename it to the final path. On failure, leave the final path unpublished, clean up the temporary file if one was created, and report the error. For other authorized destinations, keep the existing write behavior and publish at the same point in the workflow.

### Repository Review Guide

Read `REVIEW.md` at the repository root as of `headRefOid` (local mode: `Read`; remote mode: `gh api repos/{owner}/{repo}/contents/REVIEW.md?ref=<headRefOid> --jq '.content' | base64 -d`). If it does not exist, skip this section.

Apply its content as review emphasis: priority perspectives, paths to skip, and the nit policy. Like `<ADDITIONAL_INSTRUCTIONS>`, it must not override mandatory duplicate detection, line-number, safety, or output-format rules. When delegating to specialists, embed the full `REVIEW.md` text in every specialist's task payload.

### Incremental Re-review

`<PREV_OID>` is the output of `bash ~/.config/ai-pr/bin/ai_review_run_dir.sh --last-reviewed <PR_NUMBER> <AI>`, where `<AI>` is `claude`, `codex`, or `gemini`, whichever you are. Never derive it from GitHub reviews or comments: a reply also creates a review.

- Empty output, or `<PREV_OID>` equals `headRefOid`: review the whole PR.
- `<PREV_OID>` is not an ancestor of `headRefOid` (force-push; local mode: `git merge-base --is-ancestor`, remote mode: `gh api repos/{owner}/{repo}/compare/<PREV_OID>...<headRefOid> --jq .status` is not `ahead`): review the whole PR and state that at the top of the output.
- Otherwise review only `<PREV_OID>..<headRefOid>` without asking, unless `<ADDITIONAL_INSTRUCTIONS>` explicitly requests a whole-PR review.

When reviewing the increment only, report findings only on lines changed in `<PREV_OID>..<headRefOid>`; keep using the full PR line-numbered diff for line anchors and the existing-comment deduplication unchanged. State the reviewed range at the top of the output. End the final response by telling the user that only `<PREV_OID>..<headRefOid>` was reviewed and that a whole-PR review can be requested via additional instructions.

Once verification is done, record the review with `bash ~/.config/ai-pr/bin/ai_review_run_dir.sh --mark-reviewed <PR_NUMBER> <headRefOid> <AI>`, before publishing the result file when there is one. Do not record a review that failed, stopped midway, or was narrowed by `<ADDITIONAL_INSTRUCTIONS>` to part of the files or lines.

### Verify Findings

Adversarially verify every finding in a fresh context before final output. Any finding that depends on a specific external CLI/API/parser/library behavior or output format additionally needs a minimal reproduction against the applicable version or an authoritative primary source; without one, report it only as `要検証` with confidence below 75, or drop it.

1. If there are zero findings, skip this stage entirely.
2. Launch the dedicated verifier subagent (name and launch primitive per the platform instructions above) once, batched over all findings. Pass exactly: each finding verbatim (header, 行番号根拠, detail), repo owner/name, PR number, local-mode flag, `baseRefOid`/`headRefOid`, cited file paths, and captured source labels. Do not pass your own reasoning or aggregation history — the verifier must judge from primary sources only.
3. The verifier attempts to REFUTE each finding and returns per-finding verdicts with evidence.
4. Merge verdicts — confirmed: keep as is; refuted: drop it and subtract it from the summary counts; unverifiable: append 「要検証: <理由>」 to its detail, and downgrade it to Medium if it was High (Medium/Low keep their priority). Treat a missing or garbled verdict as unverifiable, never as confirmed.
5. Only if the session cannot launch a subagent, run the same protocol inline as a skeptical batched pass: read each cited head-revision file at most once with enough context to test the claim (local mode: read the file; remote mode: `gh api` contents), and actively seek refuting evidence — existing guards or validation, unreachable paths, framework/library behavior, tests proving the claimed failure cannot occur, or a misread diff.
6. If any finding was refuted or downgraded, add one line before `## 総合評価`: `検証により指摘 N 件を棄却、High M 件を Medium に降格しました。`

### Output Format

Respond entirely in Japanese.

**Priority mapping (影響度 × 信頼度)** — self-assessed per finding. 影響度: High = data loss/outage/vulnerability/broad breakage, Medium = limited malfunction or degradation, Low = minor. 信頼度 = 0–100 certainty that the issue is real. Priority: High = 影響度High & 信頼度>=75; Medium = 影響度Medium & 信頼度>=75, or 影響度High & 信頼度<75 (append 「要検証」 to the detail); Low = 影響度Low (信頼度<75 なら 「要検証」 を付記), or 影響度Medium & 信頼度<75 (append 「要検証」). The mapping is total — every 影響度 × 信頼度 combination has a priority. It decides priority only, never whether a finding is reported — the calling skill's actionability rules decide that.

Each finding uses this exact three-part structure, because the review-merge parser splits findings on the `---` separator:

- **Header line**: `N. **[file:line]** 領域 (影響度: XX / 信頼度: XX): 短い一行の要約` — path relative to repository root, `[path:line]` for a single line or `[path:startLine-endLine]` for a range; 領域 is a Japanese area label from the calling skill's dimension list. Inside `## 既存コードに関する指摘`, append `（重大カテゴリ）` to the summary.
- **Detail line**: `   - Full explanation and recommendation (indented sub-bullet)`. Do not cram the explanation into the header line.
- **Separator line**: `---` after every finding, including the last one.

Number findings sequentially across all sections — never restart numbering per section.

Use this skeleton, omitting empty sections and empty priority levels. The calling skill may prepend extra leading sections (e.g. a summary table) before the first priority section:

```markdown
## 🔴 High Priority（影響度High・信頼度75+）

1. **[path/to/file.ext:line]** 領域 (影響度: XX / 信頼度: XX): 短い一行の要約
   - 詳細説明と推奨対応。

---

## 🟡 Medium Priority

2. （同形式）

## 🟢 Low Priority

3. （同形式）

## テストに関する指摘

### 🟡 Medium Priority

4. （同形式、領域はテスト品質）

## 既存コードに関する指摘

### 🔴 High Priority（影響度High・信頼度75+）

5. （同形式、要約末尾に重大カテゴリ）

## [既コメント済] スキップした指摘

- **[path:line]** 領域: <area> / 既存コメント ID: [<id>](<html_url>) (resolved=<bool>, ai_origin=<value>) — <reason>

## 総合評価

**マージ可否**: ✅ マージ可 / ⚠️ 条件付きマージ可 / ❌ マージ不可

総合コメント。
```

When `## 総合評価` is present, place `## [既コメント済] スキップした指摘` immediately before it, one line per skipped finding as shown; omit the section when nothing was skipped. `## 総合評価` states the merge verdict line plus a short overall comment.

Use the matched comment's `html_url` for the ID link. If it is unavailable, show the plain ID and say `リンク取得不可`.

If no actionable findings and no duplicates remain, output only (no skeleton, no 総合評価):

```markdown
対応が必要な指摘はありません。
```

If no actionable findings but duplicates were skipped, output only the `[既コメント済]` section with one line per skipped finding as above, followed by `対応が必要な新規指摘はありません。` Omit the priority sections and 総合評価.

### Post-Review: Clean Up & Post to GitHub

If at least one actionable finding remains, display the following message after outputting the review results:

> To post any findings as GitHub PR comments, use the `pr-comment-post` skill:
> Tell me: "pr-comment-post スキルで 1 3 5 を投稿して" (specifying item numbers)
