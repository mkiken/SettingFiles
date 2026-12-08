#!/bin/zsh

source "$(dirname "$0")/../../scripts/common.sh"
source "${Repo}mac/scripts/ai/gemini.sh"
source "${Repo}shell/zsh/alias/ai/gemini.zsh"

echo "Setting up Gemini..."

# バージョン固定は gm-update 側で一元管理する。
gm-update

setup_ai_mcp install
setup_ai_pr_tools

# jqコマンドの確認
if ! command -v jq &> /dev/null; then
    echo "Error: jq is not installed. Please install it with 'brew install jq'"
    exit 1
fi

# Gemini setup
echo "UPDATE ${Repo}ai/gemini/_GEMINI.md!"

# JSONマージ処理
echo "Merging MCP configuration into settings.json..."
jq -s '.[0] * .[1]' "${Repo}ai/gemini/settings.json" "${Repo}ai/common/mcp.json" > "${Repo}ai/gemini/settings.json.tmp"
mv "${Repo}ai/gemini/settings.json.tmp" "${Repo}ai/gemini/settings.json"
echo "MCP configuration merged successfully!"

make_symlink "${Repo}ai/gemini/_GEMINI.md" ~/.gemini/GEMINI.md
make_symlink "${Repo}ai/common" ~/.gemini/common
# Gemini CLI loads ~/.gemini/.env; keep AI-launched notifications suppressed.
sync_gemini_env_repo_to_home

# ローカルMCP設定があれば一時ファイルにマージしてコピー
LOCAL_MCP="${Repo}ai/common/mcp.local.json"
if [[ -f "$LOCAL_MCP" ]]; then
    echo "Found local MCP config, merging..."
    MERGED_TMP=$(mktemp)
    jq -s '.[0] * .[1]' "${Repo}ai/gemini/settings.json" "$LOCAL_MCP" > "$MERGED_TMP"
    smart_merge_json "$MERGED_TMP" ~/.gemini/settings.json
    rm -f "$MERGED_TMP"
else
    smart_merge_json "${Repo}ai/gemini/settings.json" ~/.gemini/settings.json
fi

# pr-review-subagents のレビュアー定義を共有フラグメントから生成（編集は ai/common/pr_review_subagents/ と ai/gemini/agents_src/ へ）
generate_pr_reviewer_agents gemini
generate_pr_review_verifier_agents gemini

# config-audit の監査エージェント定義を共有フラグメントから生成（編集は ai/common/config_audit_subagents/ と ai/gemini/agents_src/config_audit/ へ）
generate_config_auditor_agents gemini

# audit-fix の設計/実装サブエージェント定義を共有フラグメントから生成（編集は ai/common/audit_fix_subagents/ と ai/gemini/agents_src/audit_fix/ へ）
generate_audit_fix_agents gemini

# agents は Gemini CLI が symlink を無視するため実ファイルとして配置する
setup_gemini_regular_file_agents || exit 1

# commands,hooksなどはディレクトリ内のファイルをシンボリックリンク
for item in commands hooks policies; do
  mkdir -p ~/.gemini/${item}
  for file in "${Repo}ai/gemini/${item}"/*; do
    if [[ "$(basename "$file")" == test_*.py ]]; then
      continue
    elif [[ -f "$file" ]]; then
      make_symlink "$file" ~/.gemini/${item}/$(basename "$file")
    elif [[ -d "$file" ]]; then
      continue
    else
      echo "⚠️  Warning: $(basename "$file") is not a regular file, skipping..."
    fi
  done
done

# 共有コアスキルの SKILL.md を生成（編集はソースの skill_head.md / skill_tail.md / ai/common のコアへ）
generate_gemini_skills

# skills はディレクトリ単位でシンボリックリンク（skills/<name>/SKILL.md 構造のため）
setup_ai_skills ~/.gemini/skills "${Repo}ai/common/skills" "${Repo}ai/gemini/skills"

chmod +x ~/.gemini/hooks/notification.sh

setup_gemini_superpowers
setup_gemini_rtk

echo 'Gemini setup completed.'
