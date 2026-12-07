---
name: pr-reviewer-history
description: Reviews git history for regression risk in PR diffs.
kind: local
tools:
  - read_file
  - grep_search
  - glob
  - run_shell_command
model: gemini-4-neon
temperature: 0.2
max_turns: 15
---
