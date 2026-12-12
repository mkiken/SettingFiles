# Model and effort candidates

Pass an explicit model and effort, except for an explicitly selected Gemini custom model using CLI-default effort. These are proposals for the confirmation step; the user may change them. Model names go stale, so check the repository aliases (`shell/zsh/alias/ai/codex.zsh`, `gemini.zsh`) when they look out of date.

| target | model candidates | effort |
|---|---|---|
| codex | `gpt-6.2-sol`, `gpt-6.3-astra`, `gpt-6.1-terra`, `gpt-6-luna` | `none`, `minimal`, `low`, `medium`, `high`, `xhigh` |
| claude | `opus`, `sonnet`, `fable`, `haiku` | `low`, `medium`, `high`, `xhigh`, `max` |
| gemini | `gemini-4-hydrogen`, `gemini-4-neon`, `gemini-4-carbon` | `low`, `medium`, `high` (via `second-opinion-<model>-<effort>` aliases) |

Gemini aliases are configured in `ai/gemini/settings.json` and must also exist in the active Gemini settings. Actual account responses are unverified; report CLI errors as is.

The codex effort values come from a third-party README; only `low` has been run. If the CLI rejects a value, report the error and ask for another.

## Default proposals by difficulty

| difficulty | proposal |
|---|---|
| routine check, quick view | codex `gpt-6.2-sol` + `medium`; claude `sonnet` + `medium`; gemini `gemini-4-hydrogen` + `medium` |
| hard bug, design judgment, review before shipping | codex `gpt-6.2-sol` + `high`; claude `opus` + `high`; gemini `gemini-4-neon` + `high` |
| highest stakes only | add `xhigh` (codex/claude) or `gemini-4-carbon` + `high`; mention that cost and time rise sharply |

Say in the confirmation which difficulty you assumed and why.
