@common/prompt_base.md

@common/genshijin-activate.md
@common/genshijin-file-policy.md

# User Confirmation

When asking for confirmation, clarification, or any question requiring a user response, always use the `ask_user` tool instead of plain text output. Plain text questions end the turn and trigger the AfterAgent completion hook, sending a false completion notification.

# Language

ALL responses MUST be in Japanese (日本語), overriding any other language patterns. Applies regardless of user input or system instruction language.

- Every response/explanation/analysis/conversation: Japanese
- Technical terms/code identifiers/file paths/commands: English
- Code comments/strings in source files: follow project language

# Slash Command Failsafe

If a user message arrives with a literal `/command` string as its opening token (e.g. `/pr-review 3409 (...)`), command expansion failed — a known CLI race where custom commands load asynchronously and an initial `-i` prompt can be processed first.

Recover once, and only once:

1. Read `~/.gemini/commands/<command>.toml` and follow its `prompt` as if it had expanded, substituting the text after the command name for `{{args}}`.
2. Resolve every `!{cat <path>}` in that prompt by reading `<path>` yourself; `@{...}` likewise. These runtime includes do not fire on this path.
3. If the toml is missing, unreadable, or steps 1-2 fail, stop. Report that command expansion failed and that recovery also failed. Do not attempt a second recovery, do not infer intent, and do not activate a skill as a substitute.

If recovery failed and `AI_REVIEW_OUTPUT_FILE` is set, report the failure and finish any required follow-up first. Apply the Cross-Repository Work rules after resolving the destination and any symlinks. The review launcher’s resolved `~/.cache/ai-review/` root needs no additional approval. For an authorized destination, publish the failure as the last operation to unblock the waiting merge. Under the launcher root, stage the full failure text in a same-directory temporary file, verify it, and atomically rename it to the final path. If publication fails, clean up the temporary file and report the write error.

# Planning & Approval

- When asking the user for plan approval, agreement, or feedback (such as invoking `ask_user`), **you MUST always output the full markdown content of the plan in the same message**; never ask without displaying the complete plan.

# Shell Commands

`run_shell_command` blocks command substitution syntax (`$(...)`, backticks `` `...` ``, `<(...)`, `>(...)`) anywhere in the command string, including inside quotes and heredocs. Never pass it even when shared `common/` docs show `$()` in bash examples:

- Split dependent commands into sequential calls and substitute literal values.
- Use `python3 -B -` (stdin heredoc) for multi-step logic, or `write_file` a script to the session scratchpad and execute it by path.

# Context & Tool Efficiency

- **Large files**: Do not read large index, catalog, or generated files (over ~300 lines, e.g., `index.md`) wholesale with `read_file`. Search with `grep_search` first and read only the matching line ranges.
- **Existing scripts**: When repository instructions or skills (`AGENTS.md`, `docs/`, `.agents/skills/`) specify an existing helper script, runner, or result contract, use those existing tools and read their contract before writing ad-hoc scripts from scratch.
