#!/bin/zsh

# Project-local Node managers can put per-version global bins before Homebrew.
# Keep cx on the Homebrew Codex install so updates are not repo-specific.
cx-update() {
    homebrew_npm i -g @openai/codex@latest
}

cx() {
    setopt localoptions localtraps
    # When codex dies to mashed Ctrl-C, zsh aborts this function too; the
    # always block still runs, and ignoring INT keeps further Ctrl-C from
    # killing the cleanup itself.
    local codex_status=130

    no_notify homebrew_run codex --dangerously-bypass-hook-trust "$@"
    codex_status=$?

    return $codex_status
}

cxeh() {
    cx -c 'model_reasoning_effort="high"' "$@"
}

# `s` selects Sol.
cxs() {
    cx --model gpt-6.2-sol "$@"
}

cxseh() {
    cxs -c 'model_reasoning_effort="high"' "$@"
}

# `a` selects Astra.
cxa() {
    cx --model gpt-6.3-astra "$@"
}

cxaeh() {
    cxa -c 'model_reasoning_effort="high"' "$@"
}

# `t` selects Terra.
cxt() {
    cx --model gpt-6.1-terra "$@"
}

cxteh() {
    cxt -c 'model_reasoning_effort="high"'  "$@"
}

# `l` selects Luna.
cxl() {
    cx --model gpt-6-luna "$@"
}

cxleh() {
    cxl -c 'model_reasoning_effort="high"' "$@"
}

cxmx() {
    cxa -c 'model_reasoning_effort="high"' "$@"
}

cxr() { cx resume "$@" }

cxsr() { cxs resume "$@" }

cxar() { cxa resume "$@" }

cxtr() { cxt resume "$@" }

cxlr() { cxl resume "$@" }

cxmxr() { cxmx resume "$@" }

cx-pr-body() {
    local pr_number
    pr_number=$(gh pr view --json number --jq .number) || {
        echo "現在のブランチに対応するPRが見つかりません。" >&2
        return 1
    }
    cxs --dangerously-bypass-approvals-and-sandbox "\$pr-body PR #$pr_number のbodyを生成して $*"
}

cx-pr-create() {
    local title="$*"
    if [[ -z "$title" ]]; then
        echo 'Usage: cx-pr-create "<title>"' >&2
        return 1
    fi

    local branch
    branch=$(br_fmt) || return $?

    gh pr create --base "$branch" --title "$title" --body "" || return $?

    local pr_number
    pr_number=$(gh pr view --json number --jq .number) || {
        echo "作成したPR番号を取得できませんでした。" >&2
        return 1
    }
    local ai_exit
    cxs -c 'model_reasoning_effort="high"' --dangerously-bypass-approvals-and-sandbox "\$pr-body PR #$pr_number のbodyを生成して"
    ai_exit=$?
    pr_reviewer_reminder
    return $ai_exit
}

# 軽量版: Sol・effort medium
cx-pr-review() {
    local pr_number review_prompt
    _ai_pr_review_resolve_args pr_number review_prompt "$@" || return 1
    cxs -c 'model_reasoning_effort="medium"' --dangerously-bypass-approvals-and-sandbox "\$pr-review PR #$pr_number をレビューして${review_prompt:+ $review_prompt}"
}

# 高effort版: Astra・effort high
cxmx-pr-review() {
    local pr_number review_prompt
    _ai_pr_review_resolve_args pr_number review_prompt "$@" || return 1
    cxmx --dangerously-bypass-approvals-and-sandbox "\$pr-review PR #$pr_number をレビューして${review_prompt:+ $review_prompt}"
}

cx-pr-review-subagent() {
    local pr_number review_prompt
    _ai_pr_review_resolve_args pr_number review_prompt "$@" || return 1
    cxs -c 'model_reasoning_effort="high"' --dangerously-bypass-approvals-and-sandbox "\$pr-review-subagents PR #$pr_number をレビューして${review_prompt:+ $review_prompt}"
}

# 修正承認フローがあるため権限バイパスは付けない
cx-self-review() {
    cxs "\$pr-self-review${*:+ $*}"
}

cx-self-review-subagents() {
    cxt -c 'model_reasoning_effort="high"' "\$pr-self-review-subagents${*:+ $*}"
}

# コメントごとの承認フローがあるため権限バイパスは付けない
cx-pr-comment-implement-batch() {
    cxs "\$pr-comment-implement-batch${*:+ $*}"
}
alias cx-pcib='cx-pr-comment-implement-batch'

# 承認が必要なスレッドが残るため権限バイパスは付けない
cx-pr-comment-implement-batch-self() {
    cxs "\$pr-comment-implement-batch-self${*:+ $*}"
}
alias cx-pcibs='cx-pr-comment-implement-batch-self'

cx-review-merge() {
    local run_dir="$1"
    if [[ -z "$run_dir" ]]; then
        echo "Usage: cx-review-merge <run_dir>" >&2
        return 1
    fi
    cxteh --dangerously-bypass-approvals-and-sandbox "\$review-merge $run_dir"
}

cx-review-post() {
    if typeset -f _ai_review_run_route >/dev/null; then
        _ai_review_run_route _cx-review-post "$@"
    else
        _cx-review-post "$@"
    fi
}

_cx-review-post() {
    cxt -c 'model_reasoning_effort="medium"' --dangerously-bypass-approvals-and-sandbox "\$review-post $*"
}

cx-review-fix() {
    if typeset -f _ai_review_run_route >/dev/null; then
        _ai_review_run_route _cx-review-fix "$@"
    else
        _cx-review-fix "$@"
    fi
}

_cx-review-fix() {
    cxs "\$review-fix $*"
}

cx-review-consider() {
    if typeset -f _ai_review_run_route >/dev/null; then
        _ai_review_run_route _cx-review-consider "$@"
    else
        _cx-review-consider "$@"
    fi
}

_cx-review-consider() {
    cxs "\$review-consider $*"
}

cx-audit-fix() {
    cxs "\$audit-fix $*"
}

alias cx-pr-comment-review='noglob _cx-pr-comment-review'
alias cx-pcr='noglob _cx-pr-comment-review'
alias cxs-pcr='noglob _cx-pr-comment-review'
_cx-pr-comment-review() {
    cxs -c 'model_reasoning_effort="medium"' --dangerously-bypass-approvals-and-sandbox "\$pr-comment-review $*"
}

alias cx-pr-comment-implement='noglob _ai_pci_route _cx-pr-comment-implement'
alias cx-pci='noglob _ai_pci_route _cx-pci'
alias cxeh-pci='noglob _ai_pci_route _cxeh-pci'
alias cxs-pci='noglob _ai_pci_route _cx-pr-comment-implement'
_cx-pci() {
    cx "\$pr-comment-implement $*"
}
_cxeh-pci() {
    cxeh "\$pr-comment-implement $*"
}
_cx-pr-comment-implement() {
    cxs "\$pr-comment-implement $*"
}

alias cxmx-pr-comment-implement='noglob _ai_pci_route _cxmx-pr-comment-implement'
alias cxmx-pci='noglob _ai_pci_route _cxmx-pr-comment-implement'
_cxmx-pr-comment-implement() {
    cxmx "\$pr-comment-implement $*"
}
