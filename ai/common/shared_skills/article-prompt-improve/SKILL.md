---
name: article-prompt-improve
description: Improve AI prompts from a web article.
---

# Article Prompt Improve

Judge whether a web article's prompt-engineering advice should be adopted into the SettingFiles AI prompts, weighing its evidence and reception, then apply approved items. Respond in Japanese.

## Fetch the article

- Take the article URL(s) from the invocation; if none, ask for them.
- For an X post (`x.com` / `twitter.com`), fetch `https://api.fxtwitter.com/status/<id>`; x.com itself needs JavaScript. Follow linked articles or threads the post relies on.
- Extract each distinct claim with the evidence the article offers for it.

## Collect reactions

Check every reachable reaction to the article:

- X replies and quote posts: read them with a browser tool (Claude in Chrome). In Claude Code, if no `mcp__claude-in-chrome__*` tools are loaded, search for `claude-in-chrome` with ToolSearch; if none exist, ask the user to run `/chrome`, then retry. On x.com `get_page_text` returns nothing: use `read_page` and scroll down first so replies load. Close tabs you opened.
- Hatena Bookmark comments: `https://b.hatena.ne.jp/entry/json/<URL>`.
- Hacker News: `https://hn.algolia.com/api/v1/search?query=<URL>&restrictSearchableAttributes=url`, then the matching item's comments.
- The article's own comment section, and posts found by web search that respond to it.

When reactions are numerous, summarize them in subagents and keep only supporting and critical points with their sources. For each source you cannot reach (login wall, JavaScript-only, 403), ask the user to paste or confirm its content before judging, and if it stays unavailable, mark it unverified in the report.

## Judge each claim

For each claim, assess:

- Evidence strength: experiment or measurement, official documentation, concrete example, or opinion only.
- Reception: what supporters and critics say, and whether criticism undermines the claim.
- Current state: locate the relevant prompt sources via the Source map in `prompt-self-improvement` and classify the claim as not yet covered, already covered, or conflicting with an existing rule.
- Rule admission check (c)–(e) from `prompt-self-improvement`.

Verdict per claim: adopt, adopt with conditions, or reject. Reject claims already covered. For adopt candidates, give merits and demerits, the target file, and the proposed change. Present the report: article summary, reaction summary (with unverified sources), then the per-claim verdicts.

## Approve and apply

If nothing is adoptable, stop at the report. Otherwise ask approval per candidate (AskUserQuestion in Claude Code, request_user_input in Codex): apply / do not apply.

Apply approved items through the implementation workflow of `prompt-self-improvement`, which takes the article's evidence and reception as satisfying its admission checks (a) and (b). In each resulting commit body, add one `参考: <URL>` line per article the committed changes draw on, at the end of the body.
