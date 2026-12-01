---
name: audit-fix
description: >
  Apply the config-audit items decided 適用する. Apply all-diff groups mechanically
  and route groups containing a null diff to design and implementation subagents.
  Accepts a platform key and optional run directory; defaults to the newest Codex audit run.
---

Parse the arguments after the skill name: a token containing `/` is <RUN_DIR>; `claude`, `codex`, or `gemini` is <PLATFORM> (default `codex`). If <RUN_DIR> is absent, run `bash ~/.config/ai-pr/bin/ai_audit_run_dir.sh --latest <PLATFORM>` — it prints the newest run directory and never creates one.

For every user confirmation, follow the always-on `# User Confirmation` rules and wait for the reply: resume-or-discard, the single selection confirmation, and each rolling design confirmation (承認 / 修正依頼 / スキップ).

Subagent launch: use the registered subagents `audit_fix_considerer`, `audit_fix_designer`, and `audit_fix_implementer` — their role instructions and their reasoning effort are baked into their definitions, so pass only the payload each role defines. Considerers, designers, and implementers alike parallelize up to the child-agent slots available at runtime; if they exceed the slots, use waves. Process each completed design as it returns; if the runtime surfaces results only per wave, degrade to wave-batch order. The session running this skill owns orchestration, overlap checks, workflow state, and user confirmations. It may be the depth-1 lifecycle worker under `agents.max_depth = 2`; its considerers, designers, and implementers must not spawn further agents. If that worker cannot surface a confirmation, relay the exact question and authored choices through the parent, wait for the user's answer, and resume only with that answer.
