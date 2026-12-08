#!/bin/bash
# AIレビューのランディレクトリ管理。
# 使い方:
#   ai_review_run_dir.sh <pr_number> [--from-run <run_dir>]  新規ランを作成
#   ai_review_run_dir.sh --latest <pr_number>   最新ランディレクトリの実体パスを出力(作成しない)
# 環境変数:
#   AI_REVIEW_CACHE_ROOT  ベースディレクトリ(default: ~/.cache/ai-review)
#   AI_REVIEW_RUN_ID      run-idの固定(テスト用。default: date +%Y%m%d-%H%M%S)
#   AI_REVIEW_KEEP_RUNS   PRごとの保持ラン数(default: 5)

set -u

ai_review_repo_slug() {
    local url
    url=$(git remote get-url origin 2>/dev/null) || {
        echo "git remote origin が見つかりません" >&2
        return 1
    }
    local trimmed="${url%.git}"
    trimmed="${trimmed#ssh://}"
    trimmed="${trimmed#git@}"
    trimmed="${trimmed#https://}"
    trimmed="${trimmed#http://}"
    # scp形式 host:owner/repo をパス形式に揃える
    trimmed="${trimmed/:/\/}"
    local repo="${trimmed##*/}"
    local rest="${trimmed%/*}"
    local owner="${rest##*/}"
    if [[ -z "$owner" || -z "$repo" || "$owner" == "$trimmed" ]]; then
        echo "originのURLからowner/repoを解決できません: $url" >&2
        return 1
    fi
    printf '%s__%s\n' "$owner" "$repo"
}

ai_review_pr_dir() {
    local pr_number="$1"
    local slug
    slug=$(ai_review_repo_slug) || return 1
    printf '%s/%s/pr-%s\n' \
        "${AI_REVIEW_CACHE_ROOT:-$HOME/.cache/ai-review}" "$slug" "$pr_number"
}

ai_review_latest_run_dir() {
    local pr_dir
    pr_dir=$(ai_review_pr_dir "$1") || return 1
    local latest="${pr_dir}/latest"
    if [[ ! -d "$latest" ]]; then
        echo "最新ランが見つかりません: $latest" >&2
        return 1
    fi
    (cd "$latest" && pwd -P)
}

ai_review_prune_old_runs() {
    local pr_dir="$1"
    local protected="${2:-}" new_run="${3:-}"
    local keep="${AI_REVIEW_KEEP_RUNS:-5}"
    local -a runs=()
    local line
    # run-id形式(数字-数字)のディレクトリのみ対象。latestリンクは-type dに一致しない
    while IFS= read -r line; do
        runs+=("$line")
    done < <(find "$pr_dir" -mindepth 1 -maxdepth 1 -type d -name '[0-9]*-[0-9]*' | sort)
    local excess=$(( ${#runs[@]} - keep ))
    local i
    for (( i = 0; i < ${#runs[@]} && excess > 0; i++ )); do
        [[ "${runs[i]}" == "$protected" || "${runs[i]}" == "$new_run" || -e "${runs[i]}/temp_worktree" ]] && continue
        trash "${runs[i]}" || return 1
        ((excess--))
    done
}

ai_review_create_run_dir() {
    local pr_number="$1"
    local pr_dir run_id run_dir source_run="${2:-}" resolved_source="" resolved_pr
    pr_dir=$(ai_review_pr_dir "$pr_number") || return 1
    if [[ -n "$source_run" ]]; then
        resolved_source=$(cd "$source_run" 2>/dev/null && pwd -P) || {
            echo "引き継ぎ元のランが見つかりません: $source_run" >&2; return 1;
        }
        resolved_pr=$(cd "$pr_dir" 2>/dev/null && pwd -P) || return 1
        if [[ "${resolved_source%/*}" != "$resolved_pr" || "$resolved_source" == "$resolved_pr" ]]; then
            echo "引き継ぎ元が同じPRのランではありません: $source_run" >&2; return 1
        fi
    fi
    run_id="${AI_REVIEW_RUN_ID:-$(date +%Y%m%d-%H%M%S)}"
    run_dir="${pr_dir}/${run_id}"
    mkdir -p "$pr_dir" || return 1
    mkdir "$run_dir" || return 1
    if [[ -n "$resolved_source" && -e "$resolved_source/temp_worktree" ]]; then
        if ! mv "$resolved_source/temp_worktree" "$run_dir/temp_worktree"; then
            echo "記録の移動に失敗しました: $resolved_source/temp_worktree" >&2; return 1
        fi
    fi
    if ! ln -sfn "$run_id" "${pr_dir}/latest"; then
        echo "latestの更新に失敗しました。新しいラン: $run_dir" >&2; return 1
    fi
    [[ -n "$resolved_source" ]] && source_run="$pr_dir/${resolved_source##*/}"
    ai_review_prune_old_runs "$pr_dir" "$source_run" "$run_dir" || {
        echo "履歴整理に失敗しました。新しいラン: $run_dir" >&2; return 1;
    }
    printf '%s\n' "$run_dir"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    if [[ "${1:-}" == "--latest" ]]; then
        shift
        ai_review_latest_run_dir "${1:?PR番号が必要です}"
    else
        pr_number="${1:?PR番号が必要です}"
        shift
        if [[ $# -eq 0 ]]; then
            ai_review_create_run_dir "$pr_number"
        elif [[ $# -eq 2 && "$1" == "--from-run" && -n "$2" ]]; then
            ai_review_create_run_dir "$pr_number" "$2"
        else
            echo "使い方: $0 <pr_number> [--from-run <run_dir>]" >&2
            exit 2
        fi
    fi
fi
