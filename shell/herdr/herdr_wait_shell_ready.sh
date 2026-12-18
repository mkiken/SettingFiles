# source専用の共有関数（zsh/bash両対応）。呼び出し側の流儀に合わせexitは使わずreturnのみ。
#
# 新規Herdrペインの対話シェルが入力を受け付ける状態になるまで待つ。
# herdr tab create / pane split にコマンド起動引数は無く、投入は herdr pane run
# （テキスト+Enter送信のみ・待機機構なし）一択のため、ペイン作成直後にpane runすると
# 新規シェルの起動レースで送信を取りこぼす。
# 新規ペインはAIエージェント未検出のためagent_status=unknownのまま推移せず、
# wait agent-status --status idle は使えない。
# 罠が3つある（すべてライブ検証済み）:
# - zshrc初期化中に pane run で送った入力はバッファされず消えるため、
#   マーカーを1回送って長時間waitしても検出できない。
# - pane wait-output --source recent は入力エコー行を含むため、送信文字列そのままの
#   マーカーはエコーに誤マッチしてシェルready前に成功を返す。
# - pane wait-output --source recent は累積スナップショットを検索するため、
#   全attemptで同一マーカーを再送すると、一度マーカーの実行出力が載った後は
#   ペインの状態と無関係に即マッチする。zshrc初期化中にreadyと誤判定して本命
#   コマンドを送ると、行として確定していない過去の送信が行バッファに残っている
#   ところへ連結され、本命が `print -r -- <本命>` の引数として echo されるだけで
#   実行されない（freviewのcodexタブでレビューが始まらない不具合の主原因）。
# 対策: マーカーを分割文字列（head""tail）で送り（連結形は実行出力にしか
# 現れない）、attempt毎にユニークなマーカーを使い、短いタイムアウトで送信→waitを
# 繰り返して、実行されたマーカー出力の連結形を検出する。ready後に ctrl+u で
# 行バッファを空にし、本命コマンドが空の行に着地することを保証する。
#
# 採用しなかった対策（いずれもライブ実測で否定済み。再検討を避けるため記録する）:
# - pane wait-output --lines N での検索範囲の境界付け: --lines は末尾N行ではなく
#   固定高グリッドの上端からN行を切り出す。可視内容4行のペインで --lines 1..50 は
#   全てNOMATCH、100以上でMATCH。内容は下端にあるためNを小さくすると現在のattemptの
#   出力ごと切り落ちる。--lines 3 を入れた設計は正常ペインで attempts=12 ok=0 となり、
#   間欠的不具合が恒常的な起動失敗に悪化した。
# - pane process-info による非侵襲ポーリング: 新規ペインでは
#   foreground_process_group_id == shell_pid が1サンプル目から常に成立する
#   （zshrc実行中のシェルもフォアグラウンドはzsh自身）。待ちたい区間で常にreadyと答える。
# - 各attempt先頭での ctrl+u パージ: ZLE起動前の ctrl+u は無力。8回連打した直後に
#   本命を送っても TTY にエコーされるだけで実行されず消滅した。有効なのはZLE起動後
#   （=ready判定後）のみ。
_herdr_wait_shell_ready() {
    local pane_id="$1" herdr_bin="${HERDR_BIN_PATH:-herdr}"
    local timeout_ms="${2:-24000}"
    local attempt_timeout_ms=800
    local max_attempts=$(( (timeout_ms + attempt_timeout_ms - 1) / attempt_timeout_ms ))

    # マーカーはattempt毎にユニークにする（累積スナップショットへのstaleマッチ防止）
    local marker_prefix="__herdr_ready_$$_${RANDOM}"
    local marker_tail="_ok__"

    # stderrは捕捉して失敗報告に含める（herdr 0.7.5の `wait output`→`pane wait-output`
    # 改名時、全エラー破棄だとCLI非互換が「タイムアウト」として誤報告された）
    local attempt marker_head marker wait_error=""
    for (( attempt = 1; attempt <= max_attempts; attempt++ )); do
        marker_head="${marker_prefix}_${attempt}"
        marker="${marker_head}${marker_tail}"
        "$herdr_bin" pane run "${pane_id}" "print -r -- ${marker_head}\"\"${marker_tail}" || return 1
        if wait_error=$("$herdr_bin" pane wait-output "${pane_id}" --match "${marker}" --source recent --timeout "${attempt_timeout_ms}" 2>&1 >/dev/null); then
            # 本命コマンドが空の行に着地するよう行バッファをクリアする
            "$herdr_bin" pane send-keys "${pane_id}" ctrl+u || return 1
            return 0
        fi
    done

    echo "新規ペインのシェル起動待ちがタイムアウトしました (pane_id=${pane_id})" >&2
    [[ -n "${wait_error}" ]] && echo "herdr pane wait-output: ${wait_error}" >&2
    return 1
}

# コマンドをペインへ投入し、実際に実行されたことをマーカーファイルで確認する。
# herdr pane run のキーストローク送信は稀に末尾（Enter含む）が欠落し、コマンドが
# プロンプト行に残ったまま実行されないことがある（3AI CLI同時起動の高負荷時に頻発）。
# ペイン出力の文字列照合は履歴由来のautosuggestionゴーストや累積スナップショットへ
# 誤マッチするため使えない（herdr_wait_shell_ready.sh の記録を参照）が、
# run_dirはラン毎の新規ディレクトリなのでマーカーファイルはstale化せず確実に判定できる。
# 再送前に ctrl+u で行バッファをクリアし、前回の残骸との連結を避ける。
# 受信側はマーカーのtouchを最初の行為にし、既存なら二重起動しないこと（遅延着弾+再送の競合対策）
# 引数: pane_id marker_path command
_herdr_send_verified() {
    local pane_id="$1" herdr_bin="${HERDR_BIN_PATH:-herdr}"
    local marker="$2"
    local command="$3"
    # テストが待ち時間を潰せるよう環境変数で上書き可能にする（既定は本番値）
    local max_attempts="${AI_REVIEW_SEND_ATTEMPTS:-3}"
    local poll_count="${AI_REVIEW_POLL_COUNT:-10}"
    local poll_interval="${AI_REVIEW_POLL_INTERVAL:-0.5}"

    # zshのlocalはtypesetなのでループ内で再宣言すると現在値をstdoutへ吐く。ループ外で1回だけ宣言する
    local attempt poll
    for (( attempt = 1; attempt <= max_attempts; attempt++ )); do
        # 再送時は前回送信の残骸を消してから投入する（初回はwait_shell_readyがクリア済み）
        [[ -f "$marker" ]] && return 0
        if (( attempt > 1 )); then
            "$herdr_bin" pane send-keys "$pane_id" ctrl+u >/dev/null 2>&1 || true
        fi
        [[ -f "$marker" ]] && return 0
        "$herdr_bin" pane run "${pane_id}" "${command}" || {
            echo "herdr pane runに失敗しました (pane_id=${pane_id})" >&2
            return 1
        }
        for (( poll = 1; poll <= poll_count; poll++ )); do
            [[ -f "${marker}" ]] && return 0
            sleep "${poll_interval}"
        done
    done

    [[ -f "$marker" ]]
}

_herdr_stage_launch() {
    local launch_dir
    launch_dir=$(mktemp -d "${TMPDIR:-/tmp}/herdr-launch.XXXXXXXX") || return 1
    if ! printf '%s\n' "$1" >"$launch_dir/command"; then
        _herdr_cleanup_launch "$launch_dir"
        return 1
    fi
    printf '%s\n' "$launch_dir"
}

_herdr_cleanup_launch() {
    local launch_dir="$1"
    [[ -n "$launch_dir" ]] || return 0
    unlink "$launch_dir/command" 2>/dev/null || true
    unlink "$launch_dir/started" 2>/dev/null || true
    rmdir "$launch_dir"
}

_herdr_send_launch() {
    local pane_id="$1" launch_dir="$2" label="$3"
    _herdr_send_verified "$pane_id" "$launch_dir/started" _herdr_receive_launch >/dev/null && return 0
    # 受信側の rename と競合したときは、先にファイルを取った側が実行可否を決める。
    if ! unlink "$launch_dir/command" 2>/dev/null && [[ -f "$launch_dir/started" ]]; then
        return 0
    fi
    printf '%s: 起動コマンドの実行を確認できませんでした (pane_id=%s)\n' "$label" "$pane_id" >&2
    return 1
}
