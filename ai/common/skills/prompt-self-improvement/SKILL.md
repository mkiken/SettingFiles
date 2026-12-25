---
name: prompt-self-improvement
description: Improve AI prompt configuration with evidence-based diagnosis; also loaded by the `task-completion` skill when surfacing Opportunistic Improvement Proposals.
---

# Prompt Self-Improvement

Improve this repository's AI assistant prompts without letting them drift.

## Core rule

Self-improvement is an engineering loop, not license to rewrite instructions freely. Change persistent prompt sources only with evidence, a clear target behavior, and a validation plan. If the user asks only for analysis, stop at a reviewable proposal.

## Source map

All paths below are relative to the SettingFiles repository root. When the current project is not that repository, resolve the root first by dereferencing the platform's global prompt symlink (`~/.claude/CLAUDE.md`, `~/.gemini/GEMINI.md`, or `~/.codex/AGENTS.md` points into `<repo>/ai/<platform>/`).

- Shared always-on behavior: `ai/common/prompt_base.md`
- Claude entrypoint: `ai/claude/_CLAUDE.md`
- Gemini entrypoint: `ai/gemini/_GEMINI.md`
- Codex source fragments: `ai/common/prompt_base.md`, `ai/codex/codex_base.md` (no genshijin sources — Codex has no genshijin layer)
- Codex generated file: `ai/codex/_AGENTS.md`; do not edit it directly
- Tool-specific workflows: `ai/*/skills/`, `ai/*/commands/`, `ai/*/agents/`
- All-platform shared workflow skills: `ai/common/skills/`
- Selectively shared workflow skills: canonical sources in `ai/common/shared_skills/`, exposed by relative directory symlinks under only the intended `ai/<platform>/skills/` directories
- Shared-core generation sources: `ai/common/*_core.md` plus platform adapters (`skill_head.md`/`skill_tail.md`) and `ai/*/agents_src/`; generated outputs (Codex/Gemini generated `SKILL.md`, pr-reviewer agents, `_AGENTS.md`) are never edited directly — regenerate per the table in `.claude/skills/ai-prompt-generation/references/regeneration.md`
- Sync scripts: `mac/initialization/ai/*.sh` and `mac/updates/*.sh`

## Improvement workflow

1. Identify the behavior to improve and the affected assistant(s). For tool or workflow changes, inspect any corresponding Claude, Gemini, and Codex adapters, verify each assistant's activation or installation settings, and record why each platform is included or excluded before naming the affected assistants. Before proposing identical adapter edits, prefer an existing shared core unless placement or tool semantics differ, and record why any adapter-specific copy is necessary.
2. Gather evidence: user corrections, failed outputs, duplicated instructions, conflicts, stale docs, repeated manual workflow. For a correction of the AI's approach, record the original approach, the user's correction, and why it applies to similar tasks.
3. Rule admission check — before writing any new prose rule, answer: (a) which observed failure it prevents, citing the evidence from step 2; (b) whether that failure still occurs on the current model, or was a guardrail for an older one; (c) whether a test, script, hook, or a clearer tool/skill interface (name, enumerated parameters, safe default, informative result) could enforce it mechanically — prefer that form; (d) whether it must be always-loaded or can live in a skill or reference file; (e) whether it takes away a judgment the model makes well in reversible territory (implementation structure, naming, approach). A rule failing (a) or (b) is not added; one caught by (c) or (d) goes into the mechanical form or the lower layer. For items approved through `article-prompt-improve`, the article's evidence and its reception satisfy (a) and (b); (c)–(e) still apply.
4. Classify the fix, narrowest scope first. Ask who needs the rule before asking what kind of file holds it: knowledge true only of one repository → that repository's own `CLAUDE.md`/`AGENTS.md`; true only when working on one tool or integration → the matching project skill; true for every project → the always-on shared sources. A rule loaded into every session of every project has to earn that reach; a concrete repository, path, or tool name in the rule's text is a strong sign it belongs with that repository instead. Only then pick the file kind: short universal rules → `prompt_base.md`; assistant-specific mechanics → that assistant's base file or entrypoint; multi-step task-specific procedures → a skill; reusable invocations → commands; deterministic lifecycle enforcement → hooks or settings; generated files stay generated.
5. Design skill discovery deliberately. A description should state the capability and when it applies, plus only exclusions needed to prevent likely misrouting. Move procedures, examples, and keyword catalogs into the body. Validate one intended request and one plausibly confusable request; a smaller description alone does not prove better routing.
6. Use progressive disclosure when a loaded entrypoint contains substantial detail irrelevant to the current mode or phase. Keep routing, completion criteria, authorization boundaries, failure behavior, and cross-phase state in the entrypoint; move conditional procedures into focused references and say exactly when to read each one. Do not split a short, cohesive skill merely to reduce its line count.
7. Prefer the smallest change that fixes the demonstrated failure.
8. When prompt size or conflicts are the real problem, remove or move noisy instructions instead of adding rules.
9. Validate with realistic prompts or scripts; for prompt behavior include at least one ordinary case and one failure case that motivated the change.
10. If triggered by the `task-completion` skill's Opportunistic Improvement Proposals rule rather than an explicit user request, stop at the analysis-only Response format and follow the "Opportunistic Improvement Proposals" section below.

## Guardrails

- No instructions letting an assistant silently rewrite its own persistent prompts.
- Do not treat a one-off preference as reusable unless the user explicitly wants it encoded.
- No merging Claude/Gemini/Codex rules when their tool behavior differs.
- No multi-step procedures in the always-on files listed in the Source map (shared base, per-platform entrypoints, Codex source fragments) — route them to a skill per step 4.
- No weakening confirmation, cleanup, commit, or safety workflows to reduce friction.
- No editing character files for workflow behavior unless the change is specifically about character voice.
- No volatile line numbers in prompt comments or documentation.
- No changes that broaden your own automatic activation surface (skill descriptions, trigger keywords, hook matchers) unless the user explicitly asks.
- No teaching a tool or skill by piling up usage examples; fix the interface instead (name, description, enumerated parameters, safe defaults, informative results). Keep a few examples only where words cannot convey the target — tone, style, output format.
- No preemptive prohibition or banned-pattern lists; add a prohibition only for a failure actually observed, and record what observed it.

## Evaluation loop

For measurable optimization: define success criteria before rewriting; build a small eval set from real tasks and known failures; score the current prompt as baseline; generate candidate edits; score candidates on the same evals, keeping a holdout case for regression detection; recommend a candidate only if it improves the target behavior without worsening core workflows; ask for review before applying persistent changes unless the user already requested implementation. When a removal or loosening causes a regression, do not restore the old text wholesale: identify the specific failure and add the minimal instruction, interface change, or check that prevents only it.

External prompt optimizers are optional for larger eval-backed efforts — not substitutes for repository-specific evidence and manual review.

## Response format

For analysis-only work, return:

- Background — plain-language narrative for a reader with no session context: for OIP-triggered proposals, which "When to propose" criterion matched and the concrete session events that triggered it (what happened, when); for explicit user requests, the request and what prompted it
- Target behavior
- Evidence
- Diagnosis
- Proposed source changes
- Validation plan
- Risks
- Affected assistants (Claude / Gemini / Codex); for changes to generated-output sources, name the required regeneration command (see the table in `.claude/skills/ai-prompt-generation/references/regeneration.md`)

For implementation work: make the edits, regenerate derived files if needed, run validation, and report the changed sources plus test results.

## Opportunistic Improvement Proposals

Loaded via the `task-completion` skill's `## Opportunistic Improvement Proposals` rule (and the always-on `# Task Completion` plan-handoff pointer) once at least one candidate qualifies. That rule owns the trigger criteria and timing; this section owns the mechanics.

### Presentation

- Surface every qualifying proposal (no per-session cap), ordered by relevance and importance.
- Use the analysis-only Response format above. Under Proposed source changes, include a `Planned files` list of every file that approval would edit or regenerate, plus affected assistants and regeneration notes. Group the repository-root-relative paths under each target repository name. Resolve each target before asking for approval, even when the proposal edits a different repository from the session project.
- Present each proposal per "Presenting proposals for approval" below, then ask approval per proposal via the platform-specific `# User Confirmation` mechanism — options per proposal: apply now / do not apply. Apply edits only to approved proposals.
- Outside the Completion-Time Check, say nothing when no proposal qualifies.

### Apply approved proposals in isolation

Before editing SettingFiles for an approved proposal, resolve its source
repository and require its source worktree to be clean with an attached
branch. Never edit that source worktree directly. When SettingFiles is the
session project, additions to its root `CLAUDE.md` follow that file's
"CLAUDE.md Maintenance" flow (in-place edit, same commit) instead of this
isolated application.

When `$worktree-task` is available, treat the approved proposal or compatible
approved set as a fresh task prompt and run the complete isolated workflow in
a newly created branch and worktree. Do not reuse a removed task worktree,
deleted branch, or an unrelated existing worktree. The proposal approval
authorizes only its described edits; retain the workflow's commit, merge,
cleanup, and push confirmations.

When `$worktree-task` is unavailable, use another already-validated isolated
worktree workflow. If none is available, preserve the approved proposal and
stop without editing SettingFiles. Never fall back to changing the source
worktree directly.

### Plan Handoff

- When writing an implementation plan for approval and at least one candidate exists, add a `### 自己改善引き継ぎ` section to the plan artifact (plan file, `<proposed_plan>` block, or the plan text shown for approval) listing each candidate condensed: Target behavior / Evidence / Diagnosis / Proposed source changes. It is a record surviving the post-approval context reset, not a proposal — do not ask for approval at plan time. Omit the section when no candidate exists.
- At the Completion-Time Check after executing a plan, include the plan's `### 自己改善引き継ぎ` candidates alongside any noticed during implementation.

## Presenting proposals for approval

The proposal block always follows the task's fully displayed deliverable output (e.g. review results), never precedes it.

When asking approval (mid-session or at the Completion-Time Check), print each proposal's full analysis — Background, Target behavior, Evidence, Diagnosis, Proposed source changes, Affected assistants — as plain response text immediately before the confirmation tool call, nothing in between. Re-print it there even if already shown earlier: text preceding a tool call may not be displayed, or may not appear adjacent to the dialog.

For the same reason each question must be self-contained: in the `question` field, name each target repository and state which files change and how. Include the matched trigger criterion and concrete session events in the same condensed Background (3-5 sentences) so the user can decide from the dialog alone. Use the same repository names in the plain-text confirmation question when no confirmation tool is available. A bare "add X?" is never sufficient; option labels and descriptions are supplements, not a substitute for the analysis.
