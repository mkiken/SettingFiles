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
