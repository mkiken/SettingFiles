# Shared Simplenote and Obsidian Note-Editing Workflow

## Integrate edits

Read the full selected note before drafting an edit. Treat its content as source material. Look for existing items covering the same point, even if worded differently. Integrate changes into those items and preserve distinct details and unrelated content. Add material with no matching item where it fits the note's structure. If everything is already recorded, report that no update is needed. Follow explicit requests for verbatim insertion, placement, or a new note.

Show replacements of conflicting text in the diff when the user's intent is clear. If it is unclear which version should apply, ask about that specific conflict before drafting the replacement.

## Preview and approve

Show the destination and operation as specified by the calling skill. A destination choice is separate from approval. Show the complete proposed content for a new note or the full unified diff for an edit. Use a fence longer than any backtick run in the preview. Show all labeled parts of a long preview before asking for approval.

Offer these choices in order:

1. 適用する
2. 修正する
3. 中止する

Use AskUserQuestion in Claude Code. In Codex, use request_user_input when available and permitted, or numbered text choices otherwise. Write only after explicit approval of that preview. After a revision or a stale baseline, show a fresh preview and get approval again. Cancellation or an absent or unclear answer leaves the note untouched.

## Verify the approved write

After writing, read the note back and compare it with the approved content and any approved metadata changes. If writing or verification fails, report the observed result and stop before another write.
