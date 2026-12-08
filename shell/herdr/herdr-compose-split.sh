#!/bin/bash

# Herdrで現在ペインを分割してnvimを開き、:wq時に本文を元ペインの入力欄へ送る。
# config.tomlのprefix+e / prefix+shift+eから呼ばれる。AI CLI(Claude Code/Codex)はCtrl-Gの外部エディタ起動中に
# 自分の画面を消すため、会話を見ながら書くには元ペインを生かしたままにする必要がある。
# 本文はbracketed pasteで送るので改行では送信されず、Enterは送らない。
# 引数: [right|down](分割して編集ペインを起動) | --edit <送信先pane_id>(編集ペイン内で実行)

set -uo pipefail

script_path="$(/bin/realpath "${BASH_SOURCE[0]}")" || exit 1
script_dir="$(dirname "$script_path")"

if [[ "${1:-}" == "--edit" ]]; then
  src="${2:-}"
  if [[ -z "$src" ]]; then
    echo "herdr compose: --edit requires the target pane id" >&2
    exit 2
  fi

  tmp_base="$(mktemp "${TMPDIR:-/tmp}/herdr-compose.XXXXXX")" || exit 1
  draft="${tmp_base}.md"
  mv "$tmp_base" "$draft" || exit 1

  nvim "$draft"
  nvim_status=$?
  if (( nvim_status != 0 )); then
    rm -f "$draft"
    exit "$nvim_status"
  fi

  # $(<file)は末尾の改行を落とす
  body="$(<"$draft")"
  if [[ -z "${body//[[:space:]]/}" ]]; then
    rm -f "$draft"
    exit 0
  fi

  if herdr pane send-text "$src" $'\e[200~'"$body"$'\e[201~'; then
    rm -f "$draft"
    exit 0
  fi

  # 送信先が消えていても下書きを失わないよう残す
  echo "herdr compose: 送信に失敗しました。下書きは残してあります: $draft" >&2
  exit 1
fi

# keys.command環境ではHERDR_PANE_IDは使えず、発火元ペインはHERDR_ACTIVE_PANE_ID
src="${HERDR_ACTIVE_PANE_ID:-}"
if [[ -z "$src" ]]; then
  echo "herdr compose: HERDR_ACTIVE_PANE_ID is empty" >&2
  exit 2
fi

direction="${1:-right}"
if [[ "$direction" != "right" && "$direction" != "down" ]]; then
  echo "herdr compose: direction must be right or down" >&2
  exit 2
fi

out=$(herdr pane split --pane "$src" --direction "$direction" --ratio 0.5 --focus) || {
  echo "herdr compose: pane splitに失敗しました" >&2
  exit 1
}
new=$(jq -r '.result.pane.pane_id // empty' <<<"$out")
if [[ -z "$new" ]]; then
  echo "herdr compose: pane split結果からpane_idを取得できませんでした" >&2
  exit 1
fi

source "$script_dir/herdr_wait_shell_ready.sh"
_herdr_wait_shell_ready "$new" || exit 1

printf -v run_cmd '%q --edit %q; exit' "$script_path" "$src"
herdr pane run "$new" "$run_cmd"
