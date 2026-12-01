#!/bin/bash

# AI CLI(Claude Code / Codex)のCtrl-Gで起動される$EDITORラッパー。
# Herdr内では現在ペインを右に分割してnvimを開き、編集終了まで待つため、
# 元ペインの会話履歴を見ながらプロンプトを編集できる。
# Herdr外・非TTY・分割失敗時は通常どおりnvimを直接起動する。
# 引数: nvimに渡すファイルパスなど

set -uo pipefail

script_dir="$(builtin cd -- "$(dirname "$(/bin/realpath "${BASH_SOURCE[0]}")")" && pwd)" || exit 1

if [[ -z "${HERDR_PANE_ID:-}" || ! -t 0 || ! -t 1 ]]; then
  exec nvim "$@"
fi

out=$(herdr pane split --pane "$HERDR_PANE_ID" --direction right --ratio 0.5 --cwd "$PWD" --focus 2>/dev/null) || exec nvim "$@"
new=$(jq -r '.result.pane.pane_id // empty' <<<"$out" 2>/dev/null)
[[ -n "$new" ]] || exec nvim "$@"

marker_dir=$(mktemp -d) || exit 1
trap 'trash "$marker_dir" >/dev/null 2>&1' EXIT

source "$script_dir/herdr_wait_shell_ready.sh"
if ! _herdr_wait_shell_ready "$new"; then
  herdr pane close "$new" >/dev/null 2>&1
  exit 1
fi

printf -v quoted_args '%q ' "$@"
printf -v quoted_marker '%q' "$marker_dir/status"
herdr pane run "$new" "nvim ${quoted_args}; echo \$? > ${quoted_marker}.tmp && mv ${quoted_marker}.tmp ${quoted_marker}; exit" || {
  herdr pane close "$new" >/dev/null 2>&1
  exit 1
}

# markerはnvim終了時に書かれる。ペインが手動で閉じられた場合も待機を抜ける。
while [[ ! -f "$marker_dir/status" ]]; do
  herdr pane get "$new" >/dev/null 2>&1 || exit 1
  sleep 0.2
done

herdr pane close "$new" >/dev/null 2>&1
exit "$(<"$marker_dir/status")"
