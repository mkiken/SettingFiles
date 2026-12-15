#!/bin/zsh

# gitブランチのプレビューコマンドを生成する共通関数
function _git_branch_preview_command() {
  echo "echo {} | sed -e 's/[*+]//' | awk '{print \$1}' \
    | xargs git log --color --graph --decorate --abbrev-commit \
      --format=format:'%C(blue)%h%C(reset) - %C(green)(%ar)%C(reset)%C(yellow)%d%C(reset)\n  %C(white)%s%C(reset) %C(dim white)- %an%C(reset)'"
}


alias fgmg='filter_git_command git merge --no-edit'
alias fgmgs='fgmg --squash'
alias fgpl='filter_git_command_fmt git pull origin'
alias fgps='filter_git_command_fmt git push origin'
alias fgbd='filter_git_command_local git branch -d'
alias fgbD='filter_git_command_local git branch -D'
alias fgb='br_org'
alias fgbd-remote='filter_git_command_remote git push --delete --no-verify origin'
alias fgrb='filter_git_command_fmt git pull --rebase origin'
alias fgl='filter_git_command git log'
alias fgln='fgl --name-status'
alias fglp='fgl -p'
alias fgd='filter_git_command git diff'
alias fgdn='fgd --name-status'
alias fgls='fgl --stat'

alias fgcf='gcf | filter'
alias fgmt='gmt "$(fgcf)"'
alias fgcfa='ga "$(fgcf)"'
alias fgcoo='gcoo "$(fgcf)"'
alias fgcot='gcot "$(fgcf)"'

# gitコミット一覧を取得する共通関数
# 引数: limit (デフォルト: 30), branch (オプショナル)
function _get_git_commits() {
  local limit=${1:-30}
  local branch=${2:-}

  # ブランチが指定されている場合はブランチの存在確認
  if [[ -n "$branch" ]]; then
    if ! git rev-parse --verify "$branch" >/dev/null 2>&1; then
      echo "エラー: ブランチ '$branch' が見つかりません" >&2
      return 1
    fi
    git log --pretty=format:"%C(yellow)%h%C(reset) %C(blue)%an%C(reset) %C(green)%ad%C(reset) %s" --date=short -"$limit" --color=always "$branch" 2>/dev/null
  else
    git log --pretty=format:"%C(yellow)%h%C(reset) %C(blue)%an%C(reset) %C(green)%ad%C(reset) %s" --date=short -"$limit" --color=always 2>/dev/null
  fi
}

# フィルター選択されたコミットからハッシュを抽出する共通関数
# 引数: selected_commit (フィルター結果の文字列)
function _extract_commit_hash() {
  local selected_commit="$1"
  if [[ -z "$selected_commit" ]]; then
    return 1
  fi
  echo "$selected_commit" | awk '{print $1}' | sed 's/\x1b\[[0-9;]*m//g'
}

# コミット選択UI全体の統合関数
# 引数1: header_message (フィルターのヘッダーメッセージ)
# 引数2: limit (コミット数の上限、デフォルト: 30)
# 引数3: branch (オプショナル: 特定のブランチのコミットを取得)
# 戻り値: 選択されたコミットハッシュ（標準出力）、キャンセル時は $EXIT_CODE_SIGINT で終了
function _select_commit_hash() {
  local header_message="$1"
  local limit="${2:-30}"
  local branch="${3:-}"

  # コミット取得と検証
  local commits
  commits=$(_get_git_commits "$limit" "$branch")
  if [[ $? -ne 0 ]] || [[ -z $commits ]]; then
    echo "コミットが見つかりませんでした" >&2
    return $EXIT_CODE_SIGINT
  fi

  # フィルターでコミット選択
  local selected_commit
  selected_commit=$(echo "$commits" | \
    filter \
      --ansi \
      --layout=reverse \
      --header "$header_message" \
      --prompt "commit> " \
      --preview 'git show --color=always {1}' \
      --preview-window=right:60%:wrap
  )

  # ユーザーキャンセル時の適切な終了処理
  if [[ -z $selected_commit ]]; then
    return $EXIT_CODE_SIGINT
  fi

  # 選択されたコミットハッシュを抽出
  local commit_hash
  commit_hash=$(_extract_commit_hash "$selected_commit")

  if [[ -z $commit_hash ]]; then
    echo "エラー: コミットハッシュの抽出に失敗しました" >&2
    return 1
  fi

  echo "$commit_hash"
}

function _fgbh(){
  local branches=$(git --no-pager reflog \
    | awk '$3 == "checkout:" && /moving from/ {print $8}' \
    | awk '!seen[$0]++' \
    | grep -Fx -f <(git branch --format='%(refname:short)') \
    | head -30)
  if [[ -z $branches ]]; then
    echo "最近移動したブランチが見つかりませんでした"
    return $EXIT_CODE_SIGINT
  fi
  echo "$branches" \
    | filter --preview "$(_git_branch_preview_command)"
}

# 直近移動したブランチ一覧からgit switchする
function fgbh(){
  local temp=`_fgbh | xargs echo`
  if [[ -n $temp ]]
  then
    save_history git switch $temp
  else
    return $EXIT_CODE_SIGINT
  fi
}

# git switch by branch filter
function fgsw(){
  local temp=`br_fmt | xargs echo`
  if [[ -z $temp ]]; then
    return $EXIT_CODE_SIGINT
  fi
  save_history git sw "$@" "$temp"
}

# git switch -c by branch filter
function fgswc(){
  local temp=`br_org | xargs echo`
  if [[ -z $temp ]]; then
    return $EXIT_CODE_SIGINT
  fi
  save_history gswc "$@" "$temp"
}

# Gitのブランチをfilter toolで扱えるように整形(remote文字列を削る)
function br_fmt(){
  br_org | sed -e 's/remotes\/origin\///'
}

# Gitのブランチをfilter toolで扱えるように整形
function br_org(){
  # 取り込まれたコミットのタイムスタンプを降順(-)でソート
  # ログをいい感じに表示 https://zenn.dev/yamo/articles/5c90852c9c64ab
  git branch -a --sort=-committerdate --color | grep -v "\->" \
    | filter --preview "$(_git_branch_preview_command)" \
    | xargs echo | _clean_git_branch_markers | awk '{print $1}'
}

# Gitのローカルブランチのみをfilter toolで扱えるように整形
function br_local(){
  # 取り込まれたコミットのタイムスタンプを降順(-)でソート
  git branch --sort=-committerdate --color | grep -v "\->" \
    | filter --preview "$(_git_branch_preview_command)" \
    | xargs echo | _clean_git_branch_markers | awk '{print $1}'
}

# Gitのブランチをfilter toolで扱えるように整形
function br_remote(){
  # 取り込まれたコミットのタイムスタンプを降順（-）でソート
  # ログをいい感じに表示 https://zenn.dev/yamo/articles/5c90852c9c64ab
  git branch -r --sort=-committerdate --color \
    | grep -v "\->" | sed -e 's/origin\///' \
    | filter --preview "$(_git_branch_preview_command)" \
    | xargs echo | _clean_git_branch_markers | awk '{print $1}'
}

# br_fmtのリモート対象版
function br_fmt_remote(){
  br_fmt | xargs echo | awk '{printf("%s%s\n", "remotes/origin/", $0)}'
}

# ブランチをfilter toolで絞ってgitコマンドを実行する
function filter_git_command(){
  local branch
  if branch=$(br_org); then
    save_history "$@" "$branch"
  else
    return $?
  fi
}

function filter_git_command_fmt(){
  local branch
  if branch=$(br_fmt); then
    save_history "$@" "$branch"
  else
    return $?
  fi
}

function filter_git_command_remote(){
  local branch
  if branch=$(br_remote); then
    save_history "$@" "$branch"
  else
    return $?
  fi
}

function filter_git_command_local(){
  local branch
  if branch=$(br_local); then
    save_history "$@" "$branch"
  else
    return $?
  fi
}

# 指定したリファレンス（ブランチやハッシュ）からファイル/ディレクトリをfilterで選択
# $1: 比較元（ブランチ名やハッシュ）
# $2: 比較先（現在のブランチ名など）
function filter_git_file_or_dir() {
  local ref="$1"
  local compare_ref="$2"
  {
    git ls-tree -r --name-only "$compare_ref"
    git ls-tree -r --name-only "$compare_ref" | grep -o '^.*/' | sort -u
  } | sort -u | filter --prompt="file/dir: " --header="ファイルまたはディレクトリを選択" \
    --preview="git diff --color=always $ref..$compare_ref -- {}"
}

# filter git diff for file
function fgd-branch-file(){
  # ブランチ選択
  local branch=$(FZF_DEFAULT_OPTS="--prompt='branch: ' --header='比較ブランチを選択'" br_fmt)
  if [[ -z $branch ]]; then
    echo "ブランチが選択されていません"
    return $EXIT_CODE_SIGINT
  fi

  # ファイル＋ディレクトリ一覧を直接パイプでfilterに渡す
  local target=$(filter_git_file_or_dir "$branch" "$(git rev-parse --abbrev-ref HEAD)")
  if [[ -z $target ]]; then
    echo "ファイルまたはディレクトリが選択されていません"
    return $EXIT_CODE_SIGINT
  fi

  # diff実行
  save_history git diff "$branch" -- "$target"
}

# コミットハッシュを指定して、ファイルやディレクトリをfilterで選んでdiffを表示
function fgd-hash-file() {
  local hash="$1"
  if [[ -z $hash ]]; then
    echo "コミットハッシュを引数で指定してください 例: fgd-hash-file <commit-hash>"
    return $EXIT_CODE_SIGINT
  fi

  # ファイル＋ディレクトリ一覧をfilterで選択
  local target=$(filter_git_file_or_dir "$hash" "$(git rev-parse --abbrev-ref HEAD)")
  if [[ -z $target ]]; then
    echo "ファイルまたはディレクトリが選択されていません"
    return $EXIT_CODE_SIGINT
  fi

  # diff実行
  save_history git diff "$hash" -- "$target"
}

# filter git checkout for file
function fgco-branch-file(){
  # ブランチ選択
  local branch=$(FZF_DEFAULT_OPTS="--prompt='branch: ' --header='比較ブランチを選択'" br_fmt)
  if [[ -z $branch ]]; then
    echo "ブランチが選択されていません"
    return $EXIT_CODE_SIGINT
  fi

  # ファイル＋ディレクトリ一覧を直接パイプでfilterに渡す
  local target=$(filter_git_file_or_dir "$(git rev-parse --abbrev-ref HEAD)" "$branch")
  if [[ -z $target ]]; then
    echo "ファイルまたはディレクトリが選択されていません"
    return $EXIT_CODE_SIGINT
  fi

  # diff実行
  save_history git co "$branch" -- "$target"
}

# コミットハッシュを指定して、ファイルやディレクトリをfilterで選んでcheckoutを実行
function fgco-hash-file() {
  local hash="$1"
  if [[ -z $hash ]]; then
    echo "コミットハッシュを引数で指定してください 例: fgco-hash-file <commit-hash>"
    return $EXIT_CODE_SIGINT
  fi

  # ファイル＋ディレクトリ一覧をfilterで選択
  local target=$(filter_git_file_or_dir "$(git rev-parse --abbrev-ref HEAD)" "$hash")
  if [[ -z $target ]]; then
    echo "ファイルまたはディレクトリが選択されていません"
    return $EXIT_CODE_SIGINT
  fi

  # diff実行
  save_history git co "$hash" -- "$target"
}

# filter git show for file
function fgs-branch-file(){
  # ブランチ選択
  local branch=$(FZF_DEFAULT_OPTS="--prompt='branch: ' --header='比較ブランチを選択'" br_org)
  if [[ -z $branch ]]; then
    echo "ブランチが選択されていません"
    return $EXIT_CODE_SIGINT
  fi

  # ファイル＋ディレクトリ一覧を直接パイプでfilterに渡す
  local target=$(filter_git_file_or_dir "$(git rev-parse --abbrev-ref HEAD)" "$branch")
  if [[ -z $target ]]; then
    echo "ファイルまたはディレクトリが選択されていません"
    return $EXIT_CODE_SIGINT
  fi

  save_history git show "${branch}":"$target"
}

function fgs-hash-file() {
  local hash="$1"
  if [[ -z $hash ]]; then
    echo "コミットハッシュを引数で指定してください 例: fgs-hash-file <commit-hash>"
    return $EXIT_CODE_SIGINT
  fi

  # ファイル＋ディレクトリ一覧をfilterで選択
  local target=$(filter_git_file_or_dir "$(git rev-parse --abbrev-ref HEAD)" "$hash")
  if [[ -z $target ]]; then
    echo "ファイルまたはディレクトリが選択されていません"
    return $EXIT_CODE_SIGINT
  fi

  save_history git show "${hash}":"$target"
}

# git管理されているファイル・ディレクトリ一覧をfilterで選択する汎用関数
function _filter_git_managed_files() {
  {
    # git管理下の全ファイルを取得
    git ls-files

    # ディレクトリも追加（重複を排除）
    git ls-files | grep -o "^.*/" | sort -u
  } | sort -u | filter \
    --prompt="file/dir: " \
    --header="git管理されているファイルまたはディレクトリを選択" \
    --preview='
      if [[ -d {1} ]]; then
        echo "ディレクトリ: {1}"
        echo "----"
        git log --oneline --color=always -10 -- {1}
      else
        echo "ファイル: {1}"
        echo "----"
        git log --oneline --color=always -10 -- {1}
      fi
    '
}

# 選択したファイル・ディレクトリの履歴からコミットハッシュを選択する関数
function _select_commit_hash_for_file() {
  local file_path="$1"
  local header_message="$2"
  local limit="${3:-30}"

  # ファイル・ディレクトリの履歴を取得（最新コミットを除外）
  local commits
  commits=$(git log --pretty=format:"%C(yellow)%h%C(reset) %C(blue)%an%C(reset) %C(green)%ad%C(reset) %s" --date=short -"$limit" --color=always --skip=1 -- "$file_path" 2>/dev/null)

  if [[ $? -ne 0 ]] || [[ -z $commits ]]; then
    echo "ファイル '$file_path' の履歴が見つかりませんでした（最新コミット以外）" >&2
    return $EXIT_CODE_SIGINT
  fi

  # フィルターでコミット選択
  local selected_commit
  selected_commit=$(echo "$commits" | \
    filter \
      --ansi \
      --layout=reverse \
      --header "$header_message" \
      --prompt "commit> " \
      --preview "git diff --color=always HEAD..{1} -- '$file_path'" \
      --preview-window=right:60%:wrap
  )

  # ユーザーキャンセル時の適切な終了処理
  if [[ -z $selected_commit ]]; then
    return $EXIT_CODE_SIGINT
  fi

  # 選択されたコミットハッシュを抽出
  local commit_hash
  commit_hash=$(_extract_commit_hash "$selected_commit")

  if [[ -z $commit_hash ]]; then
    echo "エラー: コミットハッシュの抽出に失敗しました" >&2
    return 1
  fi

  echo "$commit_hash"
}

# git管理されているファイル・ディレクトリをfilterで選び、その履歴をgit log -pで表示する
function fglp-file() {
  if ! git rev-parse --git-dir > /dev/null 2>&1; then
    echo "エラー: 現在のディレクトリはgitリポジトリではありません"
    return 1
  fi

  local target
  target=$(_filter_git_managed_files)
  if [[ -z $target ]]; then
    return $EXIT_CODE_SIGINT
  fi

  save_history git log -p --color=always -- "$target"
}

# git管理されているファイル・ディレクトリから履歴を選んでcheckoutする
function fgco-file() {
  # gitリポジトリ検証
  if ! git rev-parse --git-dir > /dev/null 2>&1; then
    echo "エラー: 現在のディレクトリはgitリポジトリではありません"
    return 1
  fi

  # ファイル・ディレクトリ選択
  local target_file
  target_file=$(_filter_git_managed_files)
  if [[ -z $target_file ]]; then
    echo "ファイルまたはディレクトリが選択されていません"
    return $EXIT_CODE_SIGINT
  fi

  # コミット選択
  local commit_hash
  commit_hash=$(_select_commit_hash_for_file "$target_file" "ファイル '$target_file' をcheckoutするコミットを選択してください" 30)

  # キャンセルまたはエラー時は適切な終了処理
  if [[ $? -ne 0 ]]; then
    return $?
  fi

  # git checkout実行
  echo "ファイル '$target_file' を $commit_hash の状態にcheckoutしています..."
  save_history git checkout "$commit_hash" -- "$target_file"
}

# GitHubのPRのようなブランチ間差分表示（共通祖先からの差分）
function fgd2(){
  local base
  base=$(FZF_DEFAULT_OPTS="--prompt='base: ' --header='比較元ブランチを選択'" br_org)
  local ret=$?
  if [[ $ret -ne 0 || -z $base ]]; then
    return $EXIT_CODE_SIGINT
  fi
  local compare
  compare=$(FZF_DEFAULT_OPTS="--prompt='compare: ' --header='比較先ブランチを選択'" br_org)
  ret=$?
  if [[ $ret -ne 0 || -z $compare ]]; then
    return $EXIT_CODE_SIGINT
  fi
  save_history git diff "$@" $base...$compare
}

# GitHubのPRのようなブランチ間ログ表示（共通祖先からの差分）
function fgl2(){
  local base
  base=$(FZF_DEFAULT_OPTS="--prompt='base: ' --header='比較元ブランチを選択'" br_org)
  local ret=$?
  if [[ $ret -ne 0 || -z $base ]]; then
    return $EXIT_CODE_SIGINT
  fi
  local compare
  compare=$(FZF_DEFAULT_OPTS="--prompt='compare: ' --header='比較先ブランチを選択'" br_org)
  ret=$?
  if [[ $ret -ne 0 || -z $compare ]]; then
    return $EXIT_CODE_SIGINT
  fi
  save_history git log "$@" $base..$compare
}

# Git管理下の変更ファイル・ディレクトリをfilterで選択する汎用関数
function filter_git_changed_files() {
  {
    # 変更のあるファイルを取得
    git ls-files --modified --others --exclude-standard

    # ディレクトリも追加（重複を排除）
    git ls-files --modified --others --exclude-standard |
      grep -o "^.*/" |
      sort -u
  } |
  filter --preview '
    if [[ -d {1} ]]; then
      # ディレクトリの場合はそのディレクトリ内の変更ファイル一覧を表示
      git diff --name-status -- {1}
    else
      # ファイルの場合はdiffを表示
      git diff --color=always -- {1}
    fi
  '
}

# 差分のあるファイルを選択してdiffを表示
function fgds() {
  local selection=$(filter_git_changed_files)

  # 選択されたものがなければ早期リターン
  if [ -z "$selection" ]; then
      return $EXIT_CODE_SIGINT
  fi
  save_history git diff --color=always -- "$selection" | less -R
}

# 選択したファイル・ディレクトリをstashする
function fgst(){
  local selection=$(filter_git_changed_files)

  # 選択されたものがなければ早期リターン
  if [ -z "$selection" ]; then
      return $EXIT_CODE_SIGINT
  fi

  local stash_message="${selection}"
  save_history git stash push -m "$stash_message" -- "$selection"
  echo "Stashed selected files with message: $stash_message"
}

# 選択したファイル・ディレクトリをaddする
function fga(){
  local selection=$(filter_git_changed_files)

  # 選択されたものがなければ早期リターン
  if [ -z "$selection" ]; then
      return $EXIT_CODE_SIGINT
  fi

  save_history git add "$selection"
}

function fghq() {
  local src=$(ghq list | filter --preview "bat --color=always --style=header,grid --line-range :80 $(ghq root)/{}/README.*")
  if [ -z "$src" ]; then
    return $EXIT_CODE_SIGINT
  fi
  save_history cd "$(ghq root)/$src"
}

# [difit と fzf を合わせてみた](https://zenn.dev/whatasoda/articles/6e7b921bfbc968)
fdifit() {
  local from_commit to_commit from_hash to_hash

  from_commit=$(git log --oneline --decorate -100 --color=always | \
    filter \
      --ansi \
      --header "> difit \$TO \$FROM~1" \
      --prompt "Select \$FROM>" \
      --preview 'git log --oneline --decorate --color=always -1 {1}' \
      --preview-window=top:3:wrap
  ) || return
  from_hash="${from_commit%% *}"

  to_commit=$(git log --oneline --decorate -100 --color=always $from_hash~1.. | \
    filter \
      --ansi \
      --header "> difit \$TO $from_hash~1" \
      --prompt "Select \$TO>" \
      --preview 'git log --oneline --decorate --color=always -1 {1}' \
      --preview-window=top:3:wrap
  ) || return
  to_hash="${to_commit%% *}"

  difit "$to_hash" "$from_hash~1"
}

# コミット一覧からfzfで選択し、選択されたコミットに対してgit log -pを表示
function fglp-hash() {
  if ! git rev-parse --git-dir > /dev/null 2>&1; then
    echo "エラー: 現在のディレクトリはgitリポジトリではありません"
    return 1
  fi

  local commit_hash
  commit_hash=$(_select_commit_hash "git log -p で表示するコミットを選択してください" 500)

  if [[ $? -ne 0 ]]; then
    return $?
  fi

  save_history git log -p "$commit_hash"
}

# コミット一覧からfzfで選択し、完全なコミットハッシュをクリップボードへコピー
function fghc() {
  if ! git rev-parse --git-dir > /dev/null 2>&1; then
    echo "エラー: 現在のディレクトリはgitリポジトリではありません"
    return 1
  fi

  local commit_hash
  commit_hash=$(_select_commit_hash "コピーするコミットを選択してください" 100)
  local selection_status=$?
  if [[ $selection_status -ne 0 ]]; then
    return $selection_status
  fi

  local full_hash
  full_hash=$(git rev-parse --verify "${commit_hash}^{commit}")
  local resolve_status=$?
  if [[ $resolve_status -ne 0 ]]; then
    return $resolve_status
  fi

  if ! print -rn -- "$full_hash" | /usr/bin/pbcopy; then
    return 1
  fi

  echo "コピーしました: $full_hash"
}
alias fdi='fdigit'

# fzfを使用してコミットを選択し、選択されたコミットをrevertする
function fgrv() {
  # gitリポジトリ検証
  if ! git rev-parse --git-dir > /dev/null 2>&1; then
    echo "エラー: 現在のディレクトリはgitリポジトリではありません"
    return 1
  fi

  # 統合関数を使用してコミットを選択
  local commit_hash
  commit_hash=$(_select_commit_hash "revertするコミットを選択してください" 30)

  # キャンセルまたはエラー時は統合関数の戻り値をそのまま返す
  if [[ $? -ne 0 ]]; then
    return $?
  fi

  # git revert実行（gitのネイティブエラーハンドリングに委ねる）
  echo "コミット $commit_hash をrevertしています..."
  git revert "$commit_hash"

  # git revertの終了コードをそのまま返す
  return $?
}

# fzfを使用してコミットを選択し、選択されたコミットまでrollback（reset --hard）する
function fg-rollback() {
  # gitリポジトリ検証
  if ! git rev-parse --git-dir > /dev/null 2>&1; then
    echo "エラー: 現在のディレクトリはgitリポジトリではありません"
    return 1
  fi

  # 統合関数を使用してコミットを選択
  local commit_hash
  commit_hash=$(_select_commit_hash "rollback（reset --hard）するコミットを選択してください" 30)

  # キャンセルまたはエラー時は統合関数の戻り値をそのまま返す
  if [[ $? -ne 0 ]]; then
    return $?
  fi

  # 警告メッセージ表示
  echo "⚠️  警告: この操作は作業ディレクトリとステージングエリアの変更を全て破棄し、"
  echo "    コミット $commit_hash の状態に戻します。"
  echo "    この操作は取り消しできません。"
  echo -n "本当にrollbackしますか？ (y/N): "
  read -r response

  # 明示的にyまたはYの場合のみ実行
  if [[ "$response" =~ ^[yY]$ ]]; then
    echo "コミット $commit_hash にrollbackしています..."
    git rollback "$commit_hash"
    return $?
  else
    echo "rollbackをキャンセルしました"
    return $EXIT_CODE_SIGINT
  fi
}

# fzfを使用してブランチとコミットを選択し、cherry-pickを実行する
# 既存のbr_org()とenhanced _select_commit_hash()を活用したインタラクティブなcherry-pick
function fgcp() {
  # gitリポジトリ検証
  if ! git rev-parse --git-dir > /dev/null 2>&1; then
    echo "エラー: 現在のディレクトリはgitリポジトリではありません"
    return 1
  fi

  # ブランチ選択（br_org()関数を活用）
  local selected_branch
  selected_branch=$(br_org)

  # ユーザーキャンセル時または選択失敗時の適切な処理
  if [[ $? -ne 0 ]] || [[ -z "$selected_branch" ]]; then
    return $EXIT_CODE_SIGINT
  fi

  # コミット選択（拡張された_select_commit_hash()にブランチパラメータを渡す）
  local commit_hash
  commit_hash=$(_select_commit_hash "cherry-pickするコミットを選択してください" 30 "$selected_branch")

  # キャンセルまたはエラー時は統合関数の戻り値をそのまま返す
  if [[ $? -ne 0 ]]; then
    return $?
  fi

  # git cherry-pick実行（gitのネイティブエラーハンドリングに委ねる）
  echo "ブランチ '$selected_branch' からコミット $commit_hash をcherry-pickしています..."
  git cherry-pick "$commit_hash"
  local cherry_pick_result=$?

  # 成功時のメッセージ表示
  if [[ $cherry_pick_result -eq 0 ]]; then
    echo "✅ cherry-pickが正常に完了しました"
  fi

  # gitの終了コードをそのまま返す（コンフリクト時はgitの標準処理に委ねる）
  return $cherry_pick_result
}

# zoxide候補から .git ディレクトリを持つメインリポジトリだけを絞り、filterで1つ選ぶ
# 引数: --label-prefix <文字列>（省略可。promptの前置ラベル。呼び出し元の区別用途）
# 戻り値: 選択されたリポジトリのフルパス、キャンセル/候補ゼロ時は $EXIT_CODE_SIGINT
function _filter_zoxide_git_repo() {
  local label_prefix=""
  if [[ "${1:-}" == "--label-prefix" ]]; then
    label_prefix="$2"
    shift 2
  fi

  if ! command -v zoxide >/dev/null 2>&1; then
    echo "zoxide が見つかりません" >&2
    return $EXIT_CODE_SIGINT
  fi

  local repos
  repos=$(zoxide query --list | while IFS= read -r d; do
    [[ -d "$d/.git" ]] && print -r -- "$d"
  done)

  if [[ -z "$repos" ]]; then
    echo "選択可能なリポジトリがありません" >&2
    return $EXIT_CODE_SIGINT
  fi

  local selected
  selected=$(print -r -- "$repos" | filter \
    --header "リポジトリを選択" \
    --prompt "${label_prefix:+$label_prefix }repo> " \
    --preview 'git -C {} log --oneline --color=always -10 2>/dev/null || echo "プレビュー取得失敗"')

  [[ -z "$selected" ]] && return $EXIT_CODE_SIGINT
  print -r -- "$selected"
}

# 端末の表示カラム幅を返す。取得できない環境では80にフォールバックする
# popup内(zsh -ilc)や$(...)内では$COLUMNSが0になりうるため、正の整数のときだけ採用する
function _filter_terminal_columns() {
  local cols="${COLUMNS:-0}"
  if [[ "$cols" != <-> ]] || (( cols <= 0 )); then
    cols=$(tput cols 2>/dev/null)
  fi
  if [[ "$cols" != <-> ]] || (( cols <= 0 )); then
    cols=80
  fi
  print -r -- "$cols"
}

# 表示幅がlimitを超える文字列を中央省略する（先頭…末尾）
# ${(m)#s}でEast Asian Width込みの表示幅を測り、文字単位($str[i])で切るため
# 日本語などマルチバイトでも壊れない（awkのlength/substrはバイト単位でマルチバイトを壊す）
function _filter_truncate_middle() {
  local str="$1"
  local limit="$2"
  local head_budget tail_budget i cand
  local head_part="" tail_part=""

  if (( ${(m)#str} <= limit )); then
    print -r -- "$str"
    return 0
  fi
  head_budget=$(( (limit - 1 + 1) / 2 ))
  tail_budget=$(( (limit - 1) / 2 ))

  for (( i = 1; i <= ${#str}; i++ )); do
    cand="${head_part}${str[i]}"
    (( ${(m)#cand} > head_budget )) && break
    head_part="$cand"
  done
  for (( i = ${#str}; i >= 1; i-- )); do
    cand="${str[i]}${tail_part}"
    (( ${(m)#cand} > tail_budget )) && break
    tail_part="$cand"
  done

  print -r -- "${head_part}…${tail_part}"
}

# worktree picker用: 候補行へPR番号を差し込むshスクリプト本文をstdoutへ出す
# 環境変数 _WT_PR_LIST（候補行をタブ区切りで改行連結したもの）を読み、
# 第4列(ブランチ)がopen PRのheadブランチと一致する行は、表示列のブランチ名の直前へ「#番号 」を挿入して全行を出力する
# （末尾だと長いブランチ名のfzf切り詰めで番号が隠れるため）
# gh失敗・PR0件でもawkは元の行をそのまま出力する（stdinが空でも壊れない）
# fzfの `reload-sync(...)` 内では括弧が解釈されうるため、本文は環境変数に載せて eval で実行する
function _filter_worktree_pr_reload_script() {
  cat <<'EOF'
gh pr list --state open --limit 200 --json number,headRefName --jq '.[] | "\(.headRefName)\t\(.number)"' 2>/dev/null |
awk -F'\t' '
  { pr[$1] = $2 }
  END {
    n = split(ENVIRON["_WT_PR_LIST"], rows, "\n")
    for (i = 1; i <= n; i++) {
      split(rows[i], f, "\t")
      if (f[4] != "" && (f[4] in pr)) print substr(f[1], 1, length(f[1]) - length(f[4])) "#" pr[f[4]] " " f[4] substr(rows[i], length(f[1]) + 1)
      else print rows[i]
    }
  }'
EOF
}

# `git worktree list --porcelain` からworktree（メインリポジトリ含む）をfilterで選択する内部関数
# Gitのworktree情報だけで完結する
# 表示は「ディレクトリ名 + ブランチ名」の2列（detachedの場合は短縮SHA）、フルパスはタブ区切りで保持する
# ディレクトリ名は端末幅から算出した上限を超えると中央省略され、超えた分はプレビュー先頭の全文表示で確認できる
# 追加worktreeが無く本体のみの場合は選択UIを出さず、本体のパスをそのまま返す
# 戻り値: 選択されたworktreeのフルパス、キャンセル/候補ゼロ時は $EXIT_CODE_SIGINT
function _filter_git_worktree_path() {
  local target_picker=false
  local label_prefix=""
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --target-picker)
        target_picker=true
        shift
        ;;
      --label-prefix)
        label_prefix="$2"
        shift 2
        ;;
      *)
        echo "Usage: _filter_git_worktree_path [--target-picker] [--label-prefix <文字列>]" >&2
        return 2
        ;;
    esac
  done

  local raw_list
  raw_list=$(git worktree list --porcelain 2>/dev/null)

  if [[ -z "$raw_list" ]]; then
    echo "選択可能なworktreeがありません" >&2
    return $EXIT_CODE_SIGINT
  fi

  # 追加worktreeが無く本体のみ（worktree行が1件）なら選択UIを出さず、そのパスを直接返す
  local worktree_line_count
  worktree_line_count=$(print -r -- "$raw_list" | grep -c '^worktree ')
  if ! $target_picker && [[ "$worktree_line_count" -eq 1 ]]; then
    print -r -- "$raw_list" | awk '/^worktree /{print substr($0, 10)}'
    return 0
  fi

  # awkはgit worktree list --porcelainのパースのみ行う（幅計算・省略・パディングはしない）
  # ここに残るsubstrはASCII固定オフセット(worktree/branch行の先頭)とSHA短縮のみで
  # 可変長のディレクトリ名・ブランチ名を切らないため、マルチバイトでも壊れない
  local raw_rows
  raw_rows=$(print -r -- "$raw_list" | awk '
      function flush() {
        if (wt == "") return
        n = split(wt, a, "/")
        printf "%s\t%s\t%s\n", a[n], branch, wt
      }
      /^worktree / { flush(); wt = substr($0, 10); branch = ""; next }
      /^HEAD /     { head = substr($0, 6); next }
      /^branch refs\/heads\// { branch = substr($0, 19); next }
      /^detached$/ { branch = substr(head, 1, 7); next }
      END { flush() }')

  # 端末幅からリスト側に使える幅を見積もる
  # プレビューが右35%を占め、fzfのポインタ/マーカーで約4桁消費する前提
  local term_cols list_cols name_col_max
  term_cols=$(_filter_terminal_columns)
  list_cols=$(( term_cols * 65 / 100 - 4 ))
  (( list_cols < 24 )) && list_cols=24
  # ディレクトリ名(左列)はリスト幅の35%を上限とし、残りをブランチ列に確保する
  name_col_max=$(( list_cols * 35 / 100 ))
  (( name_col_max < 12 )) && name_col_max=12

  local name branch_name wt_path shown name_width max_width=0
  local -a names=() branch_names=() wt_paths=() shown_names=()
  while IFS=$'\t' read -r name branch_name wt_path; do
    [[ -z "$wt_path" ]] && continue
    shown=$(_filter_truncate_middle "$name" "$name_col_max")
    names+=("$name")
    branch_names+=("$branch_name")
    wt_paths+=("$wt_path")
    shown_names+=("$shown")
    name_width=${(m)#shown}
    (( name_width > max_width )) && max_width=$name_width
  done <<< "$raw_rows"

  (( max_width < 8 )) && max_width=8

  local header_label="worktree"
  local -a lines=()
  lines+=("${(mr:${max_width}:: :)header_label}  ブランチ"$'\t'$'\t'$'\t')
  local i
  for (( i = 1; i <= ${#shown_names[@]}; i++ )); do
    lines+=("${(mr:${max_width}:: :)shown_names[i]}  ${branch_names[i]}"$'\t'"${wt_paths[i]}"$'\t'"${names[i]}"$'\t'"${branch_names[i]}")
  done
  local worktrees
  worktrees=${(F)lines}

  # 即表示した後にgh pr listの結果でPR番号付きの一覧へ差し替える
  # （unbind(load)で初回ロード完了時の1回だけ実行。取得中も初期リストで選択できる）
  local -a filter_args=(--bind 'load:reload-sync(eval "$_WT_PR_SCRIPT")+unbind(load)')
  local -x _WT_PR_LIST="$worktrees" _WT_PR_SCRIPT
  _WT_PR_SCRIPT=$(_filter_worktree_pr_reload_script)
  local header="worktreeを選択"
  if $target_picker; then
    filter_args+=(--expect=ctrl-o,ctrl-s,ctrl-v)
    header="worktreeを選択 | Enter: workspace | C-o: tab | C-s: 横split | C-v: 縦split"
  fi

  local selected
  selected=$(print -r -- "$worktrees" | filter \
    --header "$header" \
    --header-lines 1 \
    --prompt "${label_prefix:+$label_prefix }worktree> " \
    --delimiter $'\t' \
    --with-nth 1 \
    --preview 'printf "worktree: %s\nブランチ: %s\nパス: %s\n\n" {3} {4} {2}; git -C {2} log --oneline --color=always -10 2>/dev/null || echo "プレビュー取得失敗"' \
    --preview-window=right:35%:wrap \
    "${filter_args[@]}")

  if [[ -z "$selected" ]]; then
    return $EXIT_CODE_SIGINT
  fi

  if $target_picker; then
    local action="enter"
    local expected_key="${selected%%$'\n'*}"
    if [[ "$selected" == *$'\n'* ]]; then
      selected="${selected#*$'\n'}"
    fi
    case "$expected_key" in
      ctrl-o|ctrl-s|ctrl-v)
        action="$expected_key"
        ;;
    esac

    local worktree_path
    worktree_path=$(print -r -- "$selected" | cut -f2)
    [[ -z "$worktree_path" ]] && return $EXIT_CODE_SIGINT
    print -r -- "${action}"$'\t'"${worktree_path}"
    return 0
  fi

  # タブ区切りの2番目のフィールド（フルパス）を抽出
  print -r -- "$selected" | cut -f2
}

# zoxideからリポジトリ、続けてそのリポジトリのworktreeを選択する
# 引数: --target-picker / --label-prefix <文字列>（両方省略可、_filter_git_worktree_pathへそのまま転送）
# --label-prefixはリポジトリ選択の段にも当てるため、ここで一度取り出してから両段へ渡し直す
# 戻り値: 選択されたworktreeのフルパス、キャンセル/候補ゼロ時は $EXIT_CODE_SIGINT
function _filter_zoxide_git_worktree_path() {
  local -a filter_args=("$@")
  local label_prefix=""
  local -a repo_args=()
  local i=1
  while (( i <= $# )); do
    if [[ "${filter_args[$i]}" == "--label-prefix" ]]; then
      label_prefix="${filter_args[$((i + 1))]}"
      repo_args=(--label-prefix "$label_prefix")
      i=$((i + 2))
    else
      i=$((i + 1))
    fi
  done

  local repo_path
  repo_path=$(_filter_zoxide_git_repo "${repo_args[@]}")
  if [[ $? -ne 0 ]] || [[ -z "$repo_path" ]]; then
    return $EXIT_CODE_SIGINT
  fi

  local worktree_path
  worktree_path=$(cdq "$repo_path" && _filter_git_worktree_path "${filter_args[@]}")
  if [[ $? -ne 0 ]] || [[ -z "$worktree_path" ]]; then
    return $EXIT_CODE_SIGINT
  fi

  print -r -- "$worktree_path"
}

function _herdr_open_worktree_ide() {
  local worktree_path app config_status
  worktree_path=$(_filter_zoxide_git_worktree_path) || return $?
  app=$(git -C "$worktree_path" config --local --get settingfiles.ide-app)
  config_status=$?
  if (( config_status != 0 && config_status != 1 )); then
    echo "IDE設定を読み込めませんでした" >&2
    return "$config_status"
  fi

  local selected=false
  if [[ ! -d "$app" ]]; then
    local -a app_roots=()
    local root apps
    for root in /Applications "$HOME/Applications"; do
      [[ -d "$root" ]] && app_roots+=("$root")
    done
    if (( ${#app_roots[@]} )); then
      apps=$(find -H "${app_roots[@]}" -name '*.app' \( -type d -o -type l \) -prune -print)
    fi
    if [[ -z "$apps" ]]; then
      echo "選択可能なアプリがありません" >&2
      return 1
    fi
    app=$(print -r -- "$apps" | filter +m --prompt 'IDE> ')
    [[ -n "$app" ]] || return $EXIT_CODE_SIGINT
    selected=true
  fi

  if ! open -a "$app" "$worktree_path"; then
    echo "IDEを起動できませんでした: $app" >&2
    return 1
  fi
  if $selected && ! git -C "$worktree_path" config --local settingfiles.ide-app "$app"; then
    echo "IDE設定を保存できませんでした: $app" >&2
    return 1
  fi
}

# zoxideからリポジトリとworktreeを選択して移動する
# -w/-s指定時はtmux/Herdrいずれかの環境が必要（_ai_multiplexer_kindで判定）
# Usage: repository-worktree [-w|-s]
function repository-worktree() {
  local mode=""
  local mux=""

  while [[ $# -gt 0 ]]; do
    case "$1" in
      -w)
        if [[ -n "$mode" ]]; then
          echo "Usage: repository-worktree [-w|-s]" >&2
          return 2
        fi
        mode="window"
        ;;
      -s)
        if [[ -n "$mode" ]]; then
          echo "Usage: repository-worktree [-w|-s]" >&2
          return 2
        fi
        mode="session"
        ;;
      --)
        shift
        break
        ;;
      *)
        echo "Usage: repository-worktree [-w|-s]" >&2
        return 2
        ;;
    esac
    shift
  done

  if [[ $# -gt 0 ]]; then
    echo "Usage: repository-worktree [-w|-s]" >&2
    return 2
  fi

  if [[ -n "$mode" ]]; then
    mux=$(_ai_multiplexer_kind)
    if [[ "$mux" != "herdr" ]] && [[ "$mux" != "tmux" ]]; then
      echo "tmuxまたはHerdr内で実行してください" >&2
      return 1
    fi
  fi

  local worktree_path
  worktree_path=$(_filter_zoxide_git_worktree_path)
  if [[ $? -ne 0 ]] || [[ -z "$worktree_path" ]]; then
    return $EXIT_CODE_SIGINT
  fi

  case "$mode" in
    window)
      case "$mux" in
        herdr) _herdr_open_worktree_tab "$worktree_path" ;;
        tmux) tmux new-window -c "$worktree_path" ;;
      esac
      ;;
    session)
      case "$mux" in
        herdr) _herdr_open_worktree_workspace "$worktree_path" ;;
        tmux)
          local session_name
          session_name=$(tmux new-session -d -P -F '#S' -c "$worktree_path") || return $?
          [[ -n "$session_name" ]] || return 1
          tmux switch-client -t "$session_name"
          ;;
      esac
      ;;
    *)
      save_history cd "$worktree_path"
      ;;
  esac
}

alias frw='repository-worktree'
alias frww='repository-worktree -w'
alias frws='repository-worktree -s'

# popupの発火元pane（HERDR_ACTIVE_PANE_CWD）がgitリポジトリ内ならそのトップレベルを返す
# 発火元cwdが未設定・存在しない・git管理外なら何も出力せず1を返す
function _herdr_active_pane_repo_root() {
  local active_cwd="${HERDR_ACTIVE_PANE_CWD:-}"
  [[ -n "$active_cwd" && -d "$active_cwd" ]] || return 1

  local repo_root
  repo_root=$(cdq "$active_cwd" && git rev-parse --show-toplevel 2>/dev/null)
  [[ -n "$repo_root" ]] || return 1

  print -r -- "$repo_root"
}

# repoのworktree一覧から、branchをcheckout中のworktreeのパスをstdoutへ返す（無ければ何も出さず1）
# 引数: repo（任意のworktreeパス）, branch
function _git_worktree_for_branch() {
  local repo="$1" branch="$2" line cur_wt
  while IFS= read -r line; do
    case "$line" in
      "worktree "*) cur_wt="${line#worktree }" ;;
      "branch refs/heads/${branch}") print -r -- "$cur_wt"; return 0 ;;
    esac
  done < <(git -C "$repo" worktree list --porcelain 2>/dev/null)
  return 1
}

# 選択worktreeでPRを選び、そのheadブランチをcheckoutして、開くべきworktreeパスをstdoutへ返す
# headブランチが選択worktree以外で既にcheckout済みなら、checkoutせずそのworktreeを返す
# （git は同一ブランチの複数worktreeを許さず gh pr checkout が失敗するため）
# 失敗時のメッセージはstderr、キャンセルは $EXIT_CODE_SIGINT
# 引数: worktree_path
function _herdr_checkout_pr_in_worktree() {
  local worktree_path="$1"

  local pr_number
  pr_number=$(cdq "$worktree_path" && _fgh_select_pr_number --label-prefix checkout)
  if [[ $? -ne 0 ]] || [[ -z "$pr_number" ]]; then
    return $EXIT_CODE_SIGINT
  fi

  local head_branch
  head_branch=$(cdq "$worktree_path" && gh pr view "$pr_number" --json headRefName -q .headRefName)
  if [[ $? -ne 0 ]] || [[ -z "$head_branch" ]]; then
    echo "PR #${pr_number} のheadブランチを取得できませんでした" >&2
    return 1
  fi

  local holder
  holder=$(_git_worktree_for_branch "$worktree_path" "$head_branch")

  if [[ -n "$holder" ]] && [[ "${holder:A}" != "${worktree_path:A}" ]]; then
    echo "${head_branch} は ${holder} でcheckout済みのため、そのworktreeを開きます" >&2
    print -r -- "$holder"
    return 0
  fi

  _freview_resolve_dirty_state "$worktree_path" >&2 || return $?

  ( cdq "$worktree_path" && gh pr checkout "$pr_number" >&2 ) || {
    echo "gh pr checkout ${pr_number} に失敗しました: ${worktree_path}" >&2
    return 1
  }
  print -r -- "$worktree_path"
}

# Usage: _herdr_pick_worktree_target [--current-repo] [--pr]
# 引数なし: zoxide履歴からリポジトリ→worktreeの2段階選択（prefix+shift+f）
# --current-repo: popupの発火元pane（HERDR_ACTIVE_PANE_CWD）が属するリポジトリの
#   worktreeだけを対象にする（prefix+ctrl+f）。発火元がgitリポジトリ外なら
#   zoxide経由の2段階選択にフォールバックする。
# --pr: worktree選択後にPRを選び、そのブランチをcheckoutしてから開く（prefix+ctrl+shift+f）。
#   PRのheadブランチが選択worktree以外で既にcheckout済みなら、checkoutせずそのworktreeを開く。
function _herdr_pick_worktree_target() {
  local current_repo=false
  local pr_mode=false
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --current-repo) current_repo=true ;;
      --pr) pr_mode=true ;;
      *)
        echo "Usage: _herdr_pick_worktree_target [--current-repo] [--pr]" >&2
        return 2
        ;;
    esac
    shift
  done

  if [[ "$(_ai_multiplexer_kind)" != "herdr" ]]; then
    echo "Herdr popup内で実行してください" >&2
    return 1
  fi

  local selection
  if $current_repo; then
    # popupはherdr serverの子プロセスで、自身のcwdは発火元paneと無関係。
    local active_repo
    active_repo=$(_herdr_active_pane_repo_root)
    if [[ -n "$active_repo" ]]; then
      selection=$(cdq "$active_repo" && _filter_git_worktree_path --target-picker)
    else
      selection=$(_filter_zoxide_git_worktree_path --target-picker)
    fi
  else
    selection=$(_filter_zoxide_git_worktree_path --target-picker)
  fi
  if [[ $? -ne 0 ]] || [[ -z "$selection" ]]; then
    return $EXIT_CODE_SIGINT
  fi

  local action="${selection%%$'\t'*}"
  local worktree_path="${selection#*$'\t'}"
  if [[ -z "$worktree_path" ]] || [[ "$worktree_path" == "$selection" ]]; then
    return $EXIT_CODE_SIGINT
  fi

  if $pr_mode; then
    worktree_path=$(_herdr_checkout_pr_in_worktree "$worktree_path") || return $?
  fi

  case "$action" in
    enter) _herdr_open_worktree_workspace "$worktree_path" ;;
    ctrl-o) _herdr_open_worktree_tab "$worktree_path" ;;
    ctrl-s) _herdr_open_worktree_split "$worktree_path" down ;;
    ctrl-v) _herdr_open_worktree_split "$worktree_path" right ;;
    *)
      echo "未知worktree picker操作: $action" >&2
      return 2
      ;;
  esac
}

# 現在のリポジトリのworktreeをfilterで選択し、カレントpaneでcdする
# zoxideは挟まず現在リポジトリのworktreeのみが対象
function fgwt() {
  local worktree_path
  worktree_path=$(_filter_git_worktree_path)

  if [[ $? -ne 0 ]] || [[ -z "$worktree_path" ]]; then
    return $EXIT_CODE_SIGINT
  fi

  save_history cd "$worktree_path"
}

# 現在リポジトリのworktreeをfilterで選択し、新しいtmux windowで開く
function fwmon() {
  local worktree_path
  worktree_path=$(_filter_git_worktree_path)

  if [[ $? -ne 0 ]] || [[ -z "$worktree_path" ]]; then
    return $EXIT_CODE_SIGINT
  fi

  tmux new-window -c "$worktree_path"
}

# 現在のリポジトリのworktreeをfilterで選択し、herdrの新しいタブで開く（cd済みシェル）
# herdr専用（HERDR_ENV=1のときのみ）。新タブではcdするだけでAIエージェントは起動しない。
function fgwtc() {
  if [[ "$(_ai_multiplexer_kind)" != "herdr" ]]; then
    echo "fgwtc はherdr環境専用です（HERDR_ENV=1のときのみ動作します）" >&2
    return 1
  fi

  local worktree_path
  worktree_path=$(_filter_git_worktree_path)

  if [[ $? -ne 0 ]] || [[ -z "$worktree_path" ]]; then
    return $EXIT_CODE_SIGINT
  fi

  # cwdで新ペインの開始ディレクトリを指定するためcdは不要。
  # commandは必須引数のためno-opの ':' を渡す。
  _herdr_run_in_new_tab "" "$worktree_path" "${worktree_path:t}" ":" || return 1
}

# worktrunkのworktree一覧をfilterで選択し、選択branchへswitchする
function fwts() {
  local raw_list
  raw_list=$(wtl --format=json --config-set list.json-schema=2)
  local wtl_status=$?
  [[ $wtl_status -ne 0 ]] && return $wtl_status

  local candidates
  candidates=$(jq -r '
    def diff:
      if . == null then ""
      else [if (.added // 0) != 0 then "+\(.added)" else empty end,
            if (.deleted // 0) != 0 then "-\(.deleted)" else empty end] | join(" ")
      end;
    def ahead_behind:
      if . == null then ""
      else [if (.ahead // 0) != 0 then "↑\(.ahead)" else empty end,
            if (.behind // 0) != 0 then "↓\(.behind)" else empty end] | join(" ")
      end;
    def age:
      if . == null then ""
      else (now - fromdateiso8601 | floor) as $seconds
      | if $seconds < 60 then "\($seconds)s"
        elif $seconds < 3600 then "\(($seconds / 60 | floor))m"
        elif $seconds < 86400 then "\(($seconds / 3600 | floor))h"
        elif $seconds < 604800 then "\(($seconds / 86400 | floor))d"
        elif $seconds < 2592000 then "\(($seconds / 604800 | floor))w"
        elif $seconds < 31536000 then "\(($seconds / 2592000 | floor))mo"
        else "\(($seconds / 31536000 | floor))y"
        end
      end;
    .items[]
    | select(.worktree != null and (.branch | type == "string") and (.worktree.path | type == "string"))
    | [.branch, (.display.symbols // ""), (.worktree.changes.diff | diff), (.default_branch | ahead_behind), (.default_branch.diff | diff), (.upstream | ahead_behind), .worktree.path, (.head.short_sha // ""), (.head.committed_at | age), (.head.subject // "")]
    | @tsv
  ' <<< "$raw_list") || return $?

  if [[ -z "$candidates" ]]; then
    echo "switch可能なworktreeがありません" >&2
    return $EXIT_CODE_SIGINT
  fi

  local selected
  selected=$(print -r -- "$candidates" | filter \
    --header "switchするworktreeを選択" \
    --prompt "switch> " \
    --delimiter $'\t' \
    --with-nth 1,2,3,4,5,6,7,8,9,10)

  if [[ -z "$selected" ]]; then
    return $EXIT_CODE_SIGINT
  fi

  local branch="${selected%%$'\t'*}"
  [[ -z "$branch" ]] && return $EXIT_CODE_SIGINT

  wts "$branch"
}

# worktrunk schema 2から統合先worktreeを選択し、wtmにbranchを渡す
function fwtm() {
  local raw_list
  raw_list=$(wtl --format=json --config-set list.json-schema=2)
  local wtl_status=$?
  [[ $wtl_status -ne 0 ]] && return $wtl_status

  local candidates
  candidates=$(jq -r '
    .items[]
    | select(.worktree != null and (.worktree.current | not) and (.branch | type == "string") and (.worktree.path | type == "string"))
    | [.branch, .worktree.path]
    | @tsv
  ' <<< "$raw_list") || return $?

  if [[ -z "$candidates" ]]; then
    echo "統合可能なworktreeがありません" >&2
    return $EXIT_CODE_SIGINT
  fi

  local selected
  selected=$(print -r -- "$candidates" | filter \
    --header "統合するworktreeを選択" \
    --prompt "merge> " \
    --delimiter $'\t' \
    --with-nth 1 \
    --preview 'git -C {2} log --oneline --color=always -10 2>/dev/null || echo "プレビュー取得失敗"')

  if [[ -z "$selected" ]]; then
    return $EXIT_CODE_SIGINT
  fi

  local target_branch="${selected%%$'\t'*}"
  if [[ -z "$target_branch" ]] || [[ "$selected" != *$'\t'* ]]; then
    return $EXIT_CODE_SIGINT
  fi

  wtm "$target_branch"
}

# worktrunkのworktree一覧を複数選択し、wtrへ渡して削除する
function fwtr() {
  local raw_list
  raw_list=$(wtl --format=json --config-set list.json-schema=2)
  local wtl_status=$?
  [[ $wtl_status -ne 0 ]] && return $wtl_status

  local candidates
  # worktree名を最大幅に空白でそろえ、2列目(branch)の縦位置を揃える
  candidates=$(jq -r '
    [
      .items[]
      | select(.worktree != null and (.worktree.current | not) and (.branch | type == "string") and (.worktree.path | type == "string"))
      | {branch, path: .worktree.path, name: (.worktree.path | split("/") | last)}
    ]
    | (map(.name | length) | max // 0) as $width
    | .[]
    | [.name + (" " * ($width - (.name | length))), .branch, .path]
    | @tsv
  ' <<< "$raw_list") || return $?

  if [[ -z "$candidates" ]]; then
    echo "削除可能なworktreeがありません" >&2
    return $EXIT_CODE_SIGINT
  fi

  local selected
  selected=$(print -r -- "$candidates" | filter \
    --multi \
    --header "削除するworktreeを選択" \
    --prompt "remove> " \
    --delimiter $'\t' \
    --with-nth 1,2 \
    --preview 'git -C {3} log --oneline --color=always -10 2>/dev/null || echo "プレビュー取得失敗"')

  if [[ -z "$selected" ]]; then
    return $EXIT_CODE_SIGINT
  fi

  local -a branches
  local selected_line rest branch worktree_path
  while IFS= read -r selected_line; do
    rest="${selected_line#*$'\t'}"
    if [[ "$selected_line" != *$'\t'* ]] || [[ "$rest" != *$'\t'* ]]; then
      return $EXIT_CODE_SIGINT
    fi

    branch="${rest%%$'\t'*}"
    worktree_path="${rest#*$'\t'}"
    if [[ -z "$branch" ]] || [[ -z "$worktree_path" ]]; then
      return $EXIT_CODE_SIGINT
    fi

    branches+=("$branch")
  done <<< "$selected"

  (( ${#branches[@]} > 0 )) || return $EXIT_CODE_SIGINT
  wtr "${branches[@]}"
}

# 現在のリポジトリのworktreeを複数選択して削除する
function fgwtr() {
  local current raw field wt_path branch record index first=true
  current=$(git rev-parse --show-toplevel) || return $?
  local -a candidates=() paths=() selected_paths=()
  raw=$(git worktree list --porcelain -z) || return $?
  while IFS= read -r -d '' field; do
    case "$field" in
      'worktree '*) wt_path="${field#worktree }"; branch='' ;;
      'branch refs/heads/'*) branch="${field#branch refs/heads/}" ;;
      '')
        if $first; then
          first=false
        elif [[ -n "$branch" && "$wt_path" != "$current" ]]; then
          paths+=("$wt_path")
          candidates+=("${#paths}"$'\t'"${(V)branch}  ${(V)wt_path}")
        fi
        ;;
    esac
  done < <(printf '%s' "$raw")
  if (( ${#candidates[@]} == 0 )); then
    echo '削除可能なworktreeがありません' >&2
    return $EXIT_CODE_SIGINT
  fi
  local selected
  selected=$(printf '%s\n' "${candidates[@]}" | filter --multi --delimiter $'\t' --with-nth 2 --header '削除するworktreeを選択' --prompt 'remove> ') || return $?
  [[ -n "$selected" ]] || return $EXIT_CODE_SIGINT
  while IFS= read -r record; do
    [[ "$record" == *$'\t'* ]] || return 1
    index="${record%%$'\t'*}"
    [[ "$index" == <-> ]] && (( index >= 1 && index <= ${#paths[@]} )) || return 1
    selected_paths+=("${paths[index]}")
  done <<< "$selected"
  printf '削除対象:\n'
  printf '%s\n' "${(@V)selected_paths}"
  confirm '選択したworktreeを削除しますか？' || return $EXIT_CODE_SIGINT
  local result=0
  for wt_path in "${selected_paths[@]}"; do
    git worktree remove -- "$wt_path" || result=1
  done
  return $result
}
