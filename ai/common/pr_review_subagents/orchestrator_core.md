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
