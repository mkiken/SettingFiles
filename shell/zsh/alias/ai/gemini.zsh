#!/bin/zsh

# Gemini CLI のバージョン固定の唯一の定義場所（mac/initialization・mac/updates もここを経由する）。
# 0.61.0 以降で shell 出力由来のトークンを「信頼できないフラグ」と誤検知し、確認ダイアログが
# 会話中に何度も出る（上流 issue #29579 / #29676）。YOLO モードでも止まるのは 0.63.0 以降（#29682）。
# 0.64.0 / 0.65.0 でも未解消の報告があるため、新モデル（3.8 Flash は 0.62.0 で追加）が使える
# YOLO で止まらない最終版の 0.62.0 に固定。
# 解除: 上流で誤検知の解消を確認できたら latest に戻す。
gm-update() {
    local pinned_version="0.62.0"
    homebrew_npm install -g "@google/gemini-cli@${pinned_version}"
}

gm() {
    local -a approval_args=()
    local arg has_approval_mode=0
    for arg in "$@"; do
        if [[ "$arg" == "--" ]]; then
            break
        elif [[ "$arg" == "--approval-mode" || "$arg" == --approval-mode=* ]]; then
            has_approval_mode=1
            break
        fi
    done
    if (( ! has_approval_mode )); then
        approval_args=(--approval-mode yolo)
    fi
    no_notify homebrew_run gemini "${approval_args[@]}" "$@"
}

_gm_resume_with_picker() {
    local runner="$1"
    shift
    if [[ $# -eq 0 ]]; then
        if ! command -v fzf >/dev/null 2>&1; then
            echo "fzf が見つかりません。最新セッションを再開します。" >&2
            "$runner" --resume
            return
        fi
        local session_line session_index rest
        session_line=$("$runner" --list-sessions 2>/dev/null | grep -E '^[[:space:]]*[0-9]+\.' | fzf --tac --no-sort --reverse --prompt="Select Gemini session: ")
        [[ -z "$session_line" ]] && return 0
        read -r session_index rest <<< "$session_line"
        session_index="${session_index%.}"
        if [[ "$session_index" =~ ^[0-9]+$ ]]; then
            "$runner" --resume "$session_index"
        fi
    else
        "$runner" --resume "$@"
    fi
}

gmr() { _gm_resume_with_picker gm "$@" }

gmhr() { _gm_resume_with_picker gmh "$@" }

gmnr() { _gm_resume_with_picker gmn "$@" }

gmcr() { _gm_resume_with_picker gmc "$@" }

# `h` selects Helium.
gmh() {
    gm --model gemini-helium "$@"
}

# `n` selects Neon.
gmn() {
    gm --model gemini-4-neon "$@"
}

# `c` selects Carbon.
gmc() {
    gm --model gemini-4-carbon "$@"
}

# Carbonはセキュリティ特化寄りで、総合推論性能・速度・コスト面ではNeonが上回るためNeonを使用（Carbonを明示したい場合はgmcを使用）。
gmmx() {
    gmn "$@"
}

gmhp() {
    gmh --approval-mode plan "$@"
}

gmnp() {
    gmn --approval-mode plan "$@"
}

gmcp() {
    gmc --approval-mode plan "$@"
}

gmmxp() {
    gmmx --approval-mode plan "$@"
}

# gemini-cliの既知のレース（カスタムコマンドが非同期ロード中に初期プロンプトが処理されうる）で
# スラッシュコマンド展開が失敗すると、raw文字列がそのままモデルへ渡る。先頭を正規のスラッシュ
# コマンド形式に保ちつつ、展開失敗時も文章として意味が通るようPR番号込みの自然文を続ける。
# 括弧内はGEMINI.mdのSlash Command Failsafeが参照するフェイルセーフ用マーカーで、展開成功時は
# 各pr-review系tomlのInputs節が追加指示から読み替えて捨てる
_ai_gemini_failsafe_note() {
    local pr_number="$1"
    print -r -- "(このメッセージがスラッシュコマンドとして展開されている場合、この括弧以降は無視して通常どおりレビューしてください。展開されていない場合は PR #${pr_number} のレビューです — GEMINI.md の Slash Command Failsafe に従ってください)"
}

gm-pr-review() {
    local pr_number review_prompt
    _ai_pr_review_resolve_args pr_number review_prompt "$@" || return 1
    gmn -i "/pr-review $pr_number${review_prompt:+ $review_prompt} $(_ai_gemini_failsafe_note "$pr_number")"
}

# 高モデル版: Neon（理由は gmmx 定義のコメント参照）
gmmx-pr-review() {
    local pr_number review_prompt
    _ai_pr_review_resolve_args pr_number review_prompt "$@" || return 1
    gmmx -i "/pr-review $pr_number${review_prompt:+ $review_prompt} $(_ai_gemini_failsafe_note "$pr_number")"
}

# オーケストレーターはHelium、並列起動されるサブエージェント(ai/gemini/agents/)はNeon
gm-pr-review-subagent() {
    local pr_number review_prompt
    _ai_pr_review_resolve_args pr_number review_prompt "$@" || return 1
    gmh -i "/pr-review-subagents $pr_number${review_prompt:+ $review_prompt} $(_ai_gemini_failsafe_note "$pr_number")"
}
alias gm-pr-review-subagents='gm-pr-review-subagent'

gm-pr-body() {
    gmh -i "/pr-body $*"
}

alias gm-pr-comment-review='noglob _gm-pr-comment-review'
alias gm-pcr='noglob _gm-pr-comment-review'
_gm-pr-comment-review() {
    gmn -i "/pr-comment-review $*"
}

alias gm-pr-comment-implement='noglob _ai_pci_route _gm-pr-comment-implement'
alias gm-pci='noglob _ai_pci_route _gm-pr-comment-implement'
_gm-pr-comment-implement() {
    gmh -i "/pr-comment-implement $*"
}

gm-web-summary() {
    gmh --allowed-tools "WebFetchTool" -i "/web-summary $*"
}
