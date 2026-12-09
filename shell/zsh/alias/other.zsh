#!/bin/zsh
# Other aliases

EDIT_COMMAND='code'
export VISUAL='nvim'
if [[ "${HERDR_ENV:-}" == 1 && -x "$HOME/.herdr/scripts/herdr-compose-split.sh" ]]; then
  path+=("$HOME/.herdr/scripts")
  export VISUAL='herdr-compose-split.sh --native-editor'
  export EDITOR="$VISUAL"
fi

# General aliases
alias l='ls'
alias -g L='| no_notify less'
alias vi='nv'
alias -g nvim-orig='nvim -u NONE --noplugin'
alias -g nv='no_notify nvim'

# 事故死予防
alias cp='cp -i'
alias mv='mv -i'

alias pv='popd'

# noglob wrapper for both bash and zsh
ng() {
    if [ -n "$ZSH_VERSION" ]; then
        noglob "$@"
    else
        set -f
        "$@"
        local ret=$?
        set +f
        return $ret
    fi
}

# czg
alias c='no_notify git --no-pager diff --cached --name-status && echo && czg'
alias cc='c checkbox'

# ripgrep
alias -g rg='RIPGREP_CONFIG_PATH=${SET:-$HOME/Desktop/repository/SettingFiles/}configs/.ripgreprc rg'

# Vim runtime
VIMRUNTIME=$(nvim --clean --headless --cmd 'echo $VIMRUNTIME|q' 2>&1)
alias vless="no_notify ${VIMRUNTIME}/scripts/less.sh"

# tail with color
function tailf(){
  no_notify tail -f "${@}" | gsed -f "${SET}sedfiles/colorize_log.sed"
}

less() {
    no_notify command less "$@"
}

delta() {
    no_notify command delta "$@"
}

# jqで解析できる行はJSONとして出力し、そうでない行は素通し（1行ずつ処理・コンパクト）
alias -g J='| jq -Rr "fromjson? // ."'
# コンパクトバージョン
alias -g JC='| jq -Rrc "fromjson? // ."'

# zmv
alias zmv='noglob zmv -W'
alias zcp='zmv -C'

# vimdiff
alias vimdiff='nvim-orig -d'
alias vd='no_notify vimdiff'

# util
alias sz='dust -d 1 -Dr'

# tig/gitui/lazygit
alias t='no_notify lazygit'

# up command
function up() {
	if test $# -lt 1; then
	    echo $#
	  cd ../
		return 0
  fi
  tmp=''
  repeat "$1" tmp+='../'
  cd "$tmp" || exit
}

# chpwd出力を抑制しながらディレクトリを変更する関数（quiet cd）
function cdq() {
    _CDQ_QUIET=1
    builtin cd "$@" 2>/dev/null
    unset _CDQ_QUIET
}

# Path functions
function fullpath(){
  echo "${PWD}/${1}"
}

# gitのリポジトリルートからの相対パス
relpath() {
  file="${1}"
  if [[ -z "${file}" ]]; then
      echo "Usage: $0 <file>"
      return 1
  fi

  git_root=$(git rev-parse --show-toplevel 2>/dev/null)
  if [[ $? -ne 0 ]]; then
      echo "Error: Not in a Git repository." >&2
      return 1
  fi

  file_abs=$(realpath "${file}" 2>/dev/null)
  if [[ -z "${file_abs}" ]]; then
      echo "Error: File '${file}' not found." >&2
      return 1
  fi

  git_root="${git_root%/}"
  if [[ "${file_abs}" != "${git_root}"/* ]]; then
      echo "Error: File is not inside the Git repository." >&2
      return 1
  fi

  rel_path="${file_abs#"${git_root}"/}"
  echo "${rel_path}"
}

alias fp='fullpath'
alias rp='relpath'

# make new alias
alias reload='zcompile "${SET}shell/zsh/managed.zsh";source ~/.zshrc;echo "zshrc reloaded.";zcompile ~/.zprofile;source ~/.zprofile;echo "zprofile reloaded."'
alias rm_zwc='rm ~/*.zwc;rm ${SET}/shell/zsh/*.zwc;echo "zwc removed."'

# cd shortcuts
alias cdd='cd ~/Desktop'
alias cdrepo='cd ${REPO}'
alias cds='cd ${SET}'

# shortcut for setting files
alias zshrc_local='${EDIT_COMMAND} ~/.zshrc_local'
alias zshenv='${EDIT_COMMAND} ~/.zshenv'
alias zprofile='${EDIT_COMMAND} ~/.zprofile'
alias setting='${EDIT_COMMAND} ${SET}'
alias s='setting'
