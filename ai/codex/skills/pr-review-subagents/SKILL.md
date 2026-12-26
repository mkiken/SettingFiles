---
name: pr-review-subagents
description: >
  Review the current or specified GitHub PR with seven specialist Codex
  subagents. Accepts an optional PR number and extra review instructions.
---

## Instructions

Review a PR with seven read-only specialist Codex subagents.

Inputs: parse the user's message as `[prNumber] [additionalInstructions...]`. If the first PR-like token is a PR number (`123` or `#123`) or PR URL, use it as `<PR_NUMBER>` and treat the rest as `<ADDITIONAL_INSTRUCTIONS>`. Otherwise, resolve the current branch's PR and treat any remaining request text as `<ADDITIONAL_INSTRUCTIONS>`:

```bash
gh pr view --json number --jq .number
```

Use only `<PR_NUMBER>` in gh commands.

### Gather Once

Fetch context in the parent session:

```bash
gh pr view <PR_NUMBER> --json title,body,baseRefName,baseRefOid,headRefName,headRefOid,url,files,commits
gh pr diff <PR_NUMBER>
bash ~/.config/ai-pr/bin/format_pr_diff_with_line_numbers.sh <PR_NUMBER>
gh repo view --json nameWithOwner
git branch --show-current
git rev-parse HEAD
bash ~/.config/ai-pr/bin/fetch_existing_comments.sh <PR_NUMBER>
```

Local mode = current branch matches `headRefName`, `git rev-parse HEAD` matches `headRefOid`, **and** `git cat-file -e '<baseRefOid>^{commit}'` succeeds. If any check fails, use remote mode: subagents must inspect the PR head with `gh api`, not local files. This prevents unpushed or unrelated local commits, or a missing PR base commit, from contaminating the review.

Capture the full and line-numbered diffs through the configured large-output path, using source labels unique to the PR and `headRefOid`. Count the line-numbered diff before expanding it in the parent context.

Before spawning, derive a compact existing-comment manifest from the NDJSON. Include one record for every top-level inline thread (`kind=inline` and `in_reply_to_id=null`) with `id`, `path`, `line`, `start_line`, `is_resolved`, `is_outdated`, `thread_id`, `ai_origin`, and a concise body excerpt that preserves the root cause and requested fix. Keep the full NDJSON in the parent for final aggregation.

Pass every subagent directly: PR number, metadata, repo owner/name, the compact comment manifest, local mode, base/head names, `baseRefOid`, `headRefOid`, and `<ADDITIONAL_INSTRUCTIONS>`. For a line-numbered diff of at most 100 lines, also pass both diffs directly. For a larger diff, do not paste either full payload; pass the changed-file list and captured source labels instead. Every subagent must inspect every changed file and its relevant diff at the exact PR revisions (local mode: local head file plus `git diff <baseRefOid>...<headRefOid>`; remote mode: `gh api` contents at `headRefOid` plus the PR-files patch). Indexed snippets alone are insufficient. Do not refetch the whole PR diff or make duplicate detection depend only on an indexed source. Each subagent's focus and review rules are in its definition.

### Spawn

Run all seven exactly once, parallelized up to the child-agent slots available at runtime:

- `pr_reviewer_bugs`
- `pr_reviewer_security`
- `pr_reviewer_design`
- `pr_reviewer_history`
- `pr_reviewer_tests`
- `pr_reviewer_performance`
- `pr_reviewer_claims`

If fewer than seven child-agent slots are available, use waves. Launch the maximum safe number, start the next specialist whenever a slot becomes free, and continue until all seven have completed. Never combine review dimensions merely to fit the slot limit.

For the adversarial verification stage in the core below, the verifier subagent is `pr_review_verifier`: spawn it once as a fresh subagent with exactly the payload the core specifies, only when findings exist.

Each subagent stays read-only and returns Japanese findings in its configured format.
Read-only includes not creating scratch files: never redirect diffs, comments, or command output to files in the repository or elsewhere.
Inspect the passed context or indexed sources, or run read-only commands directly.

### Large-Output Invariants

Fetch each gather target at most once. Preserve the full raw payload for final aggregation, but return only bounded derived results to the parent — the shared `Dynamic Result Output` rule's count-and-summarize threshold applies here. Never repeat a fetch to recover data that the configured large-output path already captured. When the large-output path writes temp files (e.g. a redirected diff or comment dump), write them under the session scratchpad directory, never inside the reviewed repository's working tree — a file left there stays untracked and makes later tooling treat the repository as dirty. If one does end up in the repository, delete it with `trash` (never `rm`) before finishing the review.

When an indexed capture contains both a bounded derived section and its raw payload, query only the derived section's marker, not field names shared with the raw payload. Do not add queries merely to satisfy generic query-count guidance; keeping the raw payload out of the parent context takes precedence.

### Context Handoff

Embed the compact existing-comment manifest records in every specialist's task payload. References to parent tool output, indexed sources, source labels, or inherited/forked context do not count as direct handoff.

### Additional Review Instructions

If `<ADDITIONAL_INSTRUCTIONS>` is non-empty, ensure every specialist received it and use it to prioritize aggregation. It must not override mandatory duplicate detection, line-number, safety, or output-format rules.

### Practicality of Findings

Require a concrete failure path and impact under current usage conditions. Do not request fixes based only on stacked assumptions about future cases. Present low-frequency, low-impact issues as deferral candidates with a reason, rather than immediate fix requests. Never exclude security issues, data loss, or explicit requirement violations solely because they are rare. Preserve existing priority, confidence, and verification rules; do not create issues automatically.

### Aggregate

1. Drop "no findings" messages from final findings but count them as zero in the summary.
2. Remove inter-agent duplicates (same root cause at the same file/line); keep the clearest, highest-confidence finding.
3. Recheck existing comments NDJSON. Skip a duplicate — same path within ±5 lines and same root cause, or same target symbol/concept fixable by the same change — with duplicate confidence >= 70, regardless of `is_resolved` / `is_outdated`. Below 70, or when the finding needs a different fix, keep it. Collect skipped findings for `[既コメント済]`; when the matched comment is resolved or outdated, say so in the reason (e.g. `resolved済みの既存コメント #<id> と同一根本原因`).
4. Route `[既存コード]` findings (critical pre-existing issues) to `## 既存コードに関する指摘`, keeping the critical category in the detail line.
5. Route all other test-related findings to `## テストに関する指摘` regardless of source agent. Pre-existing-vs-changed is decided first: a `[既存コード]` finding about tests goes to `## 既存コードに関する指摘`.
6. Same-root-cause cross-agent overlaps: bug + missing test → keep the bug, mention the test gap as supporting detail unless a distinct test change is required; bug + security vulnerability → keep the security finding (attack framing drives the fix), fold the bug behavior into its detail; history + design → keep the design finding (the cited counterpart path points at the fix), fold the commit evidence into its detail; 主張検証 + any code-level finding (bug/security/design/tests) → keep the code-level finding, fold the claim-vs-reality evidence (quoted claim + source) into its detail — a 主張検証 finding stands alone only when no code-level finding covers the mismatch. A merged finding takes the highest confidence and 影響度 of the pair.
7. Keep only actionable findings requiring a concrete response — no praise, compliance confirmations, or non-actionable observations.
8. Assign priority from 影響度 × 信頼度 per the Output Format section below. If an agent omitted 影響度, infer it from category and description.
9. Every finding needs `[path:line]` backed by 行番号根拠 (`[path:~line]` only for pre-existing code outside the diff). Drop findings with missing, `OLD`, deleted, or approximate line evidence. Require the path, line number, and snippet to match the line-numbered diff. For a critical `[既存コード]` finding outside the diff, verify those three against the unchanged root-cause line at `headRefOid` instead. Drop any mismatch. Spot-check suspicious anchors against the head-revision file. Never show 行番号根拠 in final output.
10. For any finding that depends on a specific external CLI/API/parser/library behavior or output format, require a minimal reproduction against the applicable version or an authoritative primary source. If neither is available, report it only as `要検証` with confidence below 75, or drop it. This applies at every priority level; code-only claims do not need this extra verification.

### Final Format

Finding-header 領域 labels: バグ検出, セキュリティ, 設計品質, Git履歴, テスト品質, パフォーマンス, 主張検証.

Prepend this summary table before the first priority section of the Output Format skeleton below:

```markdown
## レビューサマリー

| 領域 | 指摘数 | 最高信頼度 |
| ---- | ------ | ---------- |
| バグ検出 | N | XX |
| セキュリティ | N | XX |
| 設計品質 | N | XX |
| Git履歴 | N | XX |
| テスト品質 | N | XX |
| パフォーマンス | N | XX |
| 主張検証 | N | XX |
```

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

If at least one actionable finding remains, append:

> To post any findings as GitHub PR comments, use the `pr-comment-post` skill:
> Tell me: "pr-comment-post スキルで 1 3 5 を投稿して" (specifying item numbers)
