#!/bin/zsh

source "${Repo}mac/scripts/ai/rtk.sh"

function setup_gemini_rtk() {
  echo "Ensuring Gemini RTK hook..."

  require_rtk_token_killer || return 1
  ensure_rtk_hook "$HOME/.gemini/settings.json" "BeforeTool" "run_shell_command" "rtk hook gemini"
}

function _remove_gemini_env_destination_symlink() {
  local dst="$1"

  if [[ -L "$dst" ]]; then
    echo "rm $dst"
    /bin/rm "$dst" || return 1
  fi
}

function sync_gemini_env_repo_to_home() {
  local src="${Repo}ai/gemini/.env"
  local dst="$HOME/.gemini/.env"

  echo "Syncing Gemini .env to home..."
  _remove_gemini_env_destination_symlink "$dst" || return 1
  smart_copy "$src" "$dst"
}

function sync_gemini_env_home_to_repo() {
  local src="$HOME/.gemini/.env"
  local dst="${Repo}ai/gemini/.env"

  if [[ ! -e "$src" && ! -L "$src" ]]; then
    echo "Skipping Gemini .env repo sync; source not found: $src"
    return 0
  fi

  echo "Syncing Gemini .env to repository..."
  _remove_gemini_env_destination_symlink "$dst" || return 1
  smart_copy "$src" "$dst"
}


function setup_gemini_superpowers() {
  echo "Ensuring Gemini Superpowers extension..."

  require_ai_setup_command gemini || return 1

  if gemini extensions list 2>&1 | /usr/bin/grep -Eq '^[^[:space:]]+[[:space:]]+superpowers[[:space:]]+\('; then
    gemini extensions update superpowers || return 1
  else
    # --consent はセキュリティ確認、--skip-settings はインストール時の設定プロセスをそれぞれ抑止する。
    gemini extensions install https://github.com/obra/superpowers --auto-update --consent --skip-settings || return 1
  fi

  gemini extensions enable superpowers || return 1
}


function setup_gemini_regular_file_agents() {
  # Gemini CLI's loadAgentsFromDirectory filters with entry.isFile(), which ignores
  # symlinks in ~/.gemini/agents/. Keep all generated agent definitions as regular files.
  python3 - "${Repo}ai/gemini/agents" "$HOME/.gemini/agents" <<'PYTHON'
import os
from pathlib import Path
import sys
import tempfile

source_dir, dest_dir = map(Path, sys.argv[1:])
roles = {
    f"pr-reviewer-{dimension}": (
        "# GENERATED FILE - do not edit. Sources: ai/common/pr_review_subagents/, "
        "ai/gemini/agents_src/. Regen: mac/updates/gemini.sh."
    )
    for dimension in ("bugs", "claims", "design", "history", "performance", "security", "tests")
}
roles["pr-review-verifier"] = (
    "# GENERATED FILE - do not edit. Sources: ai/common/pr_review_subagents/verifier_core.md, "
    "ai/gemini/agents_src/pr_review_verify/. Regen: mac/updates/gemini.sh."
)
roles.update({
    f"config-auditor-{dimension}": (
        "# GENERATED FILE - do not edit. Sources: ai/common/config_audit_subagents/, "
        "ai/gemini/agents_src/config_audit/. Regen: mac/updates/gemini.sh."
    )
    for dimension in ("default", "conflict", "overlap", "patch", "ambiguity", "concise")
})
roles.update({
    f"audit-fix-{role}": (
        "# GENERATED FILE - do not edit. Sources: ai/common/audit_fix_subagents/, "
        "ai/gemini/agents_src/audit_fix/. Regen: mac/updates/gemini.sh."
    )
    for role in ("considerer", "designer", "implementer")
})

def parse_frontmatter(text: str, label: str) -> list[str]:
    lines = text.splitlines()
    if not lines or lines[0] != "---":
        raise ValueError(f"Missing YAML frontmatter opening in {label}")
    try:
        end = lines.index("---", 1)
    except ValueError as exc:
        raise ValueError(f"Missing YAML frontmatter closing in {label}") from exc
    fm = lines[1:end]
    if not any(line.startswith("name:") for line in fm):
        raise ValueError(f"Missing name field in frontmatter of {label}")
    return fm

pending = []
try:
    # Validate every source and destination before replacing any role.
    for role, notice in roles.items():
        source = source_dir / f"{role}.md"
        destination = dest_dir / source.name
        content = source.read_bytes()
        fm_lines = parse_frontmatter(content.decode("utf-8"), str(source))
        if notice not in fm_lines:
            raise ValueError(f"Missing generated notice in {source}")
        if destination.is_symlink():
            if destination.resolve() != source.resolve():
                raise ValueError(f"Unexpected agent symlink: {destination}")
        elif destination.exists():
            if not destination.is_file():
                raise ValueError(f"Unexpected agent destination: {destination}")
            existing = destination.read_bytes()
            if existing == content:
                continue
            existing_fm = parse_frontmatter(existing.decode("utf-8"), str(destination))
            if notice not in existing_fm:
                raise ValueError(f"Unexpected agent file: {destination}")
        pending.append((destination, content))
    dest_dir.mkdir(parents=True, exist_ok=True)
    for destination, content in pending:
        temporary = None
        try:
            with tempfile.NamedTemporaryFile(dir=dest_dir, delete=False) as output:
                temporary = Path(output.name)
                output.write(content)
            os.replace(temporary, destination)
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()
except (OSError, UnicodeError, ValueError) as error:
    print(f"Error: cannot install Gemini regular-file agents: {error}", file=sys.stderr)
    sys.exit(1)
PYTHON
}
