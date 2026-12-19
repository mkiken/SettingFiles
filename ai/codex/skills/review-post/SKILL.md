---
name: review-post
description: >
  Post adopted merged-review items to a GitHub PR as review comments. Accepts
  a run directory and item numbers; defaults to the current branch's latest PR run.
---

Parse the arguments after the skill name: a token containing `/` is <RUN_DIR>; numeric tokens (space/comma separated) are <ITEM_NUMBERS>. If <RUN_DIR> is absent, resolve the current branch's PR via `gh pr view --json number --jq .number` and run `bash ~/.config/ai-pr/bin/ai_review_run_dir.sh --latest <PR_NUMBER>`.

`{ai_header}` = `🤖 **AI コードレビュー**` — this run merges findings from several AIs, so the header never names the posting AI.

When the core's Final Posting Confirmation rule requires final posting confirmation, ask the user directly and wait for the reply.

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

## PR Metadata And Re-Anchoring

1. Get PR metadata:

```bash
gh pr view --json number,headRefOid
gh repo view --json owner,name
```

If `gh pr view` fails, ask the user for the PR number. Inline comments require a valid `commit_id`; if it cannot be retrieved, fall back to `gh pr comment`.

2. If the review result this index was built from was produced against a different head commit (its headRefOid, when known, differs from the current one), do not post with stale anchors: diff the two revisions for the affected files, re-anchor each selected item's line to the current head, and check whether the newer commits already addressed an item. Surface every adjustment (old→new line) and each already-addressed candidate in the preview so the user decides whether to post or skip it.

3. Before building the preview, verify every selected item can actually be an inline comment. GitHub anchors inline comments only to lines the diff shows, so fetch `gh pr diff {pr_number}` and build, per file, the set of head-side line numbers the hunks cover: walk each `@@ -old +start,count @@` header, then count added (`+`) and context (` `) lines forward from `start`, skipping removed (`-`) lines. An item qualifies only when its `line` — and, for a range, both `start_line` and `line` — is in that set. Hunks are non-contiguous, so a line can fall in a gap between them even when the head commit matches and no `~` prefix is present; matching commits do not imply a valid anchor.

   For each item outside the set, look for a diff-covered line inside the same declaration or function body and re-anchor to it, surfacing `old→new` in the preview. Accept a candidate only when it still carries the finding's subject — the statement, field, or signature the item is about; a line that merely sits in the same block (a closing brace, a blank line, an unrelated statement) moves the comment away from what it describes, so treat it as no candidate at all. When no such line exists, mark the item `※diff範囲外（個別コメントで投稿）` in the preview — post it as an individual general comment without asking the user how to handle it; folding into the review body or dropping it are not options. Never send an unverified out-of-range item to the Review API.

   Post exactly one `gh pr comment` for each out-of-range finding after the inline review succeeds. Its body must contain the quoted `{ai_header}`, `対象: {file}:{line_spec}`, and the normal finding body. Build it with `printf`, preflight real newlines (no literal `\\n`), record its returned URL/comment ID, then re-fetch `repos/{owner}/{repo}/issues/comments/{comment_id}` and require the body to match exactly. Do not collapse multiple findings into one general comment or post them before the selected inline review is verified.

## Preview And Confirm

Show only the selected items, keeping their original serial numbers:

```text
投稿予定のレビューコメント一覧:

4. [src/auth.ts:42] 🔴 High | Security: トークンがログに露出する可能性
7. [src/db.ts:120] 🟡 Medium | Performance: N+1クエリ ※diff範囲外（個別コメントで投稿）
```

Before asking for confirmation, verify each listed item's serial number, `file:line`, and 概要 match the same-numbered entry in the source list this skill built its index from; on any mismatch, stop and report the discrepancy instead of proceeding.

Ask the user:

```text
上記 N 件をまとめて Pull Request Review として投稿しますか？
```

If confirmed, post exactly the displayed list. Otherwise abort without posting and ask the user to rerun with the desired item numbers.

Generate a 1-3 sentence Japanese review summary for the top-level review body, mentioning general concern areas, not file names or line numbers.

## Posting

Inline comment body format, with no AI header and no item number:

```markdown
{priority_emoji} **{Priority}** / **{Category}**: {Description}
```

`{Description}` is a placeholder for whatever body content the calling skill defines — this file does not decide its content or length. A calling skill whose own instructions define a longer or multi-line body (detail text, evidence, attribution lines, etc.) must use that full definition here, never collapse it down to fit this one-line shape.

### Newline Safety

Never write `\n` inside a normal quoted string in shell and expect it to become a newline. Build multiline bodies with `printf`, pass the resulting variable to `jq`/`gh`, and preflight that the body contains real blank lines and no literal `\n` sequences (the `jq -n ... -e` lines below). If a preflight fails, rebuild the body with `printf` and re-run it; never post a body that failed preflight.

When persisting a JSON payload for verification, generate the file directly with `jq -n --rawfile body "$file" ...` (or `--arg` from a variable) and redirect jq output. Never write shell-variable-assembled JSON: multiline bodies become raw control characters and invalidate it.

Never chain a verification `jq -e` with `&& echo OK`: the short-circuit swallows the failure and prints success even under `set -e`. Run the verification as its own command and branch on its exit status.

### No `@file` With `gh api -f`

`gh api -f key="@path/to/file"` does not read the file — `@` is a curl convention `gh api` does not implement, so the literal string `@path/to/file` is sent as the body. Always pass body content as an already-expanded shell variable (`-f body="$comment_body_with_header"`) or via `--input` with a `jq -n --rawfile body "$file" ...`-built JSON payload. After any post built from file content, re-fetch the created comment and confirm its body is the actual text, not a path string, before reporting success.

Prefer the Review API:

```bash
summary="{summary}"
review_body=$(printf '{ai_header}\n\n%s' "$summary")
jq -n --arg body "$review_body" -e '$body | (contains("\\n") | not) and contains("\n\n")' >/dev/null

comments='[
  {"path":"path/to/file.ext","line":42,"side":"RIGHT","body":"🔴 **High** / **Security**: Description"},
  {"path":"path/to/file2.ext","start_line":15,"start_side":"RIGHT","line":20,"side":"RIGHT","body":"🟡 **Medium** / **Architecture**: Description"}
]'

# A failed `jq` transformation can still leave a partial JSON file. Generate and
# validate the complete payload before the API request; do not post when either
# command fails.
payload_tmp=$(mktemp)
jq -n \
  --arg body "$review_body" \
  --arg event "COMMENT" \
  --arg commit_id "{head_sha}" \
  --argjson comments "$comments" \
  '{body:$body,event:$event,commit_id:$commit_id,comments:$comments}' \
> "$payload_tmp" || exit 1
jq -e '
  (.body | type == "string") and
  (.event == "COMMENT") and
  (.commit_id | type == "string") and
  (.comments | type == "array" and length > 0) and
  all(.comments[]; (.path | type == "string") and (.line | type == "number") and .side == "RIGHT" and (.body | type == "string"))
' "$payload_tmp" >/dev/null || exit 1
mv "$payload_tmp" review_payload.json

gh api repos/{owner}/{repo}/pulls/{pr_number}/reviews --input review_payload.json \
  > api_response.json 2> api_response.err
api_exit_code=$?
review_id=$(jq -r '.id' api_response.json)
```

Never capture the API call's stdout in a shell variable via command substitution — a multiline JSON body inside the response can break the variable and any `jq` parse that follows. Redirect to files as above and read them with `jq`/`cat` instead.

Every Review API comment must pair `line` with `side`. For a range, also pair `start_line` with `start_side`. Use `RIGHT` for lines in the PR head. Never send line-only objects: GitHub can interpret an unqualified location as a legacy diff position instead of a file line.

If `api_exit_code == 0`, continue to post-verification before reporting success. If it fails and `api_response.err`/`api_response.json` contains `one pending review` or `pending review per pull request`, handle PENDING. Otherwise use individual-comment fallback.

After a successful Review API call, re-fetch the created review and verify the top-level body contains real newlines, not escaped text:

```bash
gh api repos/{owner}/{repo}/pulls/{pr_number}/reviews/$review_id \
  --jq '.body | (contains("\\n") | not) and contains("\n\n")' \
| grep -qx true
```

If this verification fails, fix the body in place and re-verify — never post the review again:

```bash
gh api --method PUT repos/{owner}/{repo}/pulls/{pr_number}/reviews/$review_id \
  -f body="$review_body"
```

Then re-fetch the created review comments and verify every requested inline comment. Match by path and body, and require the expected commit, file line, side, and range start fields. Fetch via `pulls/{pr_number}/comments` filtered by `pull_request_review_id` — the `reviews/{review_id}/comments` endpoint returns legacy-schema objects without `line`/`side` and always fails this verification:

```bash
posted_comments=$(gh api "repos/{owner}/{repo}/pulls/{pr_number}/comments?per_page=100" --paginate --slurp \
  | jq --argjson rid "$review_id" '[.[] | .[] | select(.pull_request_review_id == $rid)]')
jq -n \
  --argjson expected "$comments" \
  --argjson actual "$posted_comments" \
  --arg commit_id "{head_sha}" \
  -e '
    ($actual | length) == ($expected | length) and
    all($expected[]; . as $want |
      any($actual[];
        .path == $want.path and
        .body == $want.body and
        .commit_id == $commit_id and
        .line == $want.line and
        .side == $want.side and
        (.start_line // null) == ($want.start_line // null) and
        (.start_side // null) == ($want.start_side // null)
      )
    )
  ' >/dev/null
```

A failure to `jq`-parse `api_response.json` is not itself proof that posting failed — the API call can still have exit-code 0 and have created the review. Before repeating the call, check whether the review already exists (e.g. `gh api repos/{owner}/{repo}/pulls/{pr_number}/reviews --paginate` filtered by body/commit) rather than reposting the same payload.

Treat a null `line`, a legacy-only `position`, a count mismatch, or any anchor/body/commit mismatch as verification failure. Do not retry or repost, because that can create duplicate review comments. Report the review URL or ID and the exact mismatch for manual correction. Report success only after both the review-body and inline-comment verifications pass.

If the `pulls/{pr_number}/comments` fetch itself keeps failing with transient server errors (e.g. HTTP 503) while other endpoints respond, do not abandon verification: run the equivalent check via the GraphQL API, which is served separately and can survive REST partial outages. Field mapping: `side`/`start_side` live on `PullRequestReviewThread` as `diffSide`/`startDiffSide` (not on `PullRequestReviewComment`), `start_line` is `startLine`, the commit is `commit.oid`; match `path`, `line`, `startLine`, and the full `body` verbatim against the payload:

```bash
gh api graphql -f query='
query {
  repository(owner: "{owner}", name: "{repo}") {
    pullRequest(number: {pr_number}) {
      reviews(last: 5) {
        nodes {
          databaseId
          comments(first: 50) { totalCount nodes { path line startLine commit { oid } body } }
        }
      }
      reviewThreads(first: 50) {
        nodes {
          path line startLine diffSide startDiffSide
          comments(first: 1) { nodes { pullRequestReview { databaseId } } }
        }
      }
    }
  }
}'
```

Select the review by `databaseId == $review_id`, verify its comments, and take the side fields from the matching threads (single-line threads report `startLine` equal to `line` and a null `startDiffSide`; treat that as matching a comment posted without a range). Declare verification failure only after both the REST and GraphQL paths are unavailable or mismatch.

## Fallbacks

For non-PENDING Review API failures, first post the review summary once with `gh pr comment {pr_number} --body "$review_body"`, then post comments individually:

```bash
comment_body="{comment_body}"
comment_body_with_header=$(printf '> {ai_header}\n\n%s' "$comment_body")
jq -n --arg body "$comment_body_with_header" -e '$body | (contains("\\n") | not) and contains("\n\n")' >/dev/null

gh api repos/{owner}/{repo}/pulls/{pr_number}/comments \
  -f body="$comment_body_with_header" \
  -f commit_id="{head_sha}" \
  -f path="{file_path}" \
  -F line={end_line} \
  -f side="RIGHT"
```

For ranges, add `-F start_line={start_line} -f start_side="RIGHT"`. In individual fallback only, prefix each body with:

```markdown
> {ai_header}

{priority_emoji} **{Priority}** / **{Category}**: {Description}
```

If no file/line is available, use:

```bash
comment_body="{comment_body}"
gh pr comment {pr_number} --body "$comment_body"
```

For PENDING conflicts, retrieve the existing pending review:

```bash
viewer=$(gh api user --jq .login)
pending_id=$(gh api repos/{owner}/{repo}/pulls/{pr_number}/reviews \
  --jq ".[] | select(.state==\"PENDING\" and .user.login==\"$viewer\") | .id" | head -1)
```

Ask the user to choose `submit して続行` or `中断`. If continuing, submit the pending review as `COMMENT`, then independently re-fetch its state. Continue only when the state is `COMMENTED`; a submit HTTP error alone is not proof that the state change failed. If re-fetching fails or the state remains `PENDING`, abort without retrying. When `COMMENTED`, retry the Review API exactly once, and abort if that retry fails:

```bash
gh api --method POST repos/{owner}/{repo}/pulls/{pr_number}/reviews/$pending_id/events \
  -f event=COMMENT

gh api repos/{owner}/{repo}/pulls/{pr_number}/reviews/$pending_id --jq .state \
| grep -qx COMMENTED
```

## Final Report

Report the number of posted comments and the path taken: Review API success, PENDING submit then retry success, individual fallback, or PENDING abort. Report inline-review comment count and out-of-range individual-comment count separately. Do not report counts or lists for items that were not posted.
