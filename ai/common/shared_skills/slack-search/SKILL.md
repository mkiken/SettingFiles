---
name: slack-search
description: Search Slack messages and investigate Slack threads, then report findings with each supporting message's permalink, posting time, and author. Use when asked to find or verify information in Slack.
---

# Slack Search

Use the configured Slack MCP message search (`search_messages`). Use the
requested keywords, channels, authors, and dates to narrow the query. Read the
thread (`get_thread_messages`) when a match needs context or a reply supplies
the evidence. Use Slack's read tools throughout the investigation.

Summarize the findings in the user's language. Under each finding, list the
messages that support it, one bullet per distinct message. Deduplicate by
channel and message timestamp within that finding. Use this format:

- YYYY-MM-DD HH:mm JST · Author · [Slack投稿](message-permalink)

Localize the link label for the user. Use the message's own posting timestamp
(Slack `ts` as Unix seconds), not its edit time or the thread parent's timestamp.
Use the requested timezone, or Asia/Tokyo (JST) by default, and show the timezone.
Use the author's verified display name. Resolve a user ID with `get_user_info`
when needed, and show the ID if the name is unavailable. Use the app or bot name
if Slack identifies it as the author.

Prefer Slack's returned permalink for the exact message, including for replies.
If a reply has no permalink, use the workspace origin confirmed by a Slack
permalink for that channel and the verified channel ID, reply `ts`, and parent
`thread_ts`. Use Slack's
[reply link format](https://docs.slack.dev/reference/methods/chat.getPermalink/#response):
`<origin>/archives/<channel-id>/p<reply-ts-without-the-dot>?thread_ts=<parent-ts>&cid=<channel-id>`.

Mark any field you cannot verify as unverified (`確認できず` in Japanese). Keep
that limitation visible when the result relies on the message. If the search
succeeds with no relevant hits, state the search scope and that no relevant
posts were found there. If MCP access or permissions prevent the search, report
the limitation and say what could not be checked.
