#!/bin/bash
# AIレビューのランディレクトリ管理。
# 使い方:
#   ai_review_run_dir.sh <pr_number> [--from-run <run_dir>]  新規ランを作成
#   ai_review_run_dir.sh --latest <pr_number>   最新ランディレクトリの実体パスを出力(作成しない)
#   ai_review_run_dir.sh --mark-self-reviewed <pr_number> <sha> <種類>  セルフレビュー完了を記録
#   ai_review_run_dir.sh --self-reviewed <pr_number> <sha>  そのコミットの完了記録を出力(SHA, 種類, 日時のTSV)
#   ai_review_run_dir.sh --mark-reviewed <pr_number> <sha> <claude|codex|gemini>  レビューし終えたコミットを記録
#   ai_review_run_dir.sh --last-reviewed <pr_number> <claude|codex|gemini>  そのAIの最後の記録を出力(なければ空)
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

# 記録はランの外(PRディレクトリ直下)に置き、古いランの整理で消えないようにする
ai_review_mark_self_reviewed() {
    local pr_number="$1" sha="$2" kind="$3" pr_dir
    if [[ ! "$sha" =~ ^[0-9a-f]{40}$ || ! "$kind" =~ ^[a-z-]+$ ]]; then
        echo "コミットSHAまたはレビュー種類が不正です: $sha $kind" >&2
        return 2
    fi
    pr_dir=$(ai_review_pr_dir "$pr_number") || return 1
    mkdir -p "$pr_dir" || return 1
    printf '%s\t%s\t%s\n' "$sha" "$kind" "$(date '+%Y-%m-%d %H:%M')" >> "${pr_dir}/self_reviews.tsv"
}

ai_review_self_reviewed() {
    local pr_dir
    pr_dir=$(ai_review_pr_dir "$1") || return 1
    [[ -f "${pr_dir}/self_reviews.tsv" ]] || return 0
    awk -F '\t' -v sha="$2" '$1 == sha' "${pr_dir}/self_reviews.tsv"
}

ai_review_valid_ai() {
    [[ "$1" =~ ^(claude|codex|gemini)$ ]] && return 0
    echo "AI名が不正です: $1" >&2
    return 2
}

# レビューし終えたコミットをAIごとに記録する(増分レビューの起点)
ai_review_mark_reviewed() {
    local pr_number="$1" sha="$2" ai="$3" pr_dir
    ai_review_valid_ai "$ai" || return
    if [[ ! "$sha" =~ ^[0-9a-f]{40}$ ]]; then
        echo "コミットSHAが不正です: $sha" >&2
        return 2
    fi
    pr_dir=$(ai_review_pr_dir "$pr_number") || return 1
    mkdir -p "$pr_dir" || return 1
    printf '%s\t%s\t%s\n' "$sha" "$ai" "$(date '+%Y-%m-%d %H:%M')" >> "${pr_dir}/reviewed.tsv"
}

# そのAIが最後にレビューしたコミットを出力する。記録がなければ何も出力しない
ai_review_last_reviewed() {
    local pr_number="$1" ai="$2" pr_dir
    ai_review_valid_ai "$ai" || return
    pr_dir=$(ai_review_pr_dir "$pr_number") || return 1
    [[ -f "${pr_dir}/reviewed.tsv" ]] || return 0
    awk -F '\t' -v ai="$ai" '$2 == ai { sha = $1 } END { if (sha) print sha }' "${pr_dir}/reviewed.tsv"
}

if [[ "${BASH_SOURCE[0]}" == "$0" ]]; then
    if [[ "${1:-}" == "--mark-self-reviewed" && $# -eq 4 ]]; then
        ai_review_mark_self_reviewed "$2" "$3" "$4"
    elif [[ "${1:-}" == "--self-reviewed" && $# -eq 3 ]]; then
        ai_review_self_reviewed "$2" "$3"
    elif [[ "${1:-}" == --*self-reviewed ]]; then
        echo "使い方: $0 --mark-self-reviewed <pr_number> <sha> <種類> | --self-reviewed <pr_number> <sha>" >&2
        exit 2
    elif [[ "${1:-}" == "--mark-reviewed" && $# -eq 4 ]]; then
        ai_review_mark_reviewed "$2" "$3" "$4"
    elif [[ "${1:-}" == "--last-reviewed" && $# -eq 3 ]]; then
        ai_review_last_reviewed "$2" "$3"
    elif [[ "${1:-}" == --*-reviewed ]]; then
        echo "使い方: $0 --mark-reviewed <pr_number> <sha> <AI> | --last-reviewed <pr_number> <AI>" >&2
        exit 2
    elif [[ "${1:-}" == "--latest" ]]; then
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
