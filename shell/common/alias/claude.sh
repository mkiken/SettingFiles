#!/bin/bash
# Claude aliases - Common for bash and zsh

cl() {
    no_notify claude --allow-dangerously-skip-permissions "$@"
}

# `o` selects Opus.
clo() {
    cl --model 'opus' "$@"
}

# `s` selects Sonnet.
cls() {
    cl --model 'sonnet' "$@"
}

clseh() {
    cls --effort high "$@"
}

cloeh() {
    clo --effort high "$@"
}

# `f` selects Fable.
clf() {
    cl --model 'fable' "$@"
}

# `h` selects Haiku.
clh() {
    cl --model 'haiku' "$@"
}

clfeh() {
    clf --effort high "$@"
}

clheh() {
    clh --effort high "$@"
}

clmx() {
    cloeh "$@"
}

clmxp() {
    clmx --permission-mode plan "$@"
}

cleh() {
    cl --effort high "$@"
}

clp() {
    cl --permission-mode plan "$@"
}

clr() { cl --resume "$@"; }

clor() { clo --resume "$@"; }

clsr() { cls --resume "$@"; }

clhr() { clh --resume "$@"; }

clfr() { clf --resume "$@"; }

cl-web-summary() {
    clo "/web-summary $*"
}

# PR番号（または省略時は現在ブランチのPR）を解決して、起動関数でレビュースキルを実行する共通処理
# 引数: 起動関数 スキル名 [PR番号|URL] [追加指示...]
_cl-pr-review-run() {
    local launcher="$1" skill="$2"
    shift 2

    local pr_number review_prompt
    if [[ $# -gt 0 && "$1" =~ ^(#?[0-9]+|https?://[^[:space:]]+/pull/[0-9]+([/?#].*)?)$ ]]; then
        pr_number="${1#\#}"
        shift
    else
        pr_number=$(gh pr view --json number --jq .number) || {
            echo "現在のブランチに対応するPRが見つかりません。" >&2
            return 1
        }
    fi

    review_prompt="$*"
    "$launcher" --dangerously-skip-permissions "/$skill $pr_number${review_prompt:+ $review_prompt}"
}

# 軽量版: Opus・effortは既定（settings.jsonのeffortLevel）
cl-pr-review() {
    _cl-pr-review-run clo pr-review "$@"
}

# 高effort版: Opus effort high
clmx-pr-review() {
    _cl-pr-review-run clmx pr-review "$@"
}

cl-pr-review-subagents() {
    _cl-pr-review-run clseh pr-review-subagents "$@"
}

# 修正承認フローがあるため権限バイパスは付けない
cl-self-review() {
    clo "/pr-self-review${*:+ $*}"
}

cl-self-review-subagents() {
    clseh "/pr-self-review-subagents${*:+ $*}"
}

# コメントごとの承認フローがあるため権限バイパスは付けない
cl-pr-comment-implement-batch() {
    clo "/pr-comment-implement-batch${*:+ $*}"
}
alias cl-pcib='cl-pr-comment-implement-batch'

# 承認が必要なスレッドが残るため権限バイパスは付けない
cl-pr-comment-implement-batch-self() {
    clo "/pr-comment-implement-batch-self${*:+ $*}"
}
alias cl-pcibs='cl-pr-comment-implement-batch-self'

# 承認フローがあり、X返信の取得にClaude in Chromeを使うため --chrome を付け、権限バイパスは付けない
cl-article-prompt-improve() {
    clo --chrome "/article-prompt-improve${*:+ $*}"
}
alias cl-apim='cl-article-prompt-improve'
alias apim='cl-article-prompt-improve'

cl-review-merge() {
    local run_dir="$1"
    if [[ -z "$run_dir" ]]; then
        echo "Usage: cl-review-merge <run_dir>" >&2
        return 1
    fi
    clseh --dangerously-skip-permissions "/review-merge $run_dir"
}

cl-review-post() {
    if typeset -f _ai_review_run_route >/dev/null; then
        _ai_review_run_route _cl-review-post "$@"
    else
        _cl-review-post "$@"
    fi
}

_cl-review-post() {
    cls --dangerously-skip-permissions "/review-post $*"
}

cl-review-fix() {
    if typeset -f _ai_review_run_route >/dev/null; then
        _ai_review_run_route _cl-review-fix "$@"
    else
        _cl-review-fix "$@"
    fi
}

_cl-review-fix() {
    clp "/review-fix $*"
}

cl-review-consider() {
    if typeset -f _ai_review_run_route >/dev/null; then
        _ai_review_run_route _cl-review-consider "$@"
    else
        _cl-review-consider "$@"
    fi
}

_cl-review-consider() {
    cls "/review-consider $*"
}

cl-audit-fix() {
    clp "/audit-fix $*"
}

_cl-pr-comment-review() {
    clo --effort high --dangerously-skip-permissions "/pr-comment-review $*"
}

_cl-pr-comment-implement() {
    clp "/pr-comment-implement $*"
}

_clmx-pr-comment-implement() {
    clmxp "/pr-comment-implement $*"
}

cl-pr-body() {
    local pr_number
    pr_number=$(gh pr view --json number --jq .number) || {
        echo "現在のブランチに対応するPRが見つかりません。" >&2
        return 1
    }
    clp "/pr-body $pr_number $*"
}

# PR作成系のalias/skillから呼ぶレビュワー設定のリマインダ。
# レビュワーが設定済みかは判定せず常に出力する。本リポジトリのPR作成経路は
# いずれもレビュワーを設定しないため、判定しても常に未設定になる。
# 出力先はstderr。将来コマンド置換で呼ばれてもstdoutを汚さないため。
pr_reviewer_reminder() {
    echo "リマインド: PRのレビュワー設定を忘れないでください。" >&2
}

cl-pr-create() {
    local title="$*"
    if [[ -z "$title" ]]; then
        echo 'Usage: cl-pr-create "<title>"' >&2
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
    clo --dangerously-skip-permissions "/pr-body $pr_number"
    ai_exit=$?
    pr_reviewer_reminder
    return $ai_exit
}

alias cl-update='claude update'
