#!/bin/bash

# Edit the AI CLI’s own draft in a split. Other panes use a fresh compose buffer.

set -uo pipefail

herdr() { command "${HERDR_BIN_PATH:-herdr}" "$@"; }

script_path="$(/bin/realpath "${BASH_SOURCE[0]}")" || exit 1
script_dir="$(dirname "$script_path")"

# Both the key command and the editor inherit the same Herdr socket.
compose_request() {
  local socket_key temp_dir
  [[ "$1" =~ ^[A-Za-z0-9:_-]+$ && -n "${HERDR_SOCKET_PATH:-}" ]] || return 1
  socket_key=$(printf '%s' "$HERDR_SOCKET_PATH" | shasum -a 256) || return 1
  printf '%s/herdr-compose.%s.%s
' "$(getconf DARWIN_USER_TEMP_DIR)" "${socket_key%% *}" "$1"
}

if [[ "${1:-}" == "--open-draft" ]]; then
  request="${SETTINGFILES_COMPOSE_REQUEST:?}"
  mkdir "$request/started" 2>/dev/null || exit 0
  snapshot="$request/conversation"
  if [[ -s "$snapshot" ]]; then
    SETTINGFILES_COMPOSE_SNAPSHOT="$snapshot" nvim \
      -c 'execute "aboveleft new | terminal cat -- " . shellescape($SETTINGFILES_COMPOSE_SNAPSHOT)' \
      -c 'call jobwait([b:terminal_job_id], 3000) | normal! G' \
      -c 'wincmd p' \
      -c 'lua
        vim.api.nvim_create_autocmd("WinClosed", {
          pattern = tostring(vim.api.nvim_get_current_win()),
          once = true,
          callback = function()
            vim.schedule(function() vim.cmd("qall") end)
          end,
        })
      ' \
      -- "${SETTINGFILES_COMPOSE_DRAFT:?}"
  else
    nvim -- "${SETTINGFILES_COMPOSE_DRAFT:?}"
  fi
  editor_exit=$?
  printf '%s
' "$editor_exit" > "$request/result.tmp" && mv "$request/result.tmp" "$request/result"
  exit "$editor_exit"
fi

if [[ "${1:-}" == "--native-editor" ]]; then
  shift
  request=$(compose_request "${HERDR_PANE_ID:-}") || exec nvim "$@"
  mv "$request/pending" "$request/claimed" 2>/dev/null || exec nvim "$@"
  trap 'rm -f "$request"/{claimed,conversation,result,result.tmp}; rmdir "$request/started" "$request" 2>/dev/null || true' EXIT
  if [[ $# -ne 1 || ! -f "$1" ]] || ! read -r direction < "$request/claimed"; then
    echo "herdr compose: 下書きファイルまたは分割方向を受け取れませんでした" >&2
    exit 1
  fi

  if ! out=$(herdr pane split --pane "$HERDR_PANE_ID" --direction "$direction" --ratio 0.5 --focus \
    --env "SETTINGFILES_COMPOSE_REQUEST=$request" --env "SETTINGFILES_COMPOSE_DRAFT=$1" \
    --env "SETTINGFILES_COMPOSE_SCRIPT=$script_path") ||
    ! new=$(jq -er '.result.pane.pane_id' <<<"$out"); then
    echo "herdr compose: 編集ペインを作成できませんでした" >&2
    exit 1
  fi
  source "$script_dir/herdr_wait_shell_ready.sh"
  if _herdr_wait_shell_ready "$new"; then
    for attempt in 1 2 3; do
      herdr pane run "$new" 'exec "$SETTINGFILES_COMPOSE_SCRIPT" --open-draft' >/dev/null || break
      for (( poll=0; poll<20; poll++ )); do
        [[ -d "$request/started" ]] && break 2
        sleep 0.1
      done
      herdr pane send-keys "$new" ctrl+u >/dev/null || break
    done
  fi
  if [[ ! -d "$request/started" ]]; then
    echo "herdr compose: Neovim の起動を確認できませんでした" >&2
    exit 1
  fi
  while [[ ! -f "$request/result" ]]; do
    if ! herdr pane get "$new" >/dev/null 2>&1; then
      [[ -f "$request/result" ]] && break
      echo "herdr compose: 編集ペインが終了しました" >&2
      exit 1
    fi
    sleep 0.2
  done
  read -r editor_exit < "$request/result" || exit 1
  exit "$editor_exit"
fi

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

# A missing agent keeps the original compose flow. A failed lookup is an error.
pane=$(herdr pane get "$src") || exit 1
agent=$(jq -r '.result.pane.agent // empty' <<<"$pane") || exit 1
case "$agent" in
  codex|claude|gemini)
    request=$(compose_request "$src") || exit 1
    if ! (umask 077; mkdir "$request"); then
      echo "herdr compose: このペインの編集要求を開始できませんでした" >&2
      exit 1
    fi
    case "$agent" in
      claude)
        herdr pane read "$src" --source recent --lines 5000 --format ansi >"$request/conversation" ||
          rm -f "$request/conversation"
        ;;
    esac
    printf '%s
' "$direction" > "$request/pending"
    if herdr pane send-keys "$src" ctrl+g >/dev/null; then
      for (( poll=0; poll<50; poll++ )); do
        [[ ! -f "$request/pending" ]] && exit 0
        sleep 0.1
      done
    fi
    if mv "$request/pending" "$request/expired" 2>/dev/null; then
      rm -f "$request"/{expired,conversation}
      rmdir "$request"
      echo "herdr compose: 外部エディタの起動を確認できませんでした" >&2
      exit 1
    fi
    exit 0
    ;;
esac

source "$script_dir/herdr_wait_shell_ready.sh"
printf -v run_cmd '%q --edit %q; exit' "$script_path" "$src"
launch_dir=$(_herdr_stage_launch "$run_cmd") || exit 1
trap '_herdr_cleanup_launch "$launch_dir"' EXIT

out=$(herdr pane split --pane "$src" --direction "$direction" --ratio 0.5 --focus --env "SETTINGFILES_HERDR_LAUNCH=$launch_dir") || {
  echo "herdr compose: pane splitに失敗しました" >&2
  exit 1
}
new=$(jq -r '.result.pane.pane_id // empty' <<<"$out")
if [[ -z "$new" ]]; then
  echo "herdr compose: pane split結果からpane_idを取得できませんでした" >&2
  exit 1
fi

_herdr_wait_shell_ready "$new" || exit 1

_herdr_send_launch "$new" "$launch_dir" draft
