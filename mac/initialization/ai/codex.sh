#!/bin/zsh

source "$(dirname "$0")/../../scripts/common.sh"
source "${Repo}mac/scripts/ai/codex.sh"

echo "Setting up Codex..."

npm install -g @openai/codex

# cc-sdd Codex Skills はホームディレクトリにインストールする
(cd "$HOME" && npx --yes cc-sdd@latest --codex-skills --lang ja --manifest "${Repo}ai/codex/cc-sdd-codex-skills-no-agents.json" --overwrite force)

setup_ai_mcp install
setup_ai_pr_tools

# 共通プロンプトを連結して _AGENTS.md を生成し、~/.codex/AGENTS.md にシンボリックリンク
generate_codex_agents
make_symlink "${Repo}ai/codex/_AGENTS.md" ~/.codex/AGENTS.md

# hooks はファイル単位でシンボリックリンク
mkdir -p ~/.codex/hooks
for file in "${Repo}ai/codex/hooks"/*; do
  if [[ "$(basename "$file")" == test_*.py ]]; then
    continue
  elif [[ -f "$file" ]]; then
    make_symlink "$file" ~/.codex/hooks/$(basename "$file")
  fi
done

# hooks.json は実ファイルへマージ（Orca 等の外部追記をリポジトリへ漏らさない）
setup_codex_hooks_json || return 1

chmod +x ~/.codex/hooks/codex-stop-notification.sh

# rules はファイル単位でシンボリックリンク
rules_dest=~/.codex/rules
mkdir -p "$rules_dest"
for file in "${Repo}ai/codex/rules"/*; do
  if [[ -f "$file" ]]; then
    make_symlink "$file" "${rules_dest}/$(basename "$file")"
  fi
done

# pr-review-subagents のレビュアー定義を共有フラグメントから生成（編集は ai/common/pr_review_subagents/ と ai/codex/agents_src/ へ）
generate_pr_reviewer_agents codex
generate_pr_review_verifier_agents codex

# config-audit の監査エージェント定義を共有フラグメントから生成（編集は ai/common/config_audit_subagents/ と ai/codex/agents_src/config_audit/ へ）
generate_config_auditor_agents codex || exit 1

# review-fix の設計/実装サブエージェント定義を共有フラグメントから生成（編集は ai/common/review_fix_subagents/ と ai/codex/agents_src/review_fix/ へ）
generate_review_fix_agents

# audit-fix の設計/実装サブエージェント定義を共有フラグメントから生成（編集は ai/common/audit_fix_subagents/ と ai/codex/agents_src/audit_fix/ へ）
generate_audit_fix_agents codex

# 生成エージェント全ファミリは実ファイル、ほかの agents はシンボリックリンク
agents_dest=~/.codex/agents
mkdir -p "$agents_dest"
setup_codex_regular_file_agents || exit 1
for file in "${Repo}ai/codex/agents"/*; do
  case "${file:t}" in
    config_auditor_(default|conflict|overlap|patch|ambiguity|concise).toml|audit_fix_(designer|implementer|considerer).toml|review_fix_(designer|implementer).toml|pr_reviewer_(bugs|claims|design|history|performance|security|tests).toml|pr_review_verifier.toml) continue ;;
  esac
  if [[ -f "$file" ]]; then
    make_symlink "$file" "${agents_dest}/$(basename "$file")"
  fi
done

# 共有コアスキルの SKILL.md をソース連結で生成（編集は各 skill_head.md / skill_tail.md / ai/common のコアへ）
generate_codex_skills

# skills はディレクトリ単位でシンボリックリンク（skills/<name>/SKILL.md 構造のため）
setup_ai_skills ~/.codex/skills "${Repo}ai/common/skills" "${Repo}ai/codex/skills"

setup_codex_superpowers
setup_codex_rtk
setup_codex_ponytail
setup_obsidian_skills || exit 1

npm install -g @nogataka/ccresume-codex

# 共通設定テンプレートを ~/.codex/config.toml にマージ
smart_merge_toml "${Repo}ai/codex/config.toml" ~/.codex/config.toml

echo "Codex setup completed."
