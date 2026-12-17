#!/bin/bash

script_dir="$(builtin cd -- "$(dirname "${BASH_SOURCE[0]}")" && pwd)" || exit 1
source "${script_dir}/herdr_worktree_context.sh" || exit 1

if [[ "${1:-}" == "--prepare-review" ]]; then
    [[ $# -eq 2 && -n "$2" ]] || exit 2
    prepare_herdr_lazygit_review "$2"
    exit $?
fi

worktree_path="$(resolve_herdr_task_worktree_context)" || {
    echo "Herdr worktree context unavailable; lazygit was not started" >&2
    exit 1
}

builtin cd -- "$worktree_path" 2>/dev/null || {
    printf 'Cannot open lazygit in worktree: %s\n' "$worktree_path" >&2
    exit 1
}
export XDG_CONFIG_HOME="${HOME}/.config"
exec lazygit
