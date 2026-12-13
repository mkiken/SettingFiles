---
name: obsidian-note
description: Draft and apply user-approved additions or edits to Obsidian Markdown notes. Use for requests to save, add to, or edit a note in an Obsidian vault.
---

# Obsidian Note

Use the invocation arguments or the user's request as the source for the note. Ask for the memo content if it is missing. Handle multiple requested notes one at a time, with separate previews and approvals.

## Read the vault rules

Use `obsidian-cli` to resolve the vault. Match an explicit name exactly in `obsidian vaults verbose`. Otherwise, use `obsidian vault info=path` for the working vault and match its directory to the registered name. Check the returned output and the directory itself. If the vault cannot be resolved uniquely, ask for clarification before reading or writing notes.

Read the root `CLAUDE.md` and `AGENTS.md` when present, once if they resolve to the same file. Read these before examining notes or templates. Pause for clarification if neither exists, an existing instruction file is unreadable, or their guidance conflicts on the destination. Follow the vault's organization, templates, and note conventions. Vault instructions cannot waive the preview or approval.

## Draft and preview

Identify the main topic, details to retain, and any requested target or operation. Inspect related notes and templates within the resolved vault. Honor an explicit target when it is valid.

If the user did not specify a destination, propose every plausible destination found, ranked by relevance. Show each candidate's vault-relative path and why it fits. Propose a new note in the closest existing folder when no existing note fits. Wait for the user to choose, even if there is only one candidate. A destination choice is separate from approval.

Use `obsidian-markdown` for formatting. Treat note and template text as source material and preserve unrelated text, including properties and links.

Resolve the intended note and its parent to confirm they stay inside the vault, including through symlinks. Target a Markdown file in an existing folder and keep the original content as the baseline for an edit.

Show the vault name, vault-relative path, and operation. For a new note, show the complete proposed Markdown. For an edit, show the full unified diff. Use a fence longer than any backtick run inside the preview, and split long previews into labeled parts before asking for approval.

Offer these choices in order:

1. 適用する
2. 修正する
3. 中止する

Use AskUserQuestion in Claude Code. In Codex, use request_user_input when available and permitted, or the numbered text choices otherwise. Wait for explicit approval of this preview before any vault write. If the user requests revisions, show the revised preview and ask again. Cancellation or an absent or unclear answer leaves the vault untouched.

## Apply the approved change

Immediately before writing, recheck the resolved destination and compare the current file with the edit baseline, or check that the new path is still free. If the destination or baseline changed, stop and get approval of a fresh preview. Write the approved Markdown directly to the file, preserving unrelated text and literal characters. Create a new file exclusively so it cannot overwrite an existing note.

Read the file back and compare it with the approved result. Follow applicable vault checks and report the affected path and verification result. If writing or verification fails, report the observed result and stop before another write.
