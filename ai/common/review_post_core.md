Post selected review items from a merge run directory to the PR as review comments. Respond in Japanese.

## Inputs

- <RUN_DIR>: run directory containing `merged.json` (see adapter for resolution).
- <ITEM_NUMBERS>: optional space- or comma-separated item ids, overriding state.json.

## Item Selection

1. Read `<RUN_DIR>/merged.json`. `items[].id` are the serial numbers — never renumber.
2. Read `<RUN_DIR>/state.json` when present, including with explicit ids. If <ITEM_NUMBERS> is non-empty, select those ids. Otherwise select from `<RUN_DIR>/state.json` by its `schema_version`: `2` → `items` is keyed by id string with `{"decision": "fix"|"post"|"consider"|"dismiss"|null}` with optional string `note`; select ids whose `decision` is `"post"`. `1` (legacy) → `items` values are `{"reviewed": bool, "adopt": bool}`; select ids with `adopt: true`. Any other `schema_version` → stop and report it. If state.json is missing and no numbers were given, list the available items (`id. [file:line_spec] priority | area: summary`) and ask the user which ids to post.
3. If a selected id has no matching item, or state.json ids do not exist in merged.json (stale state), stop and report the mismatch instead of guessing.
4. For each selected id, read its optional `state.json` v2 `items[id].note` regardless of the saved decision. Missing or whitespace-only notes need no action. If a selected note is present and is not a string, stop before editing or posting and ask the user to save the report again.
5. Build the posting index from the selected items: `N. [file:line_spec] Priority | 領域: 概要` where `N` = item id, Priority from `priority` (high→High, medium→Medium, low→Low), 領域 from `area`, 概要 from `summary`. When `expected_carryover` is non-empty, append ` ⟨{絵文字} {ラベル}⟩` — the same emoji and label as `expected_carryover`, without its surrounding underscores or the `前回対応状況: ` prefix — so the preview and the posted body can never disagree. The 概要 comparison in the posting mechanics ignores this appended carryover marker.
   - Before using the most confident source's detail `text`, inspect it for a report-level summary. If the text starts with the exact heading `## レビューサマリー`, remove that heading and every following line through the line before the next H2 heading. Retain the next H2 heading and all later text. If `## レビューサマリー` appears anywhere else, or no next H2 heading exists, stop before confirmation and report the unrecognized source-text shape; never guess a deletion boundary.
   - This normalization applies only to the inline or individual-fallback finding body. Keep the merged one-line `summary` and the top-level 1–3 sentence review summary required by the posting mechanics.
   - Derive the attribution from every `sources[].ai` in merged.json order with this exact mapping. Build `expected_attribution` using `jq`; do not abbreviate, capitalize heuristically, or infer names:

```bash
expected_attribution=$(jq -r --argjson item_id "$item_id" '
  .items[] | select(.id == $item_id) |
  [.sources[].ai |
    if . == "claude" then "Claude"
    elif . == "gemini" then "Gemini"
    elif . == "codex" then "Codex"
    else error("unknown review source AI")
    end
  ] | "_指摘元: " + join(", ") + "_"
' "$run_dir/merged.json") || exit 1
```

   - Derive the carryover line from `carryover` in merged.json with this exact mapping. Build `expected_carryover` using `jq`; never translate, abbreviate, or invent a label:

```bash
expected_carryover=$(jq -r --argjson item_id "$item_id" '
  .items[] | select(.id == $item_id) | .carryover // "" |
  if . == "" then ""
  elif . == "skipped_before" then "_前回対応状況: ⏭️ 前回スキップ_"
  elif . == "should_be_fixed" then "_前回対応状況: ❓ 前回対応済のはず_"
  elif . == "fixed_before" then "_前回対応状況: 🔁 前回修正済み（再指摘）_"
  elif . == "fix_skipped_before" then "_前回対応状況: ⏸️ 前回修正スキップ_"
  elif . == "fix_rejected_before" then "_前回対応状況: ❌ 前回修正却下_"
  elif . == "posted_before" then "_前回対応状況: 📮 前回コメント投稿済み_"
  elif . == "should_be_posted" then "_前回対応状況: ❓ 前回投稿済のはず_"
  elif . == "post_skipped_before" then "_前回対応状況: ⏸️ 前回投稿スキップ_"
  else error("unknown carryover value")
  end
' "$run_dir/merged.json") || exit 1
```

   - `carryover` absent, `null`, or an empty string yields an empty `expected_carryover` and no carryover line. An unrecognized value fails the `jq` call; stop and report it instead of posting the raw value. This is the previous run's decision/fix outcome for the same finding, unrelated to the head-commit "already addressed" check in the posting mechanics.
   - Unless an approved `post_body` is used as specified below, the posted description body is: the merged `summary`, a blank line, the normalized detail text, a blank line, then `expected_carryover` (only when non-empty) immediately followed by `expected_attribution` as the final line — the two underscore lines are adjacent, with no blank line between them. Always emit the attribution line, including single-source items.
   - Use the selected item's note to revise the description before previewing it, keeping the validated suffixes and explaining any requested point the evidence does not support. Treat the note as drafting guidance; include its wording only when the user explicitly requests it in the public comment.
   - This multi-line body is authoritative for this skill and overrides the shared `pr_post_mechanics_core.md` Posting section's one-line example (`{priority_emoji} **{Priority}** / **{Category}**: {Description}`). Never collapse the body down to that one-line form or drop the detail text to match it, except when using an approved `post_body` — `{Description}` there stands for this section's full body, not a substitute for it.
   - Before confirmation and before every post request, reject the body if it contains `## レビューサマリー`, the summary-table header `| 領域 | 指摘数 | 最高信頼度 |`, or a final line different from `expected_attribution`. Also reject it when `expected_carryover` is non-empty and the second-to-last line differs from `expected_carryover`, or when `expected_carryover` is empty and the body contains `_前回対応状況:` at all. Stop without posting on failure. This rejects `_指摘元: C_`, a hand-written carryover label, and any other abbreviated or mismatched line.
   - Retain each selected item id while constructing its comment payload. Before the Review API request, reject the payload unless its item ids have the same count and exact set as the selected ids: each selected id must appear exactly once, with no extras. A zero-length payload for non-empty selection, any duplicate, or any mismatch stops before posting; do not rely on a successful API response to detect a dropped item.
6. `head_ref_oid` in merged.json is the review-time head commit for the re-anchoring check in the posting mechanics below. Items whose `line_spec` starts with `~` are pre-existing-code anchors and cannot be inline comments (see the fallback rule in the mechanics). That prefix is only one reason an item cannot be inline: a plain line number can also fall outside the diff hunks, so decide inline eligibility with the diff-hunk check in the mechanics rather than the prefix alone.

## Consideration results

If `<RUN_DIR>/consider/consider_state.json` is absent, retain the existing behavior. Otherwise read it before acting. Require `schema_version: 1`, its resolved `run_dir` to equal the resolved <RUN_DIR>, and every key in `items` to match an id in merged.json. For each selected item with a result, require `status: approved`, nonempty string `rationale` and `policy`, a null or string `post_body`, and the file's `head_ref_oid` to equal merged.json's `head_ref_oid`. Obtain the current PR head via `gh pr view <PR_NUMBER> --json headRefOid --jq .headRefOid`; stop if it cannot be obtained. If it differs from `checked_head_oid` (use `head_ref_oid` when absent), do not stop: apply review-consider's **Head drift** procedure to the selected items first, then continue. Stop and ask for renewed consideration if any other check fails. A selected item without a result retains existing behavior. Never change state.json or merged.json.

When an approved item has a nonempty `post_body`, use it as the finding body in place of the merged summary and normalized detail. Preserve the exact `expected_carryover` and `expected_attribution` suffixes, existing validation, preview, confirmation rules, re-anchoring, and post verification. Check any current note against the approved body before posting. If the note calls for a change, return the item to the consideration approval flow and obtain approval for the revised exact body. Show the resulting full body in the preview.

For a review-consider handoff, explicit item numbers override the HTML consider decisions. Require each selected consideration result to have approved `action: post` and a nonempty exact `post_body`; action-less legacy results require the user's action decision first. Approval of the exact body and post action authorizes posting that selection, subject to all existing exceptional confirmations and validation. Never treat a mere policy approval as posting authorization.

Before posting from that handoff, read any existing post_state and validate its run_dir, PR number, reviewed head and item ids. Exclude previously verified posted ids; do not silently repost them. Preserve previous records and union new selected ids/items when recording verified outcomes. If prior posting may have succeeded without a verified outcome record, investigate the existing GitHub comments using the posting mechanics before retrying; ambiguity stops the handoff. Keep existing review URLs in optional per-item `review_url` when a later posting pass would otherwise replace their provenance. Ordinary fresh-run posting retains the schema below.

## Final Posting Confirmation

The items were already selected in the HTML report, so the shared `pr_post_mechanics_core.md` Preview And Confirm section's ordinary confirmation is skipped for `review-post` by default. Always show the selected-item preview and validate its ids, locations, summaries, bodies (including any approved replacement), and payload before posting, then post exactly the displayed selection without waiting for confirmation.

Ask for the ordinary confirmation instead, stating the reason in the preview, when any of these signs shows the post may not go where the user expects:

- Any selected item has a nonblank note. Show the full public bodies after applying those notes and obtain approval for the displayed payload before any posting request.
- The target PR differs from the run: `gh pr view <PR_NUMBER> --json number,url,state` fails, or its `number` or `url` differs from `pr_number` or `pr_url` in merged.json (e.g. <RUN_DIR> was given explicitly while the current branch belongs to another PR).
- The target PR `state` is not `OPEN`.
- The PR head moved past `head_ref_oid` and the re-anchoring check changed any selected item's line (old→new).

Keep the user's decision on already-addressed candidates and the confirmation before submitting an existing PENDING review; skipping the ordinary confirmation never bypasses those decisions, any validation failure, or post-verification.

Then follow the posting mechanics below with this confirmation rule and these recovery steps.

## Recovering a failed inline review

- For a PENDING conflict, fetch the authenticated viewer's pending review, including its body and all comment pages. If its state is `PENDING`, its body is empty, and it has zero comments, also offer `削除して続行` alongside `submit して続行` and `中断`. Require explicit approval to delete that review ID. Immediately before `gh api --method DELETE repos/{owner}/{repo}/pulls/{pr_number}/reviews/{review_id}`, re-fetch and check the same ID, owner, state, empty body, and zero comments. Stop if a check fails. Independently verify the ID is absent from the PR's paginated review list before resuming the batch. If the delete response is unreadable and the review still exists, run the same ownership and emptiness checks again before retrying once via the authenticated REST endpoint. Pass any token through stdin and keep it out of logs and arguments. If deletion remains unverified, stop.
- If the REST review creation request returns an empty or unreadable response or a server error, check the PR's paginated reviews and inline comments against the submitted body, commit and anchors before any further write. Verify a unique matching review with the normal post-verification steps. If the lookup fails, or finds a partial or ambiguous match, stop and report it. If it confirms absence, recheck the PR head and payload, then try the same batch once with the GraphQL `addPullRequestReview` mutation. Map the PR node ID to `pullRequestId`, the validated commit to `commitOID`, and the inline comments to `threads` (`start_line` → `startLine`, `start_side` → `startSide`). Preserve the review body and `event: COMMENT`. Apply the same post-verification using the returned review `databaseId`. If the GraphQL result is inconclusive, look for the batch again and verify any unique match before considering individual fallback. Stop on uncertainty and reuse any previously verified fallback summary.

## post_state.json

After the posting mechanics' verification succeeds, `mkdir -p <RUN_DIR>/post` and write `<RUN_DIR>/post/post_state.json` exactly once. The next run's review-merge reads it for carryover, so keep the statuses and reasons accurate — a posted item recorded as missing shows up as ❓ 前回投稿済のはず. Never write `<RUN_DIR>/state.json`; the browser owns it.

```json
{
  "schema_version": 1,
  "run_dir": "/abs/path/to/run",
  "pr_number": 123,
  "head_ref_oid": "<head_ref_oid from merged.json>",
  "posted_at": "2026-07-26T10:12:00+09:00",
  "review_url": "https://github.com/owner/repository/pull/123#pullrequestreview-1",
  "selected_ids": [2, 6],
  "items": {
    "2": { "status": "posted", "inline": true },
    "6": { "status": "posted", "inline": false }
  }
}
```

`items` covers every selected id. `status` is `posted` or `skipped`; `inline` records whether the item became an inline comment. `reason` is required for `skipped` and `null` otherwise. If posting stops before verification, do not write the file.

## Temp worktree cleanup

As the last step, after `post_state.json` is written, run `python3 ~/.config/ai-pr/bin/ai_review_finish.py check <RUN_DIR>` and branch on its exit code:

- `3`: no review temp worktree is recorded; do nothing.
- `0`: every item is handled and the temp worktree is clean and pushed. Read the first line of `<RUN_DIR>/temp_worktree`; if unreadable or empty, retain it and report the issue. Otherwise show the worktree basename and absolute path, then ask once with exactly `一時worktreeとレポートサーバーを削除する` / `残す`, stating that the report server stops too and that the current directory disappears if it is that worktree. On approval run `python3 ~/.config/ai-pr/bin/ai_review_finish.py cleanup <RUN_DIR>` and report its output.
- `1`: print its pending-item lines, then `一時worktreeは残置。不要なら review-cleanup <RUN_DIR>`.
- `4`: report `全項目対応済みだが一時worktreeに未コミット変更か未pushコミットあり。解消後に review-cleanup <RUN_DIR>`.

Skip this step when review-consider drives this skill; it runs the check once at its own Finish.
