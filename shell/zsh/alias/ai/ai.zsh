#!/bin/zsh
# AI cross-tool aliases

# カレントウィンドウの絵文字プレフィックス操作に共有実装を使う（未ロード時のみ遅延source）
_ai_ensure_window_name_helper() {
    if ! command -v update_tmux_window_name >/dev/null 2>&1; then
        source "${SET:-$HOME/Desktop/repository/SettingFiles}/shell/tmux/tmux_window_name.sh"
    fi
}

# rename-window-git.sh を呼んで git ベースのウィンドウ名を計算し、🔍プレフィックス付きで返す
_review_window_name() {
    local set_dir="${SET:-$HOME/Desktop/repository/SettingFiles}"
    source "${set_dir}/shell/tmux/tmux_emoji.conf"
    "${set_dir}/shell/tmux/rename-window-git.sh"
    local git_name
    git_name=$(tmux display-message -p '#W')
    # 絵文字プレフィックスを除去してから 🔍 を付与（アイコンスタック防止）
    git_name=$(python3 "${set_dir}/shell/tmux/tmux_emoji.py" "${git_name}")
    echo "${EMOJI_STATUS_REVIEW}${git_name}"
}

_ai_window_base_name() {
    local set_dir="${SET:-$HOME/Desktop/repository/SettingFiles}"
    "${set_dir}/shell/tmux/rename-window-git.sh"
    local git_name
    git_name=$(tmux display-message -p '#W')
    python3 "${set_dir}/shell/tmux/tmux_emoji.py" "${git_name}"
}

_ai_tmux_command() {
    local ai="$1"
    local prompt="$2"
    local prompt_quoted="${(q)prompt}"

    case "${ai}" in
        claude)
            print -r -- "clmx --permission-mode plan ${prompt_quoted}; zsh"
            ;;
        gemini)
            print -r -- "gmmx --approval-mode plan -i ${prompt_quoted}; zsh"
            ;;
        codex)
            print -r -- "cxmx ${prompt_quoted}; zsh"
            ;;
        *)
            return 1
            ;;
    esac
}

_ai_pr_review_arg_is_pr_ref() {
    [[ "$1" =~ '^(#?[0-9]+|https?://[^[:space:]]+/pull/[0-9]+([/?#].*)?)$' ]]
}

_ai_pr_review_assign() {
    local name="$1"
    local value="$2"

    [[ "${name}" =~ '^[A-Za-z_][A-Za-z0-9_]*$' ]] || return 1
    eval "${name}=${(q)value}"
}

_ai_pr_review_resolve_args() {
    local pr_var="$1"
    local prompt_var="$2"
    shift 2

    local resolved_pr_number resolved_review_prompt
    if [[ $# -gt 0 ]] && _ai_pr_review_arg_is_pr_ref "$1"; then
        resolved_pr_number="${1#\#}"
        shift
    else
        resolved_pr_number=$(gh pr view --json number --jq .number) || {
            echo "現在のブランチに対応するPRが見つかりません。" >&2
            return 1
        }
    fi

    resolved_review_prompt="$*"
    _ai_pr_review_assign "${pr_var}" "${resolved_pr_number}" || return 1
    _ai_pr_review_assign "${prompt_var}" "${resolved_review_prompt}" || return 1
}

# func_name + クォート済み引数を連結したコマンド文字列を返す（マルチプレクサ非依存）
_ai_review_command() {
    local func_name="$1"
    shift

    local command="${func_name}"
    local arg
    for arg in "$@"; do
        command+=" ${(q)arg}"
    done

    print -r -- "${command}"
}

# tmux new-window用: コマンド実行後もwindowにシェルを残すため "; zsh" を付与
_ai_review_tmux_command() {
    print -r -- "$(_ai_review_command "$@"); zsh"
}

# レビュー結果の書き出し先(AI_REVIEW_OUTPUT_FILE)を前置した起動コマンドを返す
_ai_review_env_command() {
    local output_file="$1"
    shift
    print -r -- "AI_REVIEW_OUTPUT_FILE=${(q)output_file} $(_ai_review_command "$@")"
}

# tmux new-window用: コマンド実行後もwindowにシェルを残すため "; zsh" を付与
_ai_review_env_tmux_command() {
    print -r -- "$(_ai_review_env_command "$@"); zsh"
}

# 現在の実行環境のマルチプレクサ種別を返す: "herdr" | "tmux" | ""
# auto_multiplexer.zsh / plugin.zsh と同じ優先順位（HERDR_ENV最優先、次にTMUX）
_ai_multiplexer_kind() {
    if [[ "${HERDR_ENV:-}" == "1" ]]; then
        print -r -- "herdr"
    elif [[ -n "${TMUX:-}" ]]; then
        print -r -- "tmux"
    else
        print -r -- ""
    fi
}

source "${SET:-$HOME/Desktop/repository/SettingFiles}/shell/herdr/herdr_wait_shell_ready.sh"

# Herdrで新しいtabを作り、対話シェルが入力を受け付ける状態になるまで待つ（コマンド投入はしない）
# 引数: workspace_id(空ならカレントworkspace), cwd, label,
#       pane_id_var(作成tabのroot pane_idを呼び出し元localへ代入する),
#       [tab_id_var(省略可: 作成tabのtab_idを呼び出し元localへ代入する)],
#       [focus_on_create(省略可: 1なら作成直後にフォーカス)],
#       [env_kv...(省略可: KEY=VALUE ごとに --env を付与する)]
# --env はペインの対話シェル環境へ届く（複数指定可・ライブ検証済み）。正確さが要る値は
# キーストロークではなくこちらで渡す（popups.md「Never carry a value that must be exact」）
_herdr_create_tab() {
    local workspace_id="$1"
    local cwd="$2"
    local label="$3"
    local pane_id_var="$4"
    local tab_id_var="${5:-}"
    local focus_on_create="${6:-0}"
    # 6個未満で呼ばれてもエラーにしないよう、残数の少ない方だけshiftする
    (( $# > 6 )) && shift 6 || shift $#

    local -a create_args=(tab create --cwd "${cwd}" --label "${label}")
    if [[ "${focus_on_create}" == "1" ]]; then
        create_args+=(--focus)
    else
        create_args+=(--no-focus)
    fi
    [[ -n "${workspace_id}" ]] && create_args+=(--workspace "${workspace_id}")

    local env_kv
    for env_kv in "$@"; do
        [[ -n "${env_kv}" ]] && create_args+=(--env "${env_kv}")
    done

    local json
    json=$(herdr "${create_args[@]}") || {
        echo "herdr tab createに失敗しました" >&2
        return 1
    }

    local pane_id
    pane_id=$(print -r -- "${json}" | jq -r '.result.root_pane.pane_id')
    if [[ -z "${pane_id}" || "${pane_id}" == "null" ]]; then
        echo "herdr tab createの結果からpane_idを取得できませんでした" >&2
        return 1
    fi

    if [[ -n "${tab_id_var}" ]]; then
        local created_tab_id
        created_tab_id=$(print -r -- "${json}" | jq -r '.result.tab.tab_id // empty')
        # tab_id欠落は致命ではない: 空を代入して続行し、呼び出し元は生存監視なしに退化する
        [[ -z "${created_tab_id}" ]] && echo "herdr tab createの結果からtab_idを取得できませんでした（生存監視なしで続行）" >&2
        _ai_pr_review_assign "${tab_id_var}" "${created_tab_id}" || return 1
    fi

    _ai_pr_review_assign "${pane_id_var}" "${pane_id}" || return 1

    _herdr_wait_shell_ready "${pane_id}" || return 1
}

# Herdrで新しいtabを作りコマンドを実行する（tmux new-window相当）
# 引数: workspace_id(空ならカレントworkspace), cwd, label, command,
#       [tab_id_var(省略可: 作成tabのtab_idを呼び出し元localへ代入する)],
#       [focus_on_create(省略可: 1なら作成直後にフォーカス)]
_herdr_run_in_new_tab() {
    local workspace_id="$1"
    local cwd="$2"
    local label="$3"
    local command="$4"
    local tab_id_var="${5:-}"
    local focus_on_create="${6:-0}"

    local created_pane_id=""
    if [[ "$command" == : ]]; then
        _herdr_create_tab "$workspace_id" "$cwd" "$label" created_pane_id "$tab_id_var" "$focus_on_create"
        return $?
    fi

    local launch_dir
    launch_dir=$(_herdr_stage_launch "$command") || return 1
    {
        _herdr_create_tab "$workspace_id" "$cwd" "$label" created_pane_id \
            "$tab_id_var" "$focus_on_create" "SETTINGFILES_HERDR_LAUNCH=$launch_dir" || return 1
        _herdr_send_launch "$created_pane_id" "$launch_dir" "$label"
    } always {
        _herdr_cleanup_launch "$launch_dir"
    }
}


_herdr_run_in_named_workspace() {
    local workspace_label="$1" cwd="$2" tab_label="$3" command="$4" focus="$5"
    local focus_flag=--no-focus launch_dir workspace_json workspace_id created_pane_id
    [[ "$focus" == 1 ]] && focus_flag=--focus
    launch_dir=$(_herdr_stage_launch "$command") || return 1
    local launch_env="SETTINGFILES_HERDR_LAUNCH=$launch_dir"
    {
        workspace_json=$("${SET:-$HOME/Desktop/repository/SettingFiles}/shell/herdr/herdr-workspace-reuse.sh" \
            workspace create --label "$workspace_label" --cwd "$cwd" "$focus_flag" --env "$launch_env") || {
            echo "herdr workspace createに失敗しました" >&2
            return 1
        }
        workspace_id=$(print -r -- "$workspace_json" | jq -er '.result.workspace.workspace_id | select(length > 0)') || {
            echo "workspace_idを取得できませんでした" >&2
            return 1
        }
        if [[ "$(print -r -- "$workspace_json" | jq -r '.result.reused')" == true ]]; then
            _herdr_create_tab "$workspace_id" "$cwd" "$tab_label" created_pane_id "" "$focus" "$launch_env" || return 1
        else
            created_pane_id=$(print -r -- "$workspace_json" | jq -er '.result.root_pane.pane_id | select(length > 0)') || {
                echo "pane_idを取得できませんでした" >&2
                return 1
            }
            _herdr_wait_shell_ready "$created_pane_id" || return 1
        fi
        _herdr_send_launch "$created_pane_id" "$launch_dir" "$tab_label"
    } always {
        _herdr_cleanup_launch "$launch_dir"
    }
}

_herdr_receive_launch() {
    local launch_dir="${SETTINGFILES_HERDR_LAUNCH:-}" launch_fd
    [[ -n "$launch_dir" ]] || return 0
    unset SETTINGFILES_HERDR_LAUNCH
    {
        exec {launch_fd}<"$launch_dir/command" || return 1
        # 送信側が確認直後にファイルを片付けても、開いた FD から実行できる。
        /bin/mv "$launch_dir/command" "$launch_dir/started" || return 1
        source "/dev/fd/$launch_fd"
    } always {
        [[ -z "${launch_fd:-}" ]] || exec {launch_fd}<&-
    }
}

_ai_all_tmux() {
    local set_dir="${SET:-$HOME/Desktop/repository/SettingFiles}"
    source "${set_dir}/shell/tmux/tmux_emoji.conf"

    local prompt base_name
    prompt="$*"
    base_name=$(_ai_window_base_name) || return 1

    local gemini_name codex_name
    gemini_name="${EMOJI_ID_GEMINI}${base_name}"
    codex_name="${EMOJI_ID_CODEX}${base_name}"

    local gemini_command codex_command
    gemini_command=$(_ai_tmux_command gemini "${prompt}") || return 1
    codex_command=$(_ai_tmux_command codex "${prompt}") || return 1

    tmux new-window -d -n "${gemini_name}" -c "${PWD}" "zsh -ic ${(q)gemini_command}" || return 1
    tmux new-window -d -n "${codex_name}" -c "${PWD}" "zsh -ic ${(q)codex_command}" || return 1

    # カレントウィンドウは Claude 識別絵文字のみ付与（_ai_window_base_name が git 名へ改名済み）
    _ai_ensure_window_name_helper
    update_tmux_window_name "" "${EMOJI_ID_CLAUDE}"
    clmx --permission-mode plan "${prompt}"
}

# tmux非依存・副作用なしでai-all系のベース名(git名、絵文字なし)を計算する
# filter/ai.zsh の _review_window_git_name（純git実装）を流用する
_ai_all_herdr_base_name() {
    if ! command -v _review_window_git_name >/dev/null 2>&1; then
        echo "_review_window_git_name が見つかりません（filter/ai.zsh が未ロード）" >&2
        return 1
    fi
    _review_window_git_name "${PWD}"
}

_ai_herdr_command() {
    local ai="$1"
    local prompt="$2"
    local prompt_quoted="${(q)prompt}"

    # herdr pane run は既存の対話シェルにコマンドを投入する方式のため、
    # tmux版と違い "; zsh" のようなシェル残存サフィックスは不要
    case "${ai}" in
        gemini)
            print -r -- "gmmx -i ${prompt_quoted}"
            ;;
        codex)
            print -r -- "cxmx ${prompt_quoted}"
            ;;
        *)
            return 1
            ;;
    esac
}

# カレントHerdr paneが属するtab_idを解決する（HERDR_TAB_ID優先、無ければ pane get で解決）
_ai_herdr_current_tab_id() {
    if [[ -n "${HERDR_TAB_ID:-}" ]]; then
        print -r -- "${HERDR_TAB_ID}"
        return 0
    fi
    [[ -z "${HERDR_PANE_ID:-}" ]] && return 1
    herdr pane get "${HERDR_PANE_ID}" 2>/dev/null | jq -r '.result.pane.tab_id // empty' 2>/dev/null
}

_ai_all_herdr() {
    local set_dir="${SET:-$HOME/Desktop/repository/SettingFiles}"
    source "${set_dir}/shell/tmux/tmux_emoji.conf"

    local prompt base_name
    prompt="$*"
    base_name=$(_ai_all_herdr_base_name) || return 1

    local gemini_command codex_command
    gemini_command=$(_ai_herdr_command gemini "${prompt}") || return 1
    codex_command=$(_ai_herdr_command codex "${prompt}") || return 1

    _herdr_run_in_new_tab "" "${PWD}" "${EMOJI_ID_GEMINI}${base_name}" "${gemini_command}" || return 1
    _herdr_run_in_new_tab "" "${PWD}" "${EMOJI_ID_CODEX}${base_name}" "${codex_command}" || return 1

    # カレントtab(Claude)を明示ラベル付けしてから起動。notify-richプラグインは
    # 識別絵文字を発火paneのagentから毎回再導出するため、手動付与と競合しない。
    local tab_id
    tab_id=$(_ai_herdr_current_tab_id)
    [[ -n "${tab_id}" ]] && herdr tab rename "${tab_id}" "${EMOJI_ID_CLAUDE}${base_name}" >/dev/null 2>&1
    clmx "${prompt}"
}

ai-all() {
    if [[ $# -eq 0 ]]; then
        echo "Usage: ai-all <prompt>" >&2
        return 1
    fi

    case "$(_ai_multiplexer_kind)" in
        herdr) _ai_all_herdr "$@" ;;
        tmux) _ai_all_tmux "$@" ;;
        *)
            echo "tmuxまたはHerdr内で実行してください" >&2
            return 1
            ;;
    esac
}

# review系Herdrタブ名の本体（<repo本体名>#<PR番号>）を返す
# repo本体名はworktreeではなくgit common dirの親ディレクトリ名。PR番号は先頭のreview引数
# （#N / N / PR URL）、無ければcwdの現在ブランチのPR。どちらか取れなければ
# filter/ai.zsh の _review_window_git_name（<repo>/<ブランチ末尾>）へ戻す
# 引数: cwd（レビュー対象ディレクトリ） [review_args...]
_review_herdr_tab_name() {
    local cwd="$1"
    shift

    local pr_number=""
    if [[ $# -gt 0 ]] && _ai_pr_review_arg_is_pr_ref "$1"; then
        if [[ "$1" =~ '/pull/([0-9]+)' ]]; then
            pr_number="${match[1]}"
        else
            pr_number="${1#\#}"
        fi
    else
        # cdはchpwdフック/zoxideの影響を避けるためbuiltin cd -q（サブシェル内）
        pr_number=$(builtin cd -q "${cwd}" 2>/dev/null && gh pr view --json number --jq .number 2>/dev/null)
    fi

    local common_dir repo_name=""
    common_dir=$(git -C "${cwd}" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)
    [[ "${common_dir:t}" == ".git" ]] && repo_name="${common_dir:h:t}"

    if [[ -n "${pr_number}" && -n "${repo_name}" ]]; then
        print -r -- "${repo_name}#${pr_number}"
    else
        _review_window_git_name "${cwd}"
    fi
}

# worktree非依存・tmux非依存でreview系のラベル(AI識別絵文字+🔍+タブ名)を組み立てる
# 引数: ai_emoji（省略可。ai-all同様、AI種別を視覚的に区別するための識別絵文字を前置） tab_name（_review_herdr_tab_name の結果）
_ai_review_herdr_label() {
    local ai_emoji="$1"
    local tab_name="$2"
    local set_dir="${SET:-$HOME/Desktop/repository/SettingFiles}"
    source "${set_dir}/shell/tmux/tmux_emoji.conf"

    echo "${ai_emoji}${EMOJI_STATUS_REVIEW}${tab_name}"
}

# レビュー用Herdr workspace（label: <variant>-<ディレクトリ名>）を作成または再利用し、
# 応答JSONをそのまま出力する（新規作成時は初期タブ/root paneも含む）
# run_dirはherdrのAPI経由（--env）でorchestratorタブのシェル環境へ渡す:
# 投入コマンドからパス文字列を消すためで、pane runのキーストローク送信が末尾欠落しても
# 別ランのパスが成立してしまう事故を構造的に防ぐ
# 引数: variant（review / review-subagents。ラベルの前置に使い、fzf側の--label-prefixと
#   同じ文字列にして表示を揃える） cwd（初期tabのcwd。ラベルのディレクトリ名にも使う） run_dir
_herdr_create_review_workspace() {
    local variant="$1"
    local cwd="$2"
    local run_dir="$3"

    local ws_json
    ws_json=$("${SET:-$HOME/Desktop/repository/SettingFiles}/shell/herdr/herdr-workspace-reuse.sh" \
        workspace create --label "${variant}-${cwd:t}" --cwd "${cwd}" \
        --env "AI_REVIEW_RUN_DIR=${run_dir}" \
        --env "AI_REVIEW_ORCHESTRATOR=${AI_REVIEW_ORCHESTRATOR:-claude}" --no-focus) || {
        echo "herdr workspace createに失敗しました" >&2
        return 1
    }
    print -r -- "${ws_json}"
}

# orchestratorタブへ _review_watch を投入し、実際に起動したことを確認する。
# 検証送信の共通実装は _herdr_send_verified。ここではwatch固有の
# マーカー（${run_dir}/watch_started）と失敗時の手動復旧手順だけを持つ。
# run_dirは workspace/tab create の --env で渡してあるため引数なしで投入する
# 引数: pane_id run_dir
_herdr_send_watch_verified() {
    local pane_id="$1"
    local run_dir="$2"

    _herdr_send_verified "${pane_id}" "${run_dir}/watch_started" "_review_watch" && return 0

    echo "完了待ち(_review_watch)の起動を確認できませんでした (pane_id=${pane_id})" >&2
    echo "レビュー自体は進行中です。orchestratorタブで手動実行してください: _review_watch ${run_dir}" >&2
    return 1
}

# AIタブへレビュー起動トークン(_review_run_ai)を投入し、着地をマーカーで検証する。
# 失敗時は当該AIの手動復旧手順を案内する（起動ファイルとタブは残っているので手で叩ける）
# 引数: pane_id run_dir ai(claude/gemini/codex)
_review_send_ai_launch() {
    local pane_id="$1"
    local run_dir="$2"
    local ai="$3"

    _herdr_send_verified "${pane_id}" "${run_dir}/launched_${ai}" "_review_run_ai" && return 0

    echo "${ai}のレビュー起動を確認できませんでした (pane_id=${pane_id})" >&2
    echo "${ai}タブで手動実行してください: AI_REVIEW_LAUNCH_FILE=${run_dir}/launch_${ai} _review_run_ai" >&2
    return 1
}

# AIタブ内で実行される: --env で渡った AI_REVIEW_LAUNCH_FILE からレビュー起動コマンドを読み、
# マーカーをtouchしてから実行する。
# 引数なしの固定トークンとして投入されるのは、pane run送信の末尾欠落で
# 壊れた引数のまま実行される事故を構造的に防ぐため（popups.md参照）。
# マーカーtouchを最初の行為にすることで、遅延着弾と再送が両方実行されるキュー競合でも
# 2回目は既存マーカーで no-op になり、AI CLIが二重起動しない
_review_run_ai() {
    local launch_file="${AI_REVIEW_LAUNCH_FILE:-}"

    if [[ -z "${launch_file}" ]]; then
        echo "AI_REVIEW_LAUNCH_FILEが未設定です（--env渡しの欠落）: このタブでは起動できません" >&2
        return 1
    fi
    if [[ ! -f "${launch_file}" ]]; then
        echo "起動コマンドファイルがありません: ${launch_file}" >&2
        return 1
    fi

    local run_dir="${launch_file:h}"
    local ai="${${launch_file:t}#launch_}"
    local marker="${run_dir}/launched_${ai}"

    if [[ -f "${marker}" ]]; then
        echo "${ai}のレビューは既に起動済みです（二重起動を回避しました）: ${marker}"
        return 0
    fi

    # 起動側の着地検証マーカー。実行前にtouchすることで、再送との競合時も1回だけ起動する
    : > "${marker}"
    source "${launch_file}"
}

# 選択したAIをレビュー用workspace（<variant>-<ディレクトリ名>）の新規タブで起動する（herdr）
# 引数: create_watcher(1なら完了待ち〜マージをorchestratorタブで実行) variant(review/review-subagents) run_dir claude_fn gemini_fn codex_fn review_args...
# variantはworkspaceラベルにのみ反映する。タブ名（AI/orchestrator）はworkspace内に
# 居れば区別が自明なため、バリアント間で意図的に同一のままにする
# 呼び出し元タブは拘束しない: 新規spaceでは初期タブ、再利用時は新規タブへ
# orchestrator（_review_watch実行）を委譲する
_review_launch_herdr() {
    local create_watcher="$1" variant="$2" run_dir="$3" claude_fn="$4" gemini_fn="$5" codex_fn="$6"
    shift 6
    local -a review_args=("$@")

    local set_dir="${SET:-$HOME/Desktop/repository/SettingFiles}"
    source "${set_dir}/shell/tmux/tmux_emoji.conf"

    # レビュー対象ディレクトリ: AI_REVIEW_CWDが未設定なら$PWD（従来どおり）
    # worktreeピッカー経由のfreviewはコマンド前置でこれを渡し、workspace/タブ/ラベルを
    # 選択worktree基準にする（exportしないため並列実行でも他プロセスへ漏れない）
    local review_cwd="${AI_REVIEW_CWD:-${PWD}}"

    local -a providers=(claude gemini codex)
    (( ${+review_providers} )) && providers=("${review_providers[@]}")
    local -A labels commands
    local ai emoji fn
    local tab_name
    tab_name=$(_review_herdr_tab_name "${review_cwd}" "${review_args[@]}") || return 1
    for ai in "${providers[@]}"; do
        case "${ai}" in
            claude) emoji="${EMOJI_ID_CLAUDE}"; fn="${claude_fn}" ;;
            gemini) emoji="${EMOJI_ID_GEMINI}"; fn="${gemini_fn}" ;;
            codex) emoji="${EMOJI_ID_CODEX}"; fn="${codex_fn}" ;;
        esac
        labels[$ai]=$(_ai_review_herdr_label "${emoji}" "${tab_name}") || return 1
        commands[$ai]=$(_ai_review_env_command "${run_dir}/${ai}.md" "${fn}" "${review_args[@]}") || return 1
    done

    local ws_json ws_id orch_tab_id orch_pane_id
    ws_json=$(_herdr_create_review_workspace "${variant}" "${review_cwd}" "${run_dir}") || return 1
    ws_id=$(print -r -- "${ws_json}" | jq -r '.result.workspace.workspace_id // empty')
    if [[ -z "${ws_id}" ]]; then
        echo "review workspaceのworkspace_id取得に失敗しました" >&2
        return 1
    fi
    orch_tab_id=$(print -r -- "${ws_json}" | jq -r '.result.tab.tab_id // empty')
    orch_pane_id=$(print -r -- "${ws_json}" | jq -r '.result.root_pane.pane_id // empty')

    if [[ "${create_watcher}" == "1" ]]; then
        if [[ "$(print -r -- "${ws_json}" | jq -r '.result.reused')" == "true" ]]; then
            _herdr_create_tab "${ws_id}" "${review_cwd}" \
                "${EMOJI_STATUS_REVIEW}orchestrator:${tab_name}" \
                orch_pane_id orch_tab_id 0 "AI_REVIEW_RUN_DIR=${run_dir}" \
                "AI_REVIEW_ORCHESTRATOR=${AI_REVIEW_ORCHESTRATOR:-claude}" || return 1
        fi
    fi

    # 起動コマンドはキーストロークに載せずファイルへ書き、タブ側は AI_REVIEW_LAUNCH_FILE
    # （--env）を頼りに固定トークン `_review_run_ai` だけを受け取る。
    # pane runの末尾欠落で長いコマンドが壊れた引数のまま実行された事故（watch_specs事故）が
    # 実測済みのため、送信文字列を最小化してから着地をマーカーで検証する
    local -A tabs panes
    local review_pane review_tab
    local -a watch_specs=()
    for ai in "${providers[@]}"; do
        print -r -- "${commands[$ai]}" > "${run_dir}/launch_${ai}" || return 1
    done
    for ai in "${providers[@]}"; do
        review_pane=""; review_tab=""
        _herdr_create_tab "${ws_id}" "${review_cwd}" "${labels[$ai]}" review_pane review_tab 0 \
            "AI_REVIEW_LAUNCH_FILE=${run_dir}/launch_${ai}" || return 1
        panes[$ai]="${review_pane}"
        tabs[$ai]="${review_tab}"
    done
    for ai in "${providers[@]}"; do
        _review_send_ai_launch "${panes[$ai]}" "${run_dir}" "${ai}" || return 1
        watch_specs+=("${ai}.md${tabs[$ai]:+=${tabs[$ai]}}")
    done

    # ファイル渡しで pane run の末尾欠落による監視対象の欠落を防ぐ。
    print -rl -- "${watch_specs[@]}" > "${run_dir}/watch_specs" || return 1

    if [[ "${create_watcher}" == "1" ]]; then
        if [[ -z "${orch_pane_id}" ]]; then
            echo "review workspaceのroot pane取得に失敗しました" >&2
            return 1
        fi
        # 初期タブをorchestratorタブとして使う: ラベル付けして完了待ち〜マージを投入する
        # 注: renameした手動ラベルはauto_managed=falseのため、マージでclaudeが動いても
        # 本文は自動置換されず "orchestrator:<git名>" が残り続ける（専用タブなので意図どおり）
        [[ -n "${orch_tab_id}" ]] && herdr tab rename "${orch_tab_id}" \
            "${EMOJI_STATUS_REVIEW}orchestrator:${tab_name}" >/dev/null 2>&1
        _herdr_wait_shell_ready "${orch_pane_id}" || return 1
        _herdr_send_watch_verified "${orch_pane_id}" "${run_dir}" || return 1
    fi

    herdr workspace focus "${ws_id}" >/dev/null || {
        echo "review workspaceのフォーカスに失敗しました (workspace_id=${ws_id})" >&2
        return 1
    }
    # 完了待ちダッシュボードがすぐ見えるようorchestratorタブへフォーカスする（ベストエフォート）
    [[ "${create_watcher}" == "1" && -n "${orch_tab_id}" ]] && herdr tab focus "${orch_tab_id}" >/dev/null 2>&1
    return 0
}

# orchestratorタブ内で実行される: 完了待ち→(出揃い時)AIタブを閉じる→マージ可否判断→review-merge
# 引数: [run_dir] [<file>[=<tab_id>]...]
# run_dir省略時は起動側が workspace/tab create の --env で渡した AI_REVIEW_RUN_DIR を使う。
# 通常経路が環境変数なのは、pane run送信の末尾欠落でパスが別ランのものとして成立する
# 事故を防ぐため。明示引数は手動再実行用に残し、そちらを優先する。
# spec省略時は起動側（_review_launch_herdr）が書いた ${run_dir}/watch_specs から読み戻す。
# 引数で受けるとpane run送信の末尾欠落で一部AIが監視から漏れるため、通常経路はファイル渡し。
# 明示specは手動再実行用に残す
_review_watch() {
    _review_merge_launcher >/dev/null || return 1
    local run_dir="${1:-${AI_REVIEW_RUN_DIR:-}}"
    (( $# > 0 )) && shift

    if [[ -z "${run_dir}" ]]; then
        echo "run_dirが未指定です（AI_REVIEW_RUN_DIRも未設定）: _review_watch <run_dir> で実行してください" >&2
        return 1
    fi

    # run_dir自体の実在確認: 送信欠落がパス途中で起きた場合もここで顕在化する
    if [[ ! -d "${run_dir}" ]]; then
        echo "run_dirがありません（送信コマンドの欠落の可能性）: ${run_dir}" >&2
        return 1
    fi

    # 起動側（_herdr_send_watch_verified）が投入成功を判定するためのマーカー。
    # run_dirはラン毎の新規ディレクトリなので、他ランのマーカーと混同しない
    : > "${run_dir}/watch_started"

    local -a specs=("$@")
    if (( ${#specs[@]} == 0 )); then
        local specs_file="${run_dir}/watch_specs"
        if [[ ! -f "${specs_file}" ]]; then
            echo "watch specファイルがありません: ${specs_file}" >&2
            echo "手動で再実行するには: _review_watch ${run_dir} <file>[=<tab_id>]..." >&2
            return 1
        fi
        specs=("${(@f)$(<"${specs_file}")}")
        specs=(${specs:#})
        if (( ${#specs[@]} == 0 )); then
            echo "watch specファイルが空です: ${specs_file}" >&2
            return 1
        fi
    fi
    local wait_status=0
    bash "$HOME/.config/ai-pr/bin/ai_review_wait.sh" --liveness herdr "${run_dir}" "${specs[@]}" || wait_status=$?

    # AIタブが必要なのは成果物ファイルの生成までなので、出揃った時点（マージ前）で閉じる。
    # マージはファイルが残っていれば review-merge で再実行できるため、その成否をgateにしない。
    # 不揃い(exit 3)のときは未出力のAIタブを手で確認できるよう残す
    if (( wait_status == 0 )); then
        local -a tab_ids=()
        local spec tab_id
        for spec in "${specs[@]}"; do
            tab_id="${spec#*=}"
            [[ "${tab_id}" != "${spec}" && -n "${tab_id}" ]] && tab_ids+=("${tab_id}")
        done
        _review_close_ai_tabs "${tab_ids[@]}"
    fi

    local finalize_status=0
    _review_handle_wait_status "${wait_status}" "${run_dir}" "${specs[@]}" && _review_finalize "${run_dir}" || finalize_status=$?
    _review_hint_temp_worktree "${run_dir}"
    return "${finalize_status}"
}

# 一時worktreeが残ったままレポートサーバーも動いていない（=明示終了が来ない）ときだけ、
# 手動で削除するコマンドを案内する。自動削除はサーバーの明示終了（終了ボタン/Ctrl-C）限定
_review_hint_temp_worktree() {
    local run_dir="$1"
    [[ -f "${run_dir}/temp_worktree" && ! -f "${run_dir}/.server.json" ]] || return 0
    echo "レビュー用の一時worktreeが残っています。不要なら削除: review-cleanup ${run_dir}"
}

# レビュー用に開いたAIタブ（herdr）を確認なしで閉じる。tmux未対応（no-op）
# 呼び出し元が対象AIの成果物ファイル出揃いを確認済みのため、マージは review-merge <run_dir> で
# 後から再実行できる。よって会話ログ以外は失われない前提で即クローズする
# 引数: tab_id...（liveness検知用に控えていたもの。空要素は無視する）
_review_close_ai_tabs() {
    if [[ "$(_ai_multiplexer_kind)" != "herdr" ]]; then
        return 0
    fi

    local self_tab_id
    self_tab_id=$(_ai_herdr_current_tab_id)

    local -a candidates=()
    local tab_id
    for tab_id in "$@"; do
        [[ -z "${tab_id}" ]] && continue
        # orchestratorタブ（自タブ）は誤爆防止のため候補から除外する
        [[ -n "${self_tab_id}" && "${tab_id}" == "${self_tab_id}" ]] && continue
        herdr tab get "${tab_id}" >/dev/null 2>&1 && candidates+=("${tab_id}")
    done

    if (( ${#candidates[@]} == 0 )); then
        echo "レビュー用のAIタブは既にすべて閉じられています。"
        return 0
    fi

    # 無言でタブが消えると原因が追えないため、クローズ前に理由を1行残す
    echo "レビュー用のAIタブ（${#candidates[@]}件）を閉じます。（会話ログは失われますが、claude.md/gemini.md/codex.md は保存済みでマージは後から再実行できます）"

    for tab_id in "${candidates[@]}"; do
        herdr tab close "${tab_id}" >/dev/null 2>&1 || echo "herdr tab closeに失敗しました (tab_id=${tab_id})" >&2
    done
}

# 3AIをそれぞれ新規ウィンドウで起動する（tmux）
# 引数: run_dir claude_fn gemini_fn codex_fn review_args...
_review_launch_tmux() {
    local run_dir="$1" claude_fn="$2" gemini_fn="$3" codex_fn="$4"
    shift 4
    local -a review_args=("$@")

    local review_name claude_command gemini_command codex_command
    review_name=$(_review_window_name)
    claude_command=$(_ai_review_env_tmux_command "${run_dir}/claude.md" "${claude_fn}" "${review_args[@]}") || return 1
    gemini_command=$(_ai_review_env_tmux_command "${run_dir}/gemini.md" "${gemini_fn}" "${review_args[@]}") || return 1
    codex_command=$(_ai_review_env_tmux_command "${run_dir}/codex.md" "${codex_fn}" "${review_args[@]}") || return 1

    # ウォッチャーをカレントウィンドウで動かすため、3AIとも -d（非フォーカス）で起動する
    tmux new-window -d -n "${review_name}" "zsh -ic ${(q)claude_command}" || return 1
    tmux new-window -d -n "${review_name}" "zsh -ic ${(q)gemini_command}" || return 1
    tmux new-window -d -n "${review_name}" "zsh -ic ${(q)codex_command}" || return 1

    # カレントウィンドウは共有実装で🔍を付与（_review_window_name が git 名へ改名済み）
    _ai_ensure_window_name_helper
    update_tmux_window_name "${EMOJI_STATUS_REVIEW}"
}

# AI_REVIEW_ORCHESTRATOR=codex selects Codex; unset or empty selects Claude.
_review_merge_launcher() {
    case "${AI_REVIEW_ORCHESTRATOR:-claude}" in
        claude) print -r -- cl-review-merge ;;
        codex) print -r -- cx-review-merge ;;
        *) echo "Invalid AI_REVIEW_ORCHESTRATOR: ${AI_REVIEW_ORCHESTRATOR}" >&2; return 1 ;;
    esac
}

_review_merge_selected() {
    local launcher
    launcher=$(_review_merge_launcher) || return 1
    "${launcher}" "$@"
}

# self-reviewのrun_dirには起動時のPR headRefOidを入れた self_fix と、種類を入れた self_variant を置く。
# self_fix は3AIの指摘を検証・修正する対話セッション（pr-self-review --from-run）へ最終段を切り替える目印で、
# 通常のreviewはこれが無いためreview-mergeへ進む。ファイルで渡すのは watch_specs と同様、
# pane run送信の欠落でrun_dirや種別が壊れないようにするため
_review_finalize() {
    local run_dir="$1"
    if [[ -f "${run_dir}/self_fix" ]]; then
        local launcher
        launcher=$(_review_merge_launcher) || return 1
        case "${launcher}" in
            cl-review-merge) cl-self-review --from-run "${run_dir}" ;;
            cx-review-merge) cx-self-review --from-run "${run_dir}" ;;
        esac
    else
        _review_merge_selected "${run_dir}"
    fi
}

# 対象PRの作者がgh認証ユーザー本人ならself-review系、他人ならそのまま元の関数名を返す（stdout）。
# self-reviewはAIがコード修正まで行うため、判定できない場合（gh失敗・空応答）は
# 勝手に決めずユーザーへ確認する。confirmはプロンプトをstdoutへ出すため>&2へ逃がし、
# stdoutは関数名のみにする（呼び出し側がコマンド置換で受ける）
# 引数: worktree_path, pr_number, 元関数名(review/review-mx/review-subagents)
_review_resolve_self_variant() {
    local worktree_path="$1" pr_number="$2" func_name="$3"
    local self_func="self-${func_name}"

    local pr_author me
    pr_author=$(builtin cd -q "$worktree_path" 2>/dev/null && gh pr view "$pr_number" --json author --jq .author.login 2>/dev/null)
    me=$(builtin cd -q "$worktree_path" 2>/dev/null && gh api user --jq .login 2>/dev/null)

    if [[ -z "$pr_author" || -z "$me" ]]; then
        echo "PR作者またはログインユーザーを判定できません" >&2
        if confirm "${self_func} で起動しますか？（No なら ${func_name}）" --no-cancel-msg >&2; then
            print -r -- "$self_func"
        else
            print -r -- "$func_name"
        fi
        return 0
    fi

    if [[ "$pr_author" == "$me" ]]; then
        echo "自分のPRのため ${self_func} で起動します" >&2
        print -r -- "$self_func"
    else
        print -r -- "$func_name"
    fi
}

# 同じコミットのセルフレビューが完了済みなら、前回の種類と日時を示して続行するか確認する。
# 中止は正常操作なので、popupがエラー待ちにならない $EXIT_CODE_SIGINT を返す
# 引数: 対象ディレクトリ, pr_number, headRefOid
_review_confirm_repeat() {
    local target_dir="$1" pr_number="$2" head_oid="$3"

    local records
    records=$(
        builtin cd -q "${target_dir}" 2>/dev/null &&
            bash "$HOME/.config/ai-pr/bin/ai_review_run_dir.sh" --self-reviewed "${pr_number}" "${head_oid}"
    )
    # 記録の1列目はSHA。一致しない出力は記録とみなさない
    [[ "${records}" == "${head_oid}"$'\t'* ]] || return 0

    echo "PR #${pr_number} のコミット ${head_oid[1,7]} はセルフレビュー済みです:" >&2
    local sha kind reviewed_at
    while IFS=$'\t' read -r sha kind reviewed_at; do
        echo "  ${kind} (${reviewed_at})" >&2
    done <<< "${records}"
    confirm "同じコミットを再レビューしますか？" --no-cancel-msg || return $EXIT_CODE_SIGINT
}

# レビューの共通フロー: ランディレクトリ作成 → AI起動 → 完了待ち → review-merge
# herdrではレビューごとに専用workspace(review-<ディレクトリ名>)を作り、完了待ち以降を
# その初期タブ=orchestratorタブ(_review_watch)へ委譲して即return、
# tmuxでは従来どおりカレントウィンドウで完了待ちする
# 環境変数 AI_REVIEW_CWD が設定されていれば、herdr経路のworkspace/タブ/ラベルは
# $PWD ではなくそのパスを基準にする（worktreeピッカー経由のfreviewが使う）
# AI_REVIEW_REPEAT_CONFIRMED=1 は、同一コミットの再レビュー確認を呼び出し元で済ませた印
# 引数: variant(review/review-subagents。workspaceラベルの前置に使う) claude_fn gemini_fn codex_fn [--no-merge] [pr] [prompt...]
_review_run() {
    setopt localoptions extendedglob
    local variant="$1" claude_fn="$2" gemini_fn="$3" codex_fn="$4"
    shift 4

    _review_merge_launcher >/dev/null || return 1

    local -a review_providers=(claude gemini codex) raw_providers
    local provider
    if (( ${+AI_REVIEW_PROVIDERS} )); then
        review_providers=()
        raw_providers=("${(@s:,:)AI_REVIEW_PROVIDERS}")
        for provider in "${raw_providers[@]}"; do
            provider="${provider##[[:space:]]#}"
            provider="${provider%%[[:space:]]#}"
            case "${provider}" in
                claude|gemini|codex) ;;
                *) echo "Invalid AI_REVIEW_PROVIDERS: ${AI_REVIEW_PROVIDERS}" >&2; return 1 ;;
            esac
            (( ${review_providers[(Ie)${provider}]} )) || review_providers+=("${provider}")
        done
    fi

    local no_merge=0
    if [[ "${1:-}" == "--no-merge" ]]; then
        no_merge=1
        shift
    fi

    local pr_number review_prompt
    _ai_pr_review_resolve_args pr_number review_prompt "$@" || return 1

    # 自分のPRならself-review系として扱う（review*とself-review*はAI関数が同一でvariantのみ異なる）
    case "${variant}" in
        review|review-mx|review-subagents)
            variant=$(_review_resolve_self_variant "${AI_REVIEW_CWD:-${PWD}}" "${pr_number}" "${variant}") || return 1
            ;;
    esac

    local -a review_args=("${pr_number}")
    [[ -n "${review_prompt}" ]] && review_args+=("${review_prompt}")

    # self-review系は修正段で「レビュー後にPR headが動いていない」ことを照合するため、
    # 起動時点のheadRefOidを記録する。取得できなければAIを起動する前に失敗させる。
    # 再レビューの確認で中止したときにrun_dirやlatestを変えないよう、run_dir作成より前に行う
    local head_oid=""
    if (( ! no_merge )) && [[ "${variant}" == self-review* ]]; then
        head_oid=$(
            builtin cd -q "${AI_REVIEW_CWD:-${PWD}}" 2>/dev/null &&
                gh pr view "${pr_number}" --json headRefOid --jq .headRefOid
        ) && [[ -n "${head_oid}" ]] || {
            echo "PRのheadRefOidを取得できません: ${pr_number}" >&2
            return 1
        }
        if [[ "${AI_REVIEW_REPEAT_CONFIRMED:-}" != 1 ]]; then
            _review_confirm_repeat "${AI_REVIEW_CWD:-${PWD}}" "${pr_number}" "${head_oid}" || return $?
        fi
    fi

    # run_dirのslug(owner__repo)はgit remoteから決まるため、レビュー対象ディレクトリ
    # （worktreeピッカー経由ならAI_REVIEW_CWD）側で解決する。呼び出し元シェルの$PWD基準だと
    # 別リポジトリのslugでrun_dirが作られ、同番PRのラン保持(prune)や--latest解決が混線する
    local run_dir
    run_dir=$(
        builtin cd -q "${AI_REVIEW_CWD:-${PWD}}" 2>/dev/null || {
            echo "レビュー対象ディレクトリへ移動できません: ${AI_REVIEW_CWD:-${PWD}}" >&2
            exit 1
        }
        bash "$HOME/.config/ai-pr/bin/ai_review_run_dir.sh" "${pr_number}"
    ) || return 1

    if [[ -n "${head_oid}" ]]; then
        print -r -- "${head_oid}" > "${run_dir}/self_fix" || return 1
        print -r -- "${variant}" > "${run_dir}/self_variant" || return 1
    fi

    # freviewが作った一時worktreeは、レポートサーバーの明示終了時に削除できるようrun_dirへ記録する
    # （1行目=path, 2行目=このフローで新規作成したブランチ名。既存ブランチなら空行）。
    # self_fix/watch_specsと同様、サーバーは別プロセスのため環境変数ではなくファイルで渡す
    if [[ -n "${AI_REVIEW_TEMP_WORKTREE:-}" ]]; then
        print -r -- "${AI_REVIEW_TEMP_WORKTREE}"$'\n'"${AI_REVIEW_TEMP_BRANCH:-}" > "${run_dir}/temp_worktree" || return 1
    fi

    case "$(_ai_multiplexer_kind)" in
        herdr)
            # 完了待ち〜マージはreview workspaceのorchestratorタブへ委譲し、呼び出し元タブは即解放する
            local create_watcher=1
            (( no_merge )) && create_watcher=0
            _review_launch_herdr "${create_watcher}" "${variant}" \
                "${run_dir}" "${claude_fn}" "${gemini_fn}" "${codex_fn}" "${review_args[@]}" || return 1
            if (( no_merge )); then
                echo "レビューを起動しました（自動マージなし）: ${run_dir}"
            else
                echo "レビューを起動しました。完了待ち〜マージは ${variant}-${${AI_REVIEW_CWD:-${PWD}}:t} スペースの🔍orchestratorタブで実行します: ${run_dir}"
            fi
            return 0
            ;;
        tmux)
            _review_launch_tmux "${run_dir}" "${claude_fn}" "${gemini_fn}" "${codex_fn}" "${review_args[@]}" || return 1
            ;;
        *)
            echo "tmuxまたはHerdr内で実行してください" >&2
            return 1
            ;;
    esac

    if (( no_merge )); then
        echo "レビューを起動しました（自動マージなし）: ${run_dir}"
        return 0
    fi

    local wait_status=0
    bash "$HOME/.config/ai-pr/bin/ai_review_wait.sh" "${run_dir}" claude.md gemini.md codex.md || wait_status=$?
    _review_handle_wait_status "${wait_status}" "${run_dir}" claude.md gemini.md codex.md || return $?
    _review_finalize "${run_dir}"
}

# 完了待ちの結果からマージ可否を決める。return 0=マージ続行
# exit 3(閉鎖ありで解決)は自動マージせず、揃った分でのマージ可否をユーザーに確認する
_review_handle_wait_status() {
    local wait_status="$1" run_dir="$2"
    shift 2
    local -a specs=("$@")
    (( ${#specs[@]} )) || specs=(claude.md gemini.md codex.md)
    case "${wait_status}" in
        0) return 0 ;;
        3)
            local -a arrived=()
            local f spec
            for spec in "${specs[@]}"; do
                f="${spec%%=*}"
                [[ -s "${run_dir}/${f}" ]] && arrived+=("${f}")
            done
            if (( ${#arrived[@]} == 0 )); then
                echo "レビュー結果ファイルが1件もありません（全AIタブが出力前に閉じられました）: ${run_dir}" >&2
                return 1
            fi
            local arrived_names="${(j:, :)${(@)arrived%.md}}"
            if confirm "揃った ${#arrived[@]}/${#specs[@]} 件（${arrived_names}）のみでマージしますか？" --no-cancel-msg; then
                return 0
            fi
            echo "マージを保留しました。揃った分でマージするには review-merge を実行してください: ${run_dir}"
            return 1
            ;;
        *) return "${wait_status}" ;;
    esac
}

# 3AIでレビューした後、orchestratorが明らかに直してよい指摘を修正する（_review_finalize参照）
self-review() {
    _review_run self-review cl-pr-review gm-pr-review cx-pr-review "$@"
}

self-review-subagents() {
    _review_run self-review-subagents cl-pr-review-subagents gm-pr-review-subagent cx-pr-review-subagent "$@"
}

self-review-mx() {
    _review_run self-review-mx clmx-pr-review gmmx-pr-review cxmx-pr-review "$@"
}

review() {
    _review_run review cl-pr-review gm-pr-review cx-pr-review "$@"
}

review-mx() {
    _review_run review-mx clmx-pr-review gmmx-pr-review cxmx-pr-review "$@"
}

review-subagents() {
    _review_run review-subagents cl-pr-review-subagents gm-pr-review-subagent cx-pr-review-subagent "$@"
}

# 引数(PR参照 or 現ブランチ)から最新ランディレクトリを解決する（review-merge/review-report共用）
# 呼び出し元localへ run_dir_var 経由で代入する
_ai_pr_review_resolve_latest_run_dir() {
    local run_dir_var="$1"
    shift

    local pr_number
    if [[ $# -gt 0 ]] && _ai_pr_review_arg_is_pr_ref "$1"; then
        pr_number="${1#\#}"
        shift
    else
        pr_number=$(gh pr view --json number --jq .number) || {
            echo "現在のブランチに対応するPRが見つかりません。" >&2
            return 1
        }
    fi

    # 呼び出し元が run_dir というlocalを持つため、同名にすると動的スコープで呼び出し元側が
    # 隠され、代入がこの関数のlocalに吸われて呼び出し元に伝わらない
    local resolved_run_dir
    resolved_run_dir=$(bash "$HOME/.config/ai-pr/bin/ai_review_run_dir.sh" --latest "${pr_number}") || return 1
    _ai_pr_review_assign "${run_dir_var}" "${resolved_run_dir}"
}

# 手動マージ（救済用）: 最新ランディレクトリを解決して review-merge スキルを起動する
review-merge() {
    _review_merge_launcher >/dev/null || return 1
    local run_dir
    _ai_pr_review_resolve_latest_run_dir run_dir "$@" || return 1
    _review_merge_selected "${run_dir}"
}

_review_report_open() {
    local run_dir="${1:A}" port="${2:-}" no_open="${3:-}"
    local script="${SET:-$HOME/Desktop/repository/SettingFiles}/shell/common/pr/serve_review_report.py"
    local -a port_args
    [[ -n "$port" ]] && port_args=(--port "$port")
    local info url tab_id report_pane_id report_tab_id attempt poll
    info=$(python3 "$script" --probe "$run_dir" 2>/dev/null)
    if [[ -n "$info" && -n "$port" && "$(print -r -- "$info" | jq -r '.url' | sed -E 's|.*:([0-9]+)/.*|\1|')" != "$port" ]]; then
        echo "既存サーバーは指定ポートで稼働していません: $run_dir" >&2
        return 1
    fi
    if [[ -z "$info" && "${HERDR_ENV:-}" == 1 ]]; then
        _herdr_create_tab "${HERDR_WORKSPACE_ID:-}" "$run_dir" "review-report" report_pane_id report_tab_id 0 \
            "AI_REVIEW_REPORT_RUN_DIR=$run_dir" "AI_REVIEW_REPORT_PORT=$port" "AI_REVIEW_REPORT_SCRIPT=$script" || {
                [[ -n "$report_tab_id" ]] && herdr tab close "$report_tab_id" >/dev/null
                return 1
            }
        for (( attempt = 1; attempt <= 3; attempt++ )); do
            (( attempt > 1 )) && herdr pane send-keys "$report_pane_id" ctrl+u >/dev/null 2>&1
            herdr pane run "$report_pane_id" 'exec python3 "$AI_REVIEW_REPORT_SCRIPT" "$AI_REVIEW_REPORT_RUN_DIR" ${AI_REVIEW_REPORT_PORT:+--port} ${AI_REVIEW_REPORT_PORT:+$AI_REVIEW_REPORT_PORT}' >/dev/null || break
            for (( poll = 1; poll <= 10; poll++ )); do
                info=$(python3 "$script" --probe "$run_dir" "${port_args[@]}" 2>/dev/null)
                [[ -n "$info" && "$(print -r -- "$info" | jq -r '.tab_id')" == "$report_tab_id" ]] && break 2
                sleep 0.5
            done
        done
        if [[ -z "$info" || "$(print -r -- "$info" | jq -r '.tab_id')" != "$report_tab_id" ]]; then
            herdr tab close "$report_tab_id" >/dev/null
            echo "レポートサーバーの起動を確認できません: $run_dir" >&2
            return 1
        fi
    elif [[ -z "$info" ]]; then
        nohup python3 "$script" "$run_dir" "${port_args[@]}" >/dev/null 2>&1 &
        for (( attempt = 1; attempt <= 30; attempt++ )); do
            info=$(python3 "$script" --probe "$run_dir" "${port_args[@]}" 2>/dev/null)
            [[ -n "$info" ]] && break
            sleep 0.5
        done
    fi
    [[ -n "$info" ]] || { echo "レポートサーバーを確認できません: $run_dir" >&2; return 1; }
    url=$(print -r -- "$info" | jq -r '.url')
    tab_id=$(print -r -- "$info" | jq -r '.tab_id // empty')
    curl -fsS "$url" >/dev/null || {
        [[ -n "$report_tab_id" ]] && herdr tab close "$report_tab_id" >/dev/null
        return 1
    }
    [[ "$no_open" == --no-open ]] || open -a 'Google Chrome' "$url"
    if [[ "${HERDR_ENV:-}" == 1 ]]; then
        if [[ -n "$tab_id" ]]; then
            echo "レビュー終了: タブ $tab_id で Ctrl-C"
        else
            echo "既存サーバーには専用タブがありません。削除するには review-cleanup ${(q)run_dir}"
        fi
    fi
    echo "$url"
}

# 後日レビュー結果を見返す/判断を再開する: 最新ランディレクトリのreport.htmlを
# サーバー経由で開く（同じrun_dirへの既存サーバーがあれば再利用し、Finderダイアログに落ちる
# file://直開きを避ける）
review-report() {
    local run_dir pr_ref='' port=''
    while (( $# )); do
        case "$1" in
            --port)
                if (( $# < 2 )) || [[ ! "$2" =~ '^[0-9]+$' ]] || (( 10#$2 < 1 || 10#$2 > 65535 )); then
                    echo "--portには1〜65535の整数を指定してください。" >&2
                    return 1
                fi
                port="$2"; shift 2 ;;
            *)
                if [[ -n "$pr_ref" ]] || ! _ai_pr_review_arg_is_pr_ref "$1"; then
                    echo "不正な引数: $1" >&2
                    return 1
                fi
                pr_ref="$1"; shift ;;
        esac
    done
    _ai_pr_review_resolve_latest_run_dir run_dir ${pr_ref:+"$pr_ref"} || return 1

    if [[ ! -f "${run_dir}/report.html" ]]; then
        echo "report.htmlが見つかりません（review-merge未実行）: ${run_dir}" >&2
        return 1
    fi

    _review_report_open "$run_dir" "$port"
}

# レビュー用の一時worktreeを手動で削除する（レポート終了時と同じ安全確認:
# 未コミット変更・未pushコミットがあれば残す）。run_dir省略時は最新ラン（PR番号指定可）
review-cleanup() {
    local run_dir
    if [[ $# -gt 0 && -d "$1" ]]; then
        run_dir="$1"
    else
        _ai_pr_review_resolve_latest_run_dir run_dir "$@" || return 1
    fi
    bash "$HOME/.config/ai-pr/bin/ai_review_cleanup_worktree.sh" "${run_dir}"
}

# 後日設定監査の結果を見返す/判断を再開する: 最新ランディレクトリのreport.htmlを
# サーバー経由で開く（review-reportと同じ理由でfile://直開きを避ける）
audit-report() {
    local platform="${1:-claude}" run_dir
    run_dir=$(bash "$HOME/.config/ai-pr/bin/ai_audit_run_dir.sh" --latest "$platform") || return 1

    if [[ ! -f "${run_dir}/report.html" ]]; then
        echo "report.htmlが見つかりません（config-audit未実行）: ${run_dir}" >&2
        return 1
    fi

    nohup python3 "$HOME/.config/ai-pr/bin/serve_review_report.py" --open "${run_dir}" >/dev/null 2>&1 &
    echo "監査結果を開いています: ${run_dir}"
}

# Claude / Codex / Gemini の会話履歴を本文で横断検索し、選んだセッションを元のプロジェクトで resume する
_ais_script() {
    print -r -- "${SET:-$HOME/Desktop/repository/SettingFiles}/shell/common/ai_session_search.py"
}

# Gemini の --resume は UUID ではなく index を取るため、cwd の --list-sessions から UUID に対応する index を引く
_ais_gemini_index() {
    local cwd="$1" session_id="$2" listing line
    listing=$(builtin cd -q "$cwd" 2>/dev/null && gm --list-sessions 2>/dev/null) || return 1
    for line in ${(f)listing}; do
        if [[ "$line" =~ '^[[:space:]]*([0-9]+)\. .*\[([^]]+)\][[:space:]]*$' && "${match[2]}" == "$session_id" ]]; then
            print -r -- "${match[1]}"
            return 0
        fi
    done
    return 1
}

# resume はセッションを作ったプロジェクトで起動する必要があるため、サブシェルで cwd へ移って実行する
_ais_resume() {
    local agent="$1" session_id="$2" cwd="$3" gemini_index
    if [[ -z "$cwd" || ! -d "$cwd" ]]; then
        echo "ais: 作業ディレクトリが見つかりません: ${cwd:-<不明>}" >&2
        return 1
    fi
    case "$agent" in
        claude)
            ( builtin cd -q "$cwd" && cl --resume "$session_id" )
            ;;
        codex)
            ( builtin cd -q "$cwd" && cx resume "$session_id" )
            ;;
        gemini)
            gemini_index=$(_ais_gemini_index "$cwd" "$session_id") || {
                echo "ais: Gemini の --list-sessions に見つからず resume できません: $session_id" >&2
                return 1
            }
            ( builtin cd -q "$cwd" && gm --resume "$gemini_index" )
            ;;
        *)
            echo "ais: 未知のエージェント: $agent" >&2
            return 1
            ;;
    esac
}

_ais_herdr_workspace() {
    local root="$1" pane_json rows workspace_id pane_cwd pane_root focused_workspace
    local -a fields workspaces
    local i

    pane_json=$(herdr pane list) || return 1
    rows=$(jq -sj '
        if length == 1 then .[0].result.panes else error("invalid pane response") end
        | if type == "array" then .[] else error("invalid pane list") end
        | if (.workspace_id | type == "string" and length > 0)
             and (.cwd | type == "string" or type == "null")
          then .workspace_id, "\u0000", (.cwd // ""), "\u0000", (.focused == true), "\u0000"
          else error("invalid pane") end
    ' <<< "$pane_json") || return 1
    fields=("${(@0)rows}")
    for (( i = 1; i + 2 <= ${#fields}; i += 3 )); do
        workspace_id="${fields[i]}"
        pane_cwd="${fields[i+1]}"
        [[ "${fields[i+2]}" == true ]] && focused_workspace="$workspace_id"
        [[ -n "$pane_cwd" ]] || continue
        pane_root=$(git -C "$pane_cwd" rev-parse --show-toplevel 2>/dev/null) || continue
        [[ "${pane_root:A}" == "$root" ]] && workspaces+=("$workspace_id")
    done
    workspaces=("${(@u)workspaces}")
    if (( ${#workspaces} > 1 )); then
        for workspace_id in "${workspaces[@]}"; do
            if [[ "$workspace_id" == "$focused_workspace" ]]; then
                print -r -- "$workspace_id"
                return 0
            fi
        done
        echo "ais: 対象 worktree の Herdr space が複数あります: $root" >&2
        return 1
    fi
    print -r -- "${workspaces[1]:-}"
}

_ais_resume_from_tab() {
    local marker="${AIS_RESUME_MARKER:-}" agent="${AIS_RESUME_AGENT:-}"
    local session_id="${AIS_RESUME_SESSION_ID:-}" cwd="${AIS_RESUME_CWD:-}"
    [[ -n "$marker" && -n "$agent" && -n "$session_id" && -n "$cwd" ]] || return 1
    # 起動確認の再送が届いても、同じタブで二重に resume しない。
    unset AIS_RESUME_MARKER AIS_RESUME_AGENT AIS_RESUME_SESSION_ID AIS_RESUME_CWD
    ( setopt noclobber; : > "$marker" ) || return 1
    _ais_resume "$agent" "$session_id" "$cwd"
}

_ais_resume_selected() {
    local agent="$1" session_id="$2" cwd="$3" root
    if [[ "$(_ai_multiplexer_kind)" != herdr || ! -d "$cwd" ||
          "$agent" != (claude|codex|gemini) ]] ||
       ! root=$(git -C "$cwd" rev-parse --show-toplevel 2>/dev/null); then
        _ais_resume "$agent" "$session_id" "$cwd"
        return $?
    fi
    if [[ -z "$session_id" ]]; then
        echo "ais: セッション ID が見つかりません" >&2
        return 1
    fi

    local workspace_id created_json created_pane_id launch_dir marker
    workspace_id=$(_ais_herdr_workspace "${root:A}") || {
        echo "ais: 対象の Herdr space を特定できませんでした" >&2
        return 1
    }
    launch_dir=$(mktemp -d "${TMPDIR:-/tmp}/ais-resume.XXXXXXXX") || return 1
    marker="$launch_dir/started"
    local -a resume_env=(
        "AIS_RESUME_AGENT=$agent" "AIS_RESUME_SESSION_ID=$session_id"
        "AIS_RESUME_CWD=$cwd" "AIS_RESUME_MARKER=$marker"
    )
    {
        if [[ -n "$workspace_id" ]]; then
            _herdr_create_tab "$workspace_id" "$cwd" "$agent" created_pane_id "" 1 \
                "${resume_env[@]}" || return 1
        else
            created_json=$(herdr workspace create --label "${root:t}" --cwd "$cwd" --focus \
                --env "${resume_env[1]}" --env "${resume_env[2]}" \
                --env "${resume_env[3]}" --env "${resume_env[4]}") || return 1
            created_pane_id=$(jq -er '.result.root_pane.pane_id | strings | select(length > 0)' \
                <<< "$created_json") || return 1
            _herdr_wait_shell_ready "$created_pane_id" || return 1
        fi
        if ! _herdr_send_verified "$created_pane_id" "$marker" _ais_resume_from_tab &&
           [[ ! -f "$marker" ]]; then
            printf 'ais: resume の起動を確認できませんでした。新しいタブで実行してください: _ais_resume %q %q %q\n' \
                "$agent" "$session_id" "$cwd" >&2
            return 1
        fi
    } always {
        [[ ! -f "$marker" ]] || /bin/unlink "$marker"
        rmdir -- "$launch_dir"
    }
}

ais() {
    local script selected period='--days 7' period_seen=0 query arg
    local -a fields query_parts
    while (( $# )); do
        arg="$1"
        shift
        case "$arg" in
            --) query_parts+=("$@"); break ;;
            --days)
                if (( period_seen || ! $# )) || [[ ! "$1" =~ '^[0-9]+$' || "$1" != *[1-9]* ]]; then
                    echo 'ais: --days は正の整数を1回だけ指定してください' >&2
                    return 2
                fi
                period="--days $1"
                period_seen=1
                shift
                ;;
            --all)
                if (( period_seen )); then
                    echo 'ais: 期間オプションは1回だけ指定してください' >&2
                    return 2
                fi
                period='--all'
                period_seen=1
                ;;
            *) query_parts+=("$arg") ;;
        esac
    done
    if ! command -v fzf >/dev/null 2>&1; then
        echo "ais: fzf が見つかりません" >&2
        return 1
    fi
    script=$(_ais_script)
    query="${(j: :)query_parts}"
    selected=$(fzf --disabled --ansi --reverse \
        --delimiter=$'\t' --with-nth=5 --query="$query" --prompt='sessions> ' \
        --bind "start:reload:python3 ${(q)script} search $period -- {q} || true" \
        --bind "change:reload:python3 ${(q)script} search $period -- {q} || true" \
        --preview "python3 ${(q)script} preview {1} {4} {q}" \
        --preview-window 'right,35%,wrap' </dev/null)
    [[ -z "$selected" ]] && return 0
    fields=("${(@ps:\t:)selected}")
    _ais_resume_selected "${fields[1]}" "${fields[2]}" "${fields[3]}"
}
