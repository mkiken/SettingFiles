---
name: config-audit
description: >
  Audit all Codex configuration files (AGENTS.md, config.toml, skills, agents,
  hooks, rules) for redundancy, conflicts, ambiguity, and unnecessary rules.
---

## Instructions

- `PLATFORM_NAME` = `Codex`.
- `SCOPE` = the scope keyword in the user's message (empty → `all`).
- `ENTRY_SCOPE` = `agents-md`.
- `GENERATED_ENTRY_FILE` = `~/.codex/AGENTS.md`.
- `RUN_DIR` = output of `bash ~/.config/ai-pr/bin/ai_audit_run_dir.sh codex` (resolve once in Phase 3.5; `--latest codex` reuses the newest).
- `platform_key` = `codex`.
- `CONFIG_PATHS`:
  - Global: `~/.codex/AGENTS.md`, `~/.codex/config.toml`, `~/.codex/skills/*/SKILL.md`, `~/.codex/agents/*.toml`, `~/.codex/hooks.json`, `~/.codex/hooks/*`, `~/.codex/rules/*`
  - Project: `./AGENTS.md`, `./ai/codex/config.toml`, `./ai/codex/codex_base.md`, `./ai/codex/skills/*/skill_head.md`, `./ai/codex/agents/*.toml`, `./ai/codex/hooks.json`, `./ai/codex/rules/*`
  - Never audit runtime/state files under `~/.codex` (auth.json, history.jsonl, sessions/, cache, sqlite, logs).
- `SOURCE_FILES`: `ai/common/prompt_base.md`, `ai/codex/codex_base.md` (concatenated into the generated `_AGENTS.md` by `generate_codex_agents`; audit the sources, not the generated file)
- For every user confirmation, follow the always-on `# User Confirmation` rules.

### Spawn

In Phase 2, dispatch the six auditors in waves sized to the child-agent slots available at runtime.
Do not hard-code a slot count. Wait for each wave before starting the next and retain every valid result.

Treat a capacity error as temporary: wait for an active auditor to finish, then retry the same specialist.
Treat an unavailable registered role as distinct: finish every available specialist, collect the missing
dimensions, and ask once whether to stop safely (recommended) or continue only those dimensions with a
default agent. On approved fallback, read the matching
`~/.codex/agents/config_auditor_<dimension>.toml`, then spawn `agent_type=default` with
`fork_turns=none`. Its self-contained payload must name the dimension, target files, and output format,
and prohibit writes and subagents. If the TOML is missing, the fallback fails, or any result is invalid,
stop without generating a partial audit or report.

The six specialist roles are:

1. **config_auditor_default** — デフォルト動作との重複
2. **config_auditor_conflict** — コンフリクト
3. **config_auditor_overlap** — ルール間の重複
4. **config_auditor_patch** — 一時的な修正
5. **config_auditor_ambiguity** — 曖昧なルール
6. **config_auditor_concise** — 意味を変えないトークン削減

In Phase 3.5, spawn the registered `audit_fix_implementer` role with `fork_turns=none` as the implementer.

## Core Workflow

## Goal

Audit every `PLATFORM_NAME` configuration file with six specialist agents, then report deletion candidates, conflicts, ambiguities, meaning-preserving shortenings, and an optimized configuration proposal. Obvious items are applied
before the report once the user approves them; only the rest go to the report.

## Scope

`SCOPE` narrows the audit target. Empty → `all`. Skip values with no corresponding files on this platform.

- `all` (default): every configuration file
- `ENTRY_SCOPE`: entry prompt files only
- `skills` / `commands` / `agents` / `hooks` / `settings`: that file type only
- `global`: global config only (project-level excluded)
- `project`: project-level only (global excluded)

## Phase 1: Discovery

Explore `CONFIG_PATHS` (in parallel where possible) and build a file manifest narrowed by `SCOPE`.

**Source-file mode:** if `GENERATED_ENTRY_FILE` is a symlink, resolve it with `readlink`; when the resolved file's ancestor repository contains `ai/common/prompt_base.md` and an `ai/common/characters/` directory, audit `SOURCE_FILES` individually instead of the generated entry file.

Files installed by third-party plugins or tools (e.g. Tsumiki) stay in the manifest marked 対象外 and are excluded from analysis. Identify them by directory or filename prefix, or by symlinks resolving outside the dotfiles repository.

Write every non-対象外 manifest entry as a resolved absolute path and confirm it exists (`test -f`) before Phase 2; fix any unresolved entry first.

Record the manifest for `audit.json`'s `manifest[]` (fields `file` / `type` / `note`; 対象外 goes in `note`). Do not print it — the report shows it.

## Phase 2: Dispatch

Follow the platform adapter's dispatch schedule for all six auditor agents named there, passing each the same payload:

1. `PLATFORM_NAME` and the resolved `SCOPE`
2. The manifest including 対象外 marks; in source-file mode, the `SOURCE_FILES` list to audit
3. The instruction: read the listed files yourself, evaluate only your own dimension, respond in Japanese in your configured format

Each agent's criterion and output format live in its definition — do not restate them. Do not pass `CONFIG_PATHS`.
Do not enter Phase 3 until every dimension has one valid result. If any dimension cannot complete, stop
without producing an audit or report.

## Phase 3: Aggregate

1. Drop 該当なし responses; count that dimension as zero findings.
2. Spot-check that each finding's quoted rule text exists in the cited file; drop mismatches.
3. Deduplicate findings on the same rule across dimensions, keeping the highest-precedence one: `conflict > patch > default > overlap > ambiguity > concise`. A surviving deletion proposal (patch/default/overlap) absorbs concise and ambiguity findings on the same rule — fold them into its detail.
4. Number items continuously across all report sections; never reset per section.
5. Detect same-location collisions: when two items target the same file and section and one item's edit would remove text the other depends on (e.g. a deletion candidate that also serves as a conflict's resolution, or two conflicting edits to the same rule), record each item's id in the other's `depends_on`. The report blocks applying one without the other, so an unrecorded dependency lets a single-item apply silently reintroduce or worsen the other item's problem.
6. Build each item's own `diff` from the surviving deletions, ambiguity rewrites, and shortenings — targeting `SOURCE_FILES` when source-file mode is on, the audited files otherwise. Per item, not per file: the user applies items selectively, and a per-file diff cannot be split.
   When the diff changes English prose, also set `diff_ja`: the same unified diff with each changed line's prose translated into Japanese (identifiers, paths, and code kept verbatim), for reading only.
7. Evaluate every retained item for risk after deduplication, numbering, dependencies, and diffs. Never
   suppress a candidate because it is risky. Set `risk` to `null` when no risk is found, otherwise to an
   object with a one-line Japanese `reason` and one or more `evidence` entries naming the relevant
   target location and concept. Flag weakening or removal of hooks, registration, fallbacks,
   confirmations, side-effect verification, safety invariants, active contract tests, scope or permission
   boundaries, fail-safe defaults, generated-source rules, or an unmeasured threshold, allowlist, or
   heuristic. Do not add severity or change category, `diff`, `depends_on`, or selection behavior.

## Phase 3.5: Auto-Apply

Resolve `RUN_DIR` (see adapter) here; Phase 4 reuses it.

1. Auto-apply candidates are items, of any category, whose `diff` is non-null, `risk` is `null`, and
   `depends_on` is empty, and whose diff changes no line of another item's `quote` in the same file.
   Zero candidates → go to Phase 4.
2. Write `<RUN_DIR>/fix/auto-apply.md` (create `fix/` if missing) in the audit-fix design-file format:
   `# Design auto: <files>`; per candidate a `## Item <id>` with `- 対象` (`<file> > <section>`),
   `- quote` (the byte-for-byte anchor from the diff), `- 方針` (one line), `- 編集` (the finished
   replacement text after applying the diff, fenced, or `削除`), `- リスク` (`なし`); then a final
   `## Files to edit` listing every candidate's target file.
3. Print each candidate as `#id [file > section] category | summary` (more than 100 → paginate) and
   name the auto-apply.md path for the before/after detail. Ask once: apply all candidates
   (recommended) / apply none (all go to the report); ids to exclude come through the free-form answer.
   Remove excluded or declined items from auto-apply.md. Never apply anything before this approval.
4. If any item remains, launch one `audit-fix-implementer` (launch primitive in the adapter) with the
   payload `<RUN_DIR>`, group id `auto`, and the auto-apply.md path. You never edit a configuration file
   yourself.
5. Confirm each item the implementer reports as applied by reading its target file. An item it
   skipped or could not apply, and any unconfirmed item, stays in the report as a normal item.
6. Remove the applied items from `items`, renumber the rest from 1 in order, remap `depends_on`, and
   recompute `summary` from the remaining items.
7. For each remaining item whose target file was edited, re-verify its `quote` against the current
   file (re-quote from the current text if it no longer matches) and rebuild its `diff` and `diff_ja`.

## Phase 4: Report

Write `<RUN_DIR>/audit.json`. Then render and serve the report.
Start the server **without** `--open` through a mechanism that survives the current command environment.
Obtain its URL (`url` in `<RUN_DIR>/.server.json`, which already ends in `/report.html`; do not append
it again) and independently confirm that it responds successfully before opening
that URL in a browser exactly once. If the server start fails, retry only the server start and
verification; never open a browser before verification or repeat the browser-open step. A supported
fallback is:

```bash
python3 ~/.config/ai-pr/bin/generate_audit_report.py <RUN_DIR>/audit.json <RUN_DIR>/report.html
nohup python3 ~/.config/ai-pr/bin/serve_review_report.py <RUN_DIR> >/dev/null 2>&1 &
```

Do not print the report body, the manifest table, the complete item list, or the diffs — they are all in
the report. Print a Japanese summary: per-category counts, total items, dependency pair count, and the
follow-up usage. When Phase 3.5 ran, also print the auto-applied count with each applied item as
`#<pre-renumber id> [file > section] summary`, the candidates left for the report with the reason, and
that the auto-applied edits are uncommitted. Also print the risk count and only the risky items as `#id summary — reason`; print an
explicit zero-risk result when none exist. At more than 100 risky items, print the count and a focused
summary first, then paginate at most 100 rows at a time. Each item is decided as ✅ 適用する / 🤖 AIに検討させる (optional note) / 🚫 対応しない, and the decisions save
directly to `state.json` in <RUN_DIR>; use the save button or accept the confirmation after all items
are decided, then run the `audit-fix` skill to apply them. To reopen the report later (the report
server stops after being idle), the user runs the
**zsh shell function** `audit-report` (or `audit-report <platform>`) instead of opening `report.html`
directly — not a skill, so it is absent from the skill list; verify with `type audit-report`. It
reuses a live server for this run or starts a new one, so state saves stay server-backed instead of
falling back to a file-save dialog. Present it as a shell command, never as a skill.

### audit.json schema

```json
{
  "schema_version": 1,
  "platform": "{PLATFORM_NAME}",
  "platform_key": "claude",
  "scope": "all",
  "source_file_mode": true,
  "run_dir": "/abs/path/to/run",
  "generated_at": "2026-09-01T11:30:00+09:00",
  "manifest": [
    {"file": "~/.claude/CLAUDE.md", "type": "entry", "note": ""},
    {"file": "~/.claude/skills/foo/SKILL.md", "type": "skill", "note": "対象外（Tsumikiプラグイン）"}
  ],
  "summary": {"default": 3, "overlap": 2, "patch": 1, "ambiguity": 4, "concise": 6, "conflict": 2},
  "items": [
    {
      "id": 1,
      "category": "default",
      "file": "ai/common/prompt_base.md",
      "section": "## Output Rules",
      "targets": [{"file": "ai/common/prompt_base.md", "section": "## Output Rules"}],
      "summary": "one-line Japanese summary",
      "quote": "the rule text verbatim as it appears in the file",
      "details": [{"label": "理由", "text": "..."}],
      "depends_on": [4],
      "diff": "--- a/ai/common/prompt_base.md\n+++ b/ai/common/prompt_base.md\n-removed line\n",
      "diff_ja": "--- a/ai/common/prompt_base.md\n+++ b/ai/common/prompt_base.md\n-削除される行の和訳\n",
      "risk": {"reason": "既存の確認手順を弱める", "evidence": ["ai/common/prompt_base.md > confirmation rule"]},
      "estimated_reduction": null
    }
  ]
}
```

`category` is one of `default` / `overlap` / `patch` / `ambiguity` / `concise` / `conflict` — the five
deletion/fix groups plus conflicts, flattened into one key. `targets` holds every cited location: 2
entries for `overlap` (残す ← 重複) and `conflict` (A ↔ B), 1 otherwise; `file` and `section` mirror
`targets[0]`. `quote` is load-bearing twice — the report locates the surrounding context by searching
for it, and audit-fix re-checks it before editing — so it must match the file byte for byte. `details`
carries these labelled bullets, in order (理由 / 重複内容 / 推奨 / 問題点 / 改善案 /
現状 / 短縮案 / 内容A / 内容B). `depends_on` lists item ids that must be applied together and must be
symmetric. `diff` is that item's own unified diff, or `null` when it has no mechanical edit.
`diff_ja` is display-only — `null` when `diff` is not English prose or is `null`; audit-fix applies `diff` only.
`estimated_reduction` is the word count saved, `concise` only, `null` otherwise. `platform_key` is the
`audit-report` argument (`claude` / `codex` / `gemini`).
`risk` is `null` or an object with `reason` and `evidence`; new runs set it explicitly on every item.
Older runs may omit it and are risk未評価, not risk-free.

## Next: 適用

This skill ends at the report — it never edits a configuration file itself; only the Phase 3.5 items
the user approved are applied, by `audit-fix-implementer`. Once every item is decided in the
browser and `state.json` is saved, the user runs the **`audit-fix`** skill (optionally with the run
directory) to apply the decisions. `audit-fix` selects ids whose `decision` is `"apply"` (✅ 適用する),
has subagents judge `"consider"` (🤖 AIに検討させる) items and applies only those the user then
approves, and leaves `"dismiss"` (🚫 対応しない) and `null` (未判断) alone.
Never fall back to asking for item numbers in the conversation, never read or write
`<RUN_DIR>/state.json` here — the browser owns it — and never apply a report decision from this skill.

Name this follow-up in the Phase 4 summary.

## Notes

- Exclude the currently running skill's own instructions — audit persistent configuration files only.
