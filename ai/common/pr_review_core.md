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
