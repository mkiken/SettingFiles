#!/bin/bash

set -euo pipefail

fail() {
  printf 'AI conversation fork: %s\n' "$*" >&2
  exit 1
}

herdr_bin=${HERDR_BIN_PATH:?Missing Herdr executable path}
source_pane=${HERDR_ACTIVE_PANE_ID:?Missing active Herdr pane ID}
pane=$("$herdr_bin" pane get "$source_pane")

agent=$(jq -r '.result.pane.agent // empty' <<<"$pane")
case "$agent" in
  codex|claude) ;;
  *) fail 'Select a Codex or Claude Code pane.' ;;
esac

session_id=$(jq -er --arg agent "$agent" '
  .result.pane.agent_session
  | select(.agent == $agent and .source == ("herdr:" + $agent) and .kind == "id")
  | .value
  | select(type == "string" and test("^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$"))
' <<<"$pane") || fail 'No saved session ID is available yet.'

cwd=$(jq -er '.result.pane | .foreground_cwd // .cwd | select(type == "string")' <<<"$pane") ||
  fail 'Could not read the working directory.'
[[ "$cwd" == /* && -d "$cwd" ]] || fail 'The working directory is unavailable.'

workspace_id=$(jq -er '.result.pane.workspace_id | select(type == "string" and length > 0)' <<<"$pane") ||
  fail 'Could not read the workspace ID.'

case "$agent" in
  codex) args=(fork "$session_id") ;;
  claude) args=(--resume "$session_id" --fork-session) ;;
esac

script_path=$(/bin/realpath "${BASH_SOURCE[0]}")
source "${script_path%/*}/herdr_wait_shell_ready.sh"
printf -v command '%q ' command "$agent" "${args[@]}"
launch_dir=$(_herdr_stage_launch "$command")
trap '_herdr_cleanup_launch "$launch_dir"' EXIT

printf 'Starting %s fork in a new tab…\n' "$agent"
tab=$("$herdr_bin" tab create --workspace "$workspace_id" --cwd "$cwd" --focus \
  --env "SETTINGFILES_HERDR_LAUNCH=$launch_dir")
new_pane=$(jq -er '.result.root_pane.pane_id | select(type == "string" and length > 0)' <<<"$tab") ||
  fail 'Could not read the new pane ID.'

_herdr_wait_shell_ready "$new_pane" >/dev/null
_herdr_send_launch "$new_pane" "$launch_dir" 'AI conversation fork'
