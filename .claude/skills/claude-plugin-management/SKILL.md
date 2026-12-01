---
name: claude-plugin-management
description: Use when adding, updating, or removing a Claude Code plugin in this repository — mac/scripts/ai/claude.sh setup functions, ai/claude/settings.json enabledPlugins/extraKnownMarketplaces, the mac/initialization/ai/claude.sh and mac/updates/claude.sh call sites and their tests, or a Claude Code mod under ai/claude/mods/.
---

# Claude Plugin Management

Adding a Claude Code plugin to this repository touches four files plus tests, in a fixed pattern. Skipping any one of them is exactly how `tsumiki` ended up half-wired: its `marketplace add`/`install` pair sits inline in `mac/initialization/ai/claude.sh` with no setup function at all, so `mac/update` never reconciles it.

## Marketplace name vs. repo slug

A marketplace's registered `name` (from its `.claude-plugin/marketplace.json`) is **not always** the same as its GitHub repo slug. `tsumiki` happens to coincide; `thedotmack` (repo `thedotmack/claude-mem`) and `kuu-marketplace` (repo `fumiya-kume/claude-code`) do not. Before wiring a new plugin, fetch the target repo's `.claude-plugin/marketplace.json` and read its `name` field — do not assume the repo basename. See "External Identifiers" in the root `CLAUDE.md` for the broader rule this instance follows.

Three different identifiers are used across one setup function, and mixing them up is the single most common mistake:

| Operation | Identifier to use | Why |
| --- | --- | --- |
| `claude plugin marketplace add` | repo slug (`owner/repo`) | Claude doesn't know the marketplace name until it fetches `marketplace.json` |
| `claude plugin marketplace update` / the `grep` guard before `add` | marketplace **name** | Registered marketplaces are looked up by name, not repo |
| `claude plugin {list,install,update,enable}` | `<plugin>@<marketplace-name>` | Plugin IDs are always `plugin@marketplace-name` |

## Official catalog preflight and fallback

An upstream README may describe an official-catalog install that the local Claude CLI cannot resolve. Before designing the repository wiring, try its exact `claude plugin install <plugin>` command once in the target environment. If it succeeds, use the official catalog path. If it fails with a marketplace-discovery error, do not keep retrying the same command: fetch the upstream `.claude-plugin/marketplace.json`, verify the registered marketplace and plugin names, then use the repository's GitHub Marketplace pattern instead. Record the fallback in the setup function, settings, and tests; this keeps future updates reconciled rather than relying on a one-off manual install.

## The four files (plus tests)

Reference implementation: `setup_claude_superpowers` in `mac/scripts/ai/claude.sh`. Copy its structure exactly (marketplace-exists guard → `marketplace update` → install-or-update branch on `plugin list --json` → enable-if-not-enabled check, each step `|| return 1`).

1. **`mac/scripts/ai/claude.sh`** — add `setup_claude_<name>()` following the reference implementation.
2. **`ai/claude/settings.json`** — add to `enabledPlugins` (`"<plugin>@<marketplace>": true`) and `extraKnownMarketplaces` (name-keyed, `{"source": {"repo": "...", "source": "github"}}` for a GitHub repo add, or `{"source": {"source": "git", "url": "..."}}` for a bare git URL like `tsumiki`). Keep both objects alphabetically sorted by key — this is a hand-maintained convention with no enforcing test, so check it manually (`python3 -c "import json; ..."` sorted-keys check).
3. **`mac/initialization/ai/claude.sh`** — call the new setup function.
4. **`mac/updates/claude.sh`** — call the new setup function in the **same relative position**. Omitting it means the plugin never gets installed/repaired on existing machines, only on fresh `mac/initialize` runs.
5. **`tests/mac/test_update__context_mode_setup.py`** — despite its name, this file is the de-facto test suite for all Claude/Gemini/Codex plugin wiring (it already covers superpowers, ponytail). Extend it rather than creating a new file:
   - Add the new function name to the `mac/scripts/ai/claude.sh` tuple in `test_assistant_specific_setup_functions_are_defined_in_own_files`.
   - Add the new function name to **both** the init and update tuples in `test_ai_setup_and_update_scripts_source_assistant_setup_before_calls` — `assert_source_before_call` then fails if either script lacks the call.
   - Add a settings-registration test mirroring `test_claude_settings_register_ponytail_plugin`.
   - If the marketplace name differs from the repo slug, add an explicit test with `assertIn`/`assertNotIn` pairs asserting the correct identifier is used in each of the three roles above — this catches a future contributor copy-pasting a wrong ID from an external article.

## `smart_merge_json` never propagates deletions

`ai/claude/settings.json` reaches the live `~/.claude/settings.json` only through `smart_merge_json` (`jq_deepmerge` in `shell/zsh/alias/utils.zsh`; merge rules in the repository `CLAUDE.md`), and **removing** an entry from the repo file does not remove it live. To fully remove a plugin:

1. Delete its `enabledPlugins`/`extraKnownMarketplaces` entries from `ai/claude/settings.json` and its setup-function call sites from both init and update scripts.
2. On the live machine: `claude plugin uninstall <plugin>@<marketplace>` then `claude plugin marketplace remove <marketplace>` — these clean up `~/.claude/settings.json` automatically, so no manual JSON editing is normally needed.
3. Verify with `claude plugin list --json | jq '.[] | select(.id|test("<plugin>"))'` (expect empty) and `grep -c <plugin> ~/.claude/settings.json` (expect 0 or no match).

A leftover `.orphaned_at`-marked directory under `~/.claude/plugins/cache/<marketplace>/` after uninstall is Claude Code's own GC bookkeeping, not a stray artifact of this repo's tooling — leave it for Claude Code to reap rather than deleting it by hand.

## Claude Code mods

Claude Code mods (hooks-module plugins, e.g. `ai/claude/mods/slash-anywhere/`) are loaded in place through `env.CLAUDE_CODE_PLUGIN_DIRS` in `ai/claude/settings.json`, `~`-prefixed paths joined with `:` (currently `slash-anywhere` and `rich-output`) merged by `smart_merge_json`. The merge never propagates deletions, so removing a mod also means deleting the key from the live `~/.claude/settings.json`. Loading a mod makes the engine write `tsconfig.json` and `.claude-plugin/types/` into its folder; both are gitignored, never commit them.

Claude Code mod sources (`ai/claude/mods/<mod>/hooks/*.ts[x]`) have no mapped tests: `--paths` on them prints "No mapped tests", and the Python test under `tests/ai/claude/` only checks the folder structure. Run the mod's own tests with `claude plugin test ai/claude/mods/<mod>` in addition.
