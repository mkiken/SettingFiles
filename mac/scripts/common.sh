#!/bin/zsh

# 関数定義を読み込み
source "$(dirname "$(dirname "$(dirname "$(realpath "${(%):-%x}")")")")/shell/zsh/alias/utils.zsh"

# set Repo "$HOME/Desktop/repository/SettingFiles/"
Repo="$(dirname "$(dirname "$(dirname "$(realpath "${(%):-%x}")")")")/"
Repo_shell="${Repo}shell/"

# sudo のパスワード待ちで気づけるよう、SUDO_PROMPT にベル(\a)と目立つ文言を仕込む。
# 環境変数なので brew bundle → cask インストーラ内部の sudo にも継承され、
# 実際に sudo が端末を掴んだ瞬間にベルが鳴る（NOPASSWD のような危険な回避はしない）。
function enable_sudo_bell() {
  export SUDO_PROMPT=$'\a🔔 [sudo] %p のパスワードを入力してください: '
}

# mac/initialize と mac/update が共有する CLI オプションの usage。
# 出力先を引数で受け、--help は stdout、エラー時は stderr に出す。
function _settingfiles_common_args_usage() {
  local script_name="$1"

  cat <<EOF
Usage: ${script_name} [options]

Options:
  --reprompt-reviewed     前回確認済みと同じ差分でも、毎回確認プロンプトを表示する
                          (環境変数 SETTINGFILES_DIFF_REVIEW_REPROMPT=1 と等価)
  --no-reprompt-reviewed  前回確認済みと同じ差分は自動スキップする (デフォルト)
  --skip <step>[,<step>]  指定した更新ステップを飛ばす (mac/update のみ有効、繰り返し指定可)
                          例: --skip brew,npm_global / --skip brew --skip pipx
  -h, --help              このヘルプを表示して終了する
EOF
}

# diff-review 再確認フラグなど、エントリスクリプト共通の CLI 引数を解釈する。
# 使い方: parse_settingfiles_common_args "<script-name>" "$@"
# 戻り値: 0 = 続行 / 2 = 未知の引数（呼び出し側は中断すべき）
#         10 = --help を表示したので正常終了すべき
# 未知の引数でエラー終了するのは、タイポでフラグが効かないまま brew や npm を含む
# 長時間処理が走り切るのを防ぐため。パーサは最初の実処理より前に呼ばれる。
function parse_settingfiles_common_args() {
  local script_name="${1:-SettingFiles}"
  shift

  # 親シェルに残った同名の環境変数で、--skip なしにステップが飛ばされないよう毎回空にする
  export SETTINGFILES_SKIP_STEPS=""

  local skip_value skip_key
  while [[ $# -gt 0 ]]; do
    case "$1" in
      --skip)
        skip_value="${2:-}"
        if [[ -z "$skip_value" || "$skip_value" == -* ]]; then
          echo "❌ --skip requires a step name (e.g. --skip brew,pipx)" >&2
          _settingfiles_common_args_usage "$script_name" >&2
          return 2
        fi
        for skip_key in "${(@s:,:)skip_value}"; do
          [[ -n "$skip_key" ]] && SETTINGFILES_SKIP_STEPS="${SETTINGFILES_SKIP_STEPS:+${SETTINGFILES_SKIP_STEPS} }${skip_key}"
        done
        export SETTINGFILES_SKIP_STEPS
        shift
        ;;
      --reprompt-reviewed)
        export SETTINGFILES_DIFF_REVIEW_REPROMPT=1
        ;;
      --no-reprompt-reviewed)
        export SETTINGFILES_DIFF_REVIEW_REPROMPT=0
        ;;
      -h|--help)
        _settingfiles_common_args_usage "$script_name"
        return 10
        ;;
      *)
        echo "❌ Unknown option: $1" >&2
        _settingfiles_common_args_usage "$script_name" >&2
        return 2
        ;;
    esac
    shift
  done

  return 0
}

# mac/update / mac/initialize が各更新ステップの成否を記録し、失敗しても後続ステップを
# 続行しつつ最後に集約表示するためのヘルパー。一時的な戻り値や呼び出し間の状態を
# グローバル変数に置かず、呼び出し側が渡す results ファイルパスへ書き出す。
#
# 使い方:
#   local results_file; results_file="$(mktemp ...)"
#   _settingfiles_step_init "$results_file"
#   _settingfiles_run_step "$results_file" "ステップ名" some_function arg1 arg2
#   _settingfiles_run_step "$results_file" "別のステップ" another_function
#   _settingfiles_step_summary "$results_file"; local summary_status=$?

# results ファイルを空にする（呼び出し側が mktemp 等で用意したパスを渡す）。
function _settingfiles_step_init() {
  local results_file="$1"
  : >| "$results_file"
}

# --skip で飛ばしたステップを results ファイルへ "SKIP<TAB>ステップ名" として追記する。
function _settingfiles_record_skip() {
  local results_file="$1"
  local step_name="$2"

  print -r -- "SKIP	${step_name}" >> "$results_file"
}

# 名前付きステップを実行し、成否を results ファイルへ1行追記する。
# コマンドが失敗しても return せず、常に呼び出し元へ制御を返す
# （sourced された子スクリプトの `exit` がここまで来ないよう、ステップ本体側で
# `exit` を使わない前提。子スクリプトの都合で `exit` する場合、sourced 元である
# mac/update / mac/initialize ごと終了してしまう点に注意）。
#
# 記録形式（results ファイル1行）: "PASS<TAB>ステップ名" または
# "FAIL<TAB>ステップ名<TAB>要約"。ステップ名・要約はタブ・改行を含まない前提
# （呼び出し側のステップ名に含めない）。
function _settingfiles_run_step() {
  local results_file="$1"
  local step_name="$2"
  shift 2

  local stderr_file
  stderr_file="$(mktemp "${TMPDIR:-/tmp}/settingfiles-step-stderr.XXXXXX")" || {
    print -r -- "FAIL	${step_name}	stderr 一時ファイル作成に失敗" >> "$results_file"
    return 0
  }

  "$@" 2> >(tee "$stderr_file" >&2)
  local step_status=$?

  if (( step_status == 0 )); then
    print -r -- "PASS	${step_name}" >> "$results_file"
  else
    # 既存ステップの多くは "Error: ..." 形式で失敗理由を stderr に出す
    # （例: _herdr_validate_staged_json）ため、その1行を要約として拾う。
    # 無ければ終了コードだけを要約にする。
    local error_line
    error_line="$(grep -m1 '^Error:' "$stderr_file" 2>/dev/null || true)"
    if [[ -z "$error_line" ]]; then
      error_line="(終了コード ${step_status})"
    fi
    print -r -- "FAIL	${step_name}	${error_line}" >> "$results_file"
  fi

  trash "$stderr_file" 2>/dev/null || /bin/rm -f "$stderr_file" 2>/dev/null || true

  return 0
}

# results ファイルを集計してサマリを表示する。失敗が1件以上あれば非ゼロを返す。
function _settingfiles_step_summary() {
  local results_file="$1"

  if [[ ! -f "$results_file" ]]; then
    echo "Warning: step results file not found: $results_file" >&2
    return 0
  fi

  local pass_count=0
  local -a fail_lines=()
  local -a skip_lines=()
  local line line_status line_name line_reason

  while IFS=$'\t' read -r line_status line_name line_reason; do
    [[ -z "$line_status" ]] && continue
    if [[ "$line_status" == "PASS" ]]; then
      (( pass_count++ ))
    elif [[ "$line_status" == "SKIP" ]]; then
      skip_lines+=("$line_name")
    else
      fail_lines+=("${line_name}: ${line_reason}")
    fi
  done < "$results_file"

  local fail_count=${#fail_lines[@]}
  local skip_count=${#skip_lines[@]}

  echo "=================================================="
  if (( skip_count > 0 )); then
    echo " mac/update 完了: ${pass_count} 成功 / ${fail_count} 失敗 / ${skip_count} スキップ"
  else
    echo " mac/update 完了: ${pass_count} 成功 / ${fail_count} 失敗"
  fi
  if (( skip_count > 0 )); then
    echo "--------------------------------------------------"
    local skip_line
    for skip_line in "${skip_lines[@]}"; do
      echo " - ${skip_line} (スキップ)"
    done
  fi
  if (( fail_count > 0 )); then
    echo "--------------------------------------------------"
    local fail_line
    for fail_line in "${fail_lines[@]}"; do
      echo " ✗ ${fail_line}"
    done
  fi
  echo "=================================================="

  (( fail_count == 0 ))
}

function untap_stale_homebrew_taps() {
  local stale_taps=(
    "aku11i/tap"
    "dwarvesf/tap"
    "dwarvesf/homebrew-tap"
  )

  local stale_tap
  for stale_tap in "${stale_taps[@]}"; do
    if HOMEBREW_NO_AUTO_UPDATE=1 brew tap | /usr/bin/grep -Fxq "$stale_tap"; then
      HOMEBREW_NO_AUTO_UPDATE=1 brew untap "$stale_tap"
    fi
  done
}

# 「不要」と答えた VSCode 拡張 ID の記録先（untracked な state 領域）。
function _vscode_extension_sync_ignore_file() {
  print -r -- "${SETTINGFILES_VSCODE_EXTENSION_IGNORE_FILE:-${XDG_STATE_HOME:-$HOME/.local/state}/SettingFiles/vscode-extension-ignored.txt}"
}

# 引数2以降の拡張 ID を小文字化して ignore ファイルへ追記する（既記載は重複させない）。
function _vscode_extension_sync_record_ignored() {
  local ignored_file="$1"
  shift

  /bin/mkdir -p "${ignored_file:h}" || return 1
  [[ -f "$ignored_file" ]] || : >| "$ignored_file" || return 1

  local extension_id
  for extension_id in "$@"; do
    extension_id="${extension_id:l}"
    /usr/bin/grep -Fxq -- "$extension_id" "$ignored_file" || print -r -- "$extension_id" >> "$ignored_file"
  done
}

# モード plan: Brewfile 未記載の有効拡張 ID を1行1件で stdout に出す（集計は stderr）。
# モード apply: 引数7以降の採用 ID だけを Brewfile 内の vscode 行へソート挿入した結果を candidate に書く。
# 引数: mode brewfile candidate installed_file disabled_file ignored_file reprompt(0|1) [accepted_id...]
function _vscode_extension_sync_node() {
  node - "$@" <<'NODE'
const fs = require("fs");

const [mode, brewfile, candidate, installedFile, disabledFile, ignoredFile, reprompt, ...acceptedArgs] =
  process.argv.slice(2);
const content = fs.readFileSync(brewfile, "utf8");

const normalize = (value) => String(value).trim().toLowerCase();
const unique = (values) => [...new Set(values.filter(Boolean))];
const readLines = (file) => {
  try {
    return fs.readFileSync(file, "utf8").split(/\r?\n/);
  } catch {
    return [];
  }
};

const hasFinalNewline = content.endsWith("\n");
const lines = hasFinalNewline ? content.slice(0, -1).split("\n") : content.split("\n");
const vscodePattern = /^vscode\s+"([^"]+)"/;
const existing = [];
const vscodeIndexes = [];

lines.forEach((line, index) => {
  const match = line.match(vscodePattern);
  if (!match) return;
  existing.push(match[1]);
  vscodeIndexes.push(index);
});

const existingLower = new Set(existing.map(normalize));

if (mode === "plan") {
  const installed = unique(readLines(installedFile).map(normalize));

  const disabled = new Set();
  for (const raw of readLines(disabledFile)) {
    if (!raw.trim()) continue;
    try {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        for (const item of parsed) {
          if (item && item.id) disabled.add(normalize(item.id));
        }
      }
    } catch {
      // Ignore unknown state rows; only the disabled extension JSON arrays matter.
    }
  }

  // 再確認モード(reprompt=1)では「不要」記録を無視して全候補を聞き直す。
  const ignored = reprompt === "1" ? new Set() : new Set(readLines(ignoredFile).map(normalize).filter(Boolean));

  const additions = installed
    .filter((id) => !disabled.has(id) && !existingLower.has(id) && !ignored.has(id))
    .sort((a, b) => a.localeCompare(b));

  console.error(`Installed VSCode extensions: ${installed.length}`);
  console.error(`Globally disabled VSCode extensions: ${[...disabled].sort().join(", ") || "none"}`);
  console.error(`Ignored VSCode extensions: ${ignored.size}`);
  for (const id of additions) console.log(id);
} else if (mode === "apply") {
  const additions = unique(acceptedArgs.map(normalize))
    .filter((id) => !existingLower.has(id))
    .sort((a, b) => a.localeCompare(b));

  let outputLines = lines;
  if (additions.length > 0) {
    const vscodeLines = [...existing, ...additions]
      .sort((a, b) => normalize(a).localeCompare(normalize(b)))
      .map((id) => `vscode "${id}"`);

    if (vscodeIndexes.length > 0) {
      const firstVscodeIndex = vscodeIndexes[0];
      outputLines = [];
      lines.forEach((line, index) => {
        if (index === firstVscodeIndex) outputLines.push(...vscodeLines);
        if (!vscodePattern.test(line)) outputLines.push(line);
      });
    } else {
      const masIndex = lines.findIndex((line) => /^mas\s+"/.test(line));
      const insertIndex = masIndex === -1 ? lines.length : masIndex;
      outputLines = [...lines];
      outputLines.splice(insertIndex, 0, ...vscodeLines, "");
    }
  }

  fs.writeFileSync(candidate, outputLines.join("\n") + (hasFinalNewline ? "\n" : ""));
} else {
  console.error(`unknown mode: ${mode}`);
  process.exit(2);
}
NODE
}

function sync_enabled_vscode_extensions_to_brewfile() {
  local brewfile="${1:-${Repo}mac/Brewfile}"
  local state_db="${HOME}/Library/Application Support/Code/User/globalStorage/state.vscdb"

  if [[ ! -f "$brewfile" ]]; then
    echo "Warning: Brewfile not found, skipping VSCode extension sync: $brewfile" >&2
    return 0
  fi

  if ! command -v code >/dev/null 2>&1; then
    echo "Warning: code command not found, skipping VSCode extension sync." >&2
    return 0
  fi

  if ! command -v sqlite3 >/dev/null 2>&1; then
    echo "Warning: sqlite3 command not found, skipping VSCode extension sync." >&2
    return 0
  fi

  if ! command -v node >/dev/null 2>&1; then
    echo "Warning: node command not found, skipping VSCode extension sync." >&2
    return 0
  fi

  if [[ ! -f "$state_db" ]]; then
    echo "Warning: VSCode state database not found, skipping VSCode extension sync: $state_db" >&2
    return 0
  fi

  local candidate installed_file disabled_file
  candidate="$(mktemp "${TMPDIR:-/tmp}/settingfiles_brewfile_vscode_candidate_XXXXXX")" || return 1
  installed_file="$(mktemp "${TMPDIR:-/tmp}/settingfiles_vscode_installed_XXXXXX")" || {
    /bin/rm -f "$candidate"
    return 1
  }
  disabled_file="$(mktemp "${TMPDIR:-/tmp}/settingfiles_vscode_disabled_XXXXXX")" || {
    /bin/rm -f "$candidate" "$installed_file"
    return 1
  }

  if ! /bin/cp -p "$brewfile" "$candidate"; then
    echo "Warning: failed to prepare VSCode extension sync candidate, skipping." >&2
    /bin/rm -f "$candidate" "$installed_file" "$disabled_file"
    return 0
  fi

  if ! code --list-extensions >| "$installed_file"; then
    echo "Warning: failed to list VSCode extensions, skipping VSCode extension sync." >&2
    /bin/rm -f "$candidate" "$installed_file" "$disabled_file"
    return 0
  fi

  if ! sqlite3 "$state_db" "select value from ItemTable where key in ('extensionsIdentifiers/disabled', 'vscode/extensionsIdentifiers/disabled');" >| "$disabled_file"; then
    echo "Warning: failed to read VSCode disabled extension state, skipping VSCode extension sync." >&2
    /bin/rm -f "$candidate" "$installed_file" "$disabled_file"
    return 0
  fi

  local ignored_file reprompt=0
  ignored_file="$(_vscode_extension_sync_ignore_file)"
  _diff_review_reprompt_enabled && reprompt=1

  local plan_output
  plan_output="$(_vscode_extension_sync_node plan "$brewfile" "$candidate" "$installed_file" "$disabled_file" "$ignored_file" "$reprompt")" || {
    echo "Warning: failed to build VSCode extension sync candidate, skipping." >&2
    /bin/rm -f "$candidate" "$installed_file" "$disabled_file"
    return 0
  }
  /bin/rm -f "$installed_file" "$disabled_file"

  local -a candidates=(${(f)plan_output})
  if (( ${#candidates} == 0 )); then
    echo "✓ Brewfile already contains all enabled VSCode extensions."
    /bin/rm -f "$candidate"
    return 0
  fi

  local green="" red="" reset=""
  if [[ -t 1 && -z "${NO_COLOR:-}" ]]; then
    green=$'\e[32m'
    red=$'\e[31m'
    reset=$'\e[0m'
  fi

  # 先に全候補を一覧表示して一括/個別を選ばせ、個別なら1件ずつ採否を聞く。
  # 入力は行単位（Enter確定）。入力が尽きた（EOF）場合は何も追加しない。
  local -a accepted=() rejected=()
  local candidate_id reply bulk_action="" mode=""
  local total=${#candidates} index=0
  echo ""
  echo "=== VSCode拡張のBrewfile追加候補 (${total}件) ==="
  for candidate_id in "${candidates[@]}"; do
    print -r -- "${green}+ vscode \"${candidate_id}\"${reset}"
  done
  echo ""
  _start_prompt_wait_notification "VSCode拡張のBrewfile追加確認 (${total}件)" "confirm-prompt"
  while true; do
    print -rn -- "[a]全部追加 [n]全部不要(次回から聞かない) [s]全部スキップ(今回だけ) [i]個別に確認 > "
    if ! read -u 0 -r reply; then
      reply=s
    fi
    reply="${reply//[[:space:]]/}"
    case "${reply:l}" in
      a) accepted=("${candidates[@]}"); mode=bulk; break ;;
      n) rejected=("${candidates[@]}"); mode=bulk; break ;;
      s) mode=bulk; break ;;
      i) mode=each; break ;;
      *) echo "  a / n / s / i のいずれかを入力してください" ;;
    esac
  done
  if [[ "$mode" == each ]]; then
    for candidate_id in "${candidates[@]}"; do
      index=$(( index + 1 ))
      case "$bulk_action" in
        add) accepted+=("$candidate_id"); continue ;;
        skip) continue ;;
      esac
      while true; do
        print -r -- "[${index}/${total}] ${green}+ vscode \"${candidate_id}\"${reset}"
        print -rn -- "  [y]追加 [n]不要(次回から聞かない) [s]今回スキップ [a]残り全部追加 [q]残り全部スキップ > "
        if ! read -u 0 -r reply; then
          reply=q
        fi
        reply="${reply//[[:space:]]/}"
        case "${reply:l}" in
          y) accepted+=("$candidate_id"); break ;;
          n) rejected+=("$candidate_id"); break ;;
          s) break ;;
          a) accepted+=("$candidate_id"); bulk_action=add; break ;;
          q) bulk_action=skip; break ;;
          *) echo "  y / n / s / a / q のいずれかを入力してください" ;;
        esac
      done
    done
  fi
  _finish_prompt_wait_notification

  local accepted_id rejected_id
  echo "--- 結果 ---"
  for accepted_id in "${accepted[@]}"; do
    print -r -- "${green}+ vscode \"${accepted_id}\"${reset}"
  done
  for rejected_id in "${rejected[@]}"; do
    print -r -- "${red}- vscode \"${rejected_id}\" (不要として記録)${reset}"
  done

  if (( ${#rejected} > 0 )); then
    _vscode_extension_sync_record_ignored "$ignored_file" "${rejected[@]}"
  fi

  if (( ${#accepted} == 0 )); then
    echo "Skipped: $brewfile"
    /bin/rm -f "$candidate"
    return 0
  fi

  if ! _vscode_extension_sync_node apply "$brewfile" "$candidate" "$installed_file" "$disabled_file" "$ignored_file" "$reprompt" "${accepted[@]}" >/dev/null; then
    echo "Warning: failed to apply VSCode extension selection, Brewfile unchanged." >&2
    /bin/rm -f "$candidate"
    return 0
  fi

  echo "/bin/cp \"$candidate\" \"$brewfile\""
  /bin/cp "$candidate" "$brewfile"
  local copy_status=$?
  /bin/rm -f "$candidate"
  return $copy_status
}

# herdr の公式 SKILL.md (AI がherdrのCLIを操作するためのスキル)を upstream から取り込む。
# 差分があれば repo 内ファイルを上書きするが git add はしない — コミット判断は
# 人間が `git diff` でレビューしてから行う。取得失敗時は既存ファイルを保護し、
# update 全体を止めないよう常に rc=0 で返す(best-effort)。
function sync_herdr_skill() {
  local repo_root="${1:-$Repo}"
  local skill_path="${repo_root%/}/ai/common/skills/herdr/SKILL.md"
  local upstream_url="https://raw.githubusercontent.com/ogulcancelik/herdr/master/SKILL.md"
  local tmp_file

  if ! command -v curl >/dev/null 2>&1; then
    echo "Warning: herdr skill sync skipped — curl not found" >&2
    return 0
  fi

  if [[ ! -f "$skill_path" ]]; then
    echo "Warning: herdr skill sync skipped — managed skill file is missing: $skill_path" >&2
    return 0
  fi

  tmp_file="$(mktemp "${TMPDIR:-/tmp}/herdr-skill-sync.XXXXXX")" || {
    echo "Warning: herdr skill sync skipped — failed to create temp file" >&2
    return 0
  }

  # コマンド置換 $(...) は末尾改行を剥がしてしまうため、curl の出力は直接
  # ファイルへリダイレクトして末尾改行を含めた完全な内容を保持する。
  # 改行のみの応答も実質空とみなし、-s (サイズ0判定) ではなく中身の有無で判定する。
  if ! curl -fsSL "$upstream_url" >"$tmp_file" 2>/dev/null || [[ -z "$(<"$tmp_file")" ]]; then
    echo "Warning: herdr skill sync skipped — failed to fetch $upstream_url" >&2
    /bin/rm -f "$tmp_file"
    return 0
  fi

  if cmp -s "$tmp_file" "$skill_path"; then
    echo "herdr skill: up to date"
    /bin/rm -f "$tmp_file"
    return 0
  fi

  /bin/cp "$tmp_file" "$skill_path"
  /bin/rm -f "$tmp_file"
  echo "herdr skill UPDATED from upstream — review with 'git diff' before committing: $skill_path"
  return 0
}

# genshijin の常時有効化ルールを upstream から同期する。差分は作業ツリーに残し、
# 取得失敗時は既存の検証済みルールを維持して update を継続する。
function sync_genshijin_rule() {
  local repo_root="${1:-$Repo}"
  local rule_path="${repo_root%/}/ai/common/genshijin-activate.md"
  local upstream_url="https://raw.githubusercontent.com/InterfaceX-co-jp/genshijin/main/rules/genshijin-activate.md"
  local tmp_file

  if ! command -v curl >/dev/null 2>&1; then
    echo "Warning: genshijin rule sync skipped — curl not found" >&2
    return 0
  fi

  if [[ ! -f "$rule_path" ]]; then
    echo "Warning: genshijin rule sync skipped — managed rule file is missing: $rule_path" >&2
    return 0
  fi

  tmp_file="$(mktemp "${TMPDIR:-/tmp}/genshijin-rule-sync.XXXXXX")" || {
    echo "Warning: genshijin rule sync skipped — failed to create temp file" >&2
    return 0
  }

  if ! curl -fsSL "$upstream_url" >"$tmp_file" 2>/dev/null || [[ -z "$(<"$tmp_file")" ]]; then
    echo "Warning: genshijin rule sync skipped — failed to fetch $upstream_url" >&2
    /bin/rm -f "$tmp_file"
    return 0
  fi

  if ! /usr/bin/grep -Fq "原始人のように簡潔に返答せよ" "$tmp_file"; then
    echo "Warning: genshijin rule sync skipped — upstream content was unexpected" >&2
    /bin/rm -f "$tmp_file"
    return 0
  fi

  if cmp -s "$tmp_file" "$rule_path"; then
    echo "genshijin rule: up to date"
    /bin/rm -f "$tmp_file"
    return 0
  fi

  /bin/cp "$tmp_file" "$rule_path"
  /bin/rm -f "$tmp_file"
  echo "genshijin rule UPDATED from upstream — review with 'git diff' before committing: $rule_path"
  return 0
}

function setup_ai_skills() {
  local dest_dir="$1"
  shift

  mkdir -p "$dest_dir"

  local skills_root skill_dir skill_name
  for skills_root in "$@"; do
    if [[ ! -d "$skills_root" ]]; then
      continue
    fi

    for skill_dir in "${skills_root}"/*(-/N); do
      skill_name=$(basename "$skill_dir")
      make_symlink "$skill_dir" "${dest_dir}/${skill_name}"
    done
  done
}

function setup_ai_pr_tools() {
  local source_dir="${Repo}shell/common/pr"
  local dest_bin="$HOME/.config/ai-pr/bin"
  local file

  if [[ -d "$dest_bin" && ! -L "$dest_bin" ]]; then
    for file in "${source_dir}"/*.sh(N) "${source_dir}"/*.py(N); do
      if [[ -f "$file" ]]; then
        make_symlink "$file" "${dest_bin}/$(basename "$file")"
      fi
    done
    return
  fi

  make_symlink "$source_dir" "$dest_bin"
}

# Codex の共通プロンプトとローカル設定を _AGENTS.md に連結する
function generate_codex_agents() {
  { /bin/cat "${Repo}ai/common/prompt_base.md"; echo; /bin/cat "${Repo}ai/codex/codex_base.md"; } > "${Repo}ai/codex/_AGENTS.md"
}

# pr-review-subagents のレビュアー定義を共有フラグメントから生成する
# 生成物: ai/claude/agents/pr-reviewer-*.md, ai/gemini/agents/pr-reviewer-*.md, ai/codex/agents/pr_reviewer_*.toml
# 編集は ai/common/pr_review_subagents/ と ai/<platform>/agents_src/ へ（生成物は編集しない）
function generate_pr_reviewer_agents() {
  local platform="$1"
  local common="${Repo}ai/common/pr_review_subagents"
  local src="${Repo}ai/${platform}/agents_src"
  local notice="GENERATED FILE - do not edit. Sources: ai/common/pr_review_subagents/, ai/${platform}/agents_src/. Regen: mac/updates/${platform}.sh."
  local dim out

  for dim in bugs security design history tests performance claims; do
    case "$platform" in
      claude | gemini)
        out="${Repo}ai/${platform}/agents/pr-reviewer-${dim}.md"
        {
          # 実行時トークンを消費しないよう、注釈は本文ではなく frontmatter 内の YAML コメントに埋め込む
          awk -v notice="$notice" 'NR > 1 && /^---$/ && !done { print "# " notice; done = 1 } { print }' "${src}/head_${dim}.md"
          echo
          /bin/cat "${common}/intro_${dim}.md"
          echo
          /bin/cat "${src}/rules_${dim}.md"
          /bin/cat "${src}/rules_common.md"
          echo
          /bin/cat "${common}/format_${dim}.md"
        } > "$out"
        ;;
      codex)
        out="${Repo}ai/codex/agents/pr_reviewer_${dim}.toml"
        # 本文は TOML の ''' リテラル文字列に埋め込むため、フラグメントに ''' が混入したら生成を失敗させる
        if /usr/bin/grep -q "'''" "${common}/intro_${dim}.md" "${common}/format_${dim}.md" "${src}/rules_${dim}.md" "${src}/rules_common.md"; then
          echo "Error: ''' found in pr_reviewer_${dim} fragments; it would break the TOML literal string." >&2
          return 1
        fi
        {
          printf '# %s\n' "$notice"
          /bin/cat "${src}/head_${dim}.toml"
          /bin/cat "${common}/intro_${dim}.md"
          echo
          /bin/cat "${src}/rules_${dim}.md"
          /bin/cat "${src}/rules_common.md"
          echo
          /bin/cat "${common}/format_${dim}.md"
          printf "'''\n"
        } > "$out"
        ;;
      *)
        echo "Error: unknown platform '${platform}' for generate_pr_reviewer_agents." >&2
        return 1
        ;;
    esac
  done
}

# pr-review-subagents の敵対的検証エージェント定義を共有フラグメントから生成する
# 生成物: ai/claude/agents/pr-review-verifier.md, ai/gemini/agents/pr-review-verifier.md, ai/codex/agents/pr_review_verifier.toml
# 編集は ai/common/pr_review_subagents/verifier_core.md と ai/<platform>/agents_src/pr_review_verify/ へ（生成物は編集しない）
function generate_pr_review_verifier_agents() {
  local platform="$1"
  local core="${Repo}ai/common/pr_review_subagents/verifier_core.md"
  local src="${Repo}ai/${platform}/agents_src/pr_review_verify"
  local notice="GENERATED FILE - do not edit. Sources: ai/common/pr_review_subagents/verifier_core.md, ai/${platform}/agents_src/pr_review_verify/. Regen: mac/updates/${platform}.sh."
  local out

  case "$platform" in
    claude | gemini)
      out="${Repo}ai/${platform}/agents/pr-review-verifier.md"
      {
        # 実行時トークンを消費しないよう、注釈は本文ではなく frontmatter 内の YAML コメントに埋め込む
        awk -v notice="$notice" 'NR > 1 && /^---$/ && !done { print "# " notice; done = 1 } { print }' "${src}/head_verifier.md"
        echo
        /bin/cat "$core"
      } > "$out"
      ;;
    codex)
      out="${Repo}ai/codex/agents/pr_review_verifier.toml"
      # 本文は TOML の ''' リテラル文字列に埋め込むため、フラグメントに ''' が混入したら生成を失敗させる
      if /usr/bin/grep -q "'''" "$core"; then
        echo "Error: ''' found in pr_review_verifier fragment; it would break the TOML literal string." >&2
        return 1
      fi
      {
        printf '# %s\n' "$notice"
        /bin/cat "${src}/head_verifier.toml"
        /bin/cat "$core"
        printf "'''\n"
      } > "$out"
      ;;
    *)
      echo "Error: unknown platform '${platform}' for generate_pr_review_verifier_agents." >&2
      return 1
      ;;
  esac
}

# config-audit の監査エージェント定義を共有フラグメントから生成する
# 生成物: ai/claude/agents/config-auditor-*.md, ai/gemini/agents/config-auditor-*.md, ai/codex/agents/config_auditor_*.toml
# 編集は ai/common/config_audit_subagents/ と ai/<platform>/agents_src/config_audit/ へ（生成物は編集しない）
function generate_config_auditor_agents() {
  local platform="$1"
  local common="${Repo}ai/common/config_audit_subagents"
  local src="${Repo}ai/${platform}/agents_src/config_audit"
  local notice="GENERATED FILE - do not edit. Sources: ai/common/config_audit_subagents/, ai/${platform}/agents_src/config_audit/. Regen: mac/updates/${platform}.sh."
  local dim out

  for dim in default conflict overlap patch ambiguity concise; do
    case "$platform" in
      claude | gemini)
        out="${Repo}ai/${platform}/agents/config-auditor-${dim}.md"
        {
          # 実行時トークンを消費しないよう、注釈は本文ではなく frontmatter 内の YAML コメントに埋め込む
          awk -v notice="$notice" 'NR > 1 && /^---$/ && !done { print "# " notice; done = 1 } { print }' "${src}/head_${dim}.md"
          echo
          /bin/cat "${common}/intro_${dim}.md"
          echo
          /bin/cat "${common}/rules_common.md"
          echo
          /bin/cat "${common}/format_${dim}.md"
        } > "$out"
        ;;
      codex)
        out="${Repo}ai/codex/agents/config_auditor_${dim}.toml"
        # 本文は TOML の ''' リテラル文字列に埋め込むため、フラグメントに ''' が混入したら生成を失敗させる
        if /usr/bin/grep -q "'''" "${common}/intro_${dim}.md" "${common}/rules_common.md" "${common}/format_${dim}.md"; then
          echo "Error: ''' found in config_auditor_${dim} fragments; it would break the TOML literal string." >&2
          return 1
        fi
        {
          printf '# %s\n' "$notice"
          /bin/cat "${src}/head_${dim}.toml"
          /bin/cat "${common}/intro_${dim}.md"
          echo
          /bin/cat "${common}/rules_common.md"
          echo
          /bin/cat "${common}/format_${dim}.md"
          printf "'''\n"
        } > "$out"
        ;;
      *)
        echo "Error: unknown platform '${platform}' for generate_config_auditor_agents." >&2
        return 1
        ;;
    esac
  done
}

# audit-fix の設計/実装サブエージェント定義を共有フラグメントから生成する（Claude / Codex / Gemini）
# 生成物: ai/{claude,gemini}/agents/audit-fix-{designer,implementer,considerer}.md,
#         ai/codex/agents/audit_fix_{designer,implementer,considerer}.toml
# review-fix と違い Claude 側も生成する: モデルをロールごとに固定するのが分離の目的で、
# 実行時にロールコアを読む方式では呼び出し元のモデルを継承してしまう
# 編集は ai/common/audit_fix_subagents/ と ai/<platform>/agents_src/audit_fix/ へ（生成物は編集しない）
function generate_audit_fix_agents() {
  local platform="$1"
  local common="${Repo}ai/common/audit_fix_subagents"
  local src="${Repo}ai/${platform}/agents_src/audit_fix"
  local notice="GENERATED FILE - do not edit. Sources: ai/common/audit_fix_subagents/, ai/${platform}/agents_src/audit_fix/. Regen: mac/updates/${platform}.sh."
  local role out

  for role in designer implementer considerer; do
    case "$platform" in
      claude | gemini)
        out="${Repo}ai/${platform}/agents/audit-fix-${role}.md"
        {
          # 実行時トークンを消費しないよう、注釈は本文ではなく frontmatter 内の YAML コメントに埋め込む
          awk -v notice="$notice" 'NR > 1 && /^---$/ && !done { print "# " notice; done = 1 } { print }' "${src}/head_${role}.md"
          echo
          /bin/cat "${common}/${role}_core.md"
        } > "$out"
        ;;
      codex)
        out="${Repo}ai/codex/agents/audit_fix_${role}.toml"
        # 本文は TOML の ''' リテラル文字列に埋め込むため、フラグメントに ''' が混入したら生成を失敗させる
        if /usr/bin/grep -q "'''" "${common}/${role}_core.md"; then
          echo "Error: ''' found in audit_fix_${role} fragment; it would break the TOML literal string." >&2
          return 1
        fi
        {
          printf '# %s\n' "$notice"
          /bin/cat "${src}/head_${role}.toml"
          /bin/cat "${common}/${role}_core.md"
          printf "'''\n"
        } > "$out"
        ;;
      *)
        echo "Error: unknown platform '${platform}' for generate_audit_fix_agents." >&2
        return 1
        ;;
    esac
  done
}

# review-fix の設計/実装サブエージェント定義を共有フラグメントから生成する（Codex のみ; Claude はサブエージェント自身が実行時にロールコアを読む）
# 生成物: ai/codex/agents/review_fix_{designer,implementer}.toml
# 編集は ai/common/review_fix_subagents/ と ai/codex/agents_src/review_fix/ へ（生成物は編集しない）
function generate_review_fix_agents() {
  local common="${Repo}ai/common/review_fix_subagents"
  local src="${Repo}ai/codex/agents_src/review_fix"
  local notice="GENERATED FILE - do not edit. Sources: ai/common/review_fix_subagents/, ai/codex/agents_src/review_fix/. Regen: mac/updates/codex.sh."
  local role out

  for role in designer implementer; do
    out="${Repo}ai/codex/agents/review_fix_${role}.toml"
    # 本文は TOML の ''' リテラル文字列に埋め込むため、フラグメントに ''' が混入したら生成を失敗させる
    if /usr/bin/grep -q "'''" "${common}/${role}_core.md"; then
      echo "Error: ''' found in review_fix_${role} fragment; it would break the TOML literal string." >&2
      return 1
    fi
    {
      printf '# %s\n' "$notice"
      /bin/cat "${src}/head_${role}.toml"
      /bin/cat "${common}/${role}_core.md"
      printf "'''\n"
    } > "$out"
  done
}

# 共有コアスキルの SKILL.md を skill_head.md + ai/common のコア群 (+ skill_tail.md があれば) の連結で生成する
# 引数: <skillsディレクトリ> <entries...>  entry形式: <skill名>:<ai/common からのコア相対パス（スペース区切りで複数可、記載順に連結）>
# コアが正典スキル（例: skills/write-tests/SKILL.md）の場合は先頭の YAML frontmatter を除去して本文だけを連結する。
# frontmatter を持たない通常のコアファイルに対しては no-op。
# 生成物: <skillsディレクトリ>/<skill名>/SKILL.md（編集はソースへ、生成物は編集しない）
function generate_core_skills() {
  local skills_dir="$1"
  shift
  local entry skill_dir core

  for entry in "$@"; do
    skill_dir="${skills_dir}/${entry%%:*}"
    {
      /bin/cat "${skill_dir}/skill_head.md"
      for core in ${(s: :)${entry#*:}}; do
        echo
        /usr/bin/awk 'NR==1 && $0=="---" {fm=1; next} fm==1 && $0=="---" {fm=0; next} fm!=1 {print}' "${Repo}ai/common/${core}"
      done
      if [[ -f "${skill_dir}/skill_tail.md" ]]; then
        echo
        /bin/cat "${skill_dir}/skill_tail.md"
      fi
    } > "${skill_dir}/SKILL.md"
  done
}

# 単一の真実源: generated shared-core スキルの <skill名>:<コアパス> エントリ一覧。
# generate_codex_skills / generate_gemini_skills / verify_ai_skill_generation_idempotency が
# 全てここから読む。新規スキルを shared-core 化するときはこの2配列に追記するだけでよく、
# 生成物パスの列挙（旧 verify_ai_skill_generation_idempotency のハードコード配列）は不要。
CODEX_CORE_SKILL_ENTRIES=(
  "pr-review:pr_review_core.md pr_review_scope.md pr_review_verify.md pr_review_finding_format.md"
  "pr-comment-review:pr_comment_review_core.md"
  "pr-comment-implement:pr_comment_implement_core.md"
  "pr-body:pr_body_core.md pr_body_format.md"
  "pr-comment-post:pr_comment_post_core.md pr_post_mechanics_core.md"
  "pr-create-by-branch:pr_create_by_branch_core.md pr_body_format.md"
  "pr-review-subagents:pr_review_subagents/orchestrator_core.md pr_review_scope.md pr_review_verify.md pr_review_finding_format.md"
  "config-audit:config_audit_subagents/orchestrator_core.md"
  "audit-fix:audit_fix_core.md"
  "review-merge:review_merge_core.md"
  "review-post:review_post_core.md pr_post_mechanics_core.md"
  "review-fix:review_fix_core.md"
)

GEMINI_CORE_SKILL_ENTRIES=(
  "fact-based:fact_based_core.md"
  "write-tests:skills/write-tests/SKILL.md"
)

function generate_codex_skills() {
  generate_core_skills "${Repo}ai/codex/skills" "${CODEX_CORE_SKILL_ENTRIES[@]}"
}

function generate_gemini_skills() {
  generate_core_skills "${Repo}ai/gemini/skills" "${GEMINI_CORE_SKILL_ENTRIES[@]}"
}

function generate_ai_skills() {
  generate_codex_skills && generate_gemini_skills
}

# generator を2回実行し、指定された生成物の SHA-256 が変化しないことを検証する。
# 引数: <generator関数名> <生成物パス...>
function verify_generator_idempotency() {
  local generator_name="${1:-}"
  shift 2>/dev/null || true

  if [[ -z "$generator_name" || "$#" -eq 0 ]]; then
    echo "Error: usage: verify_generator_idempotency <generator-function> <output-path...>" >&2
    return 2
  fi
  if ! typeset -f "$generator_name" >/dev/null; then
    echo "Error: generator function not found: $generator_name" >&2
    return 2
  fi

  local output_count="$#"
  local generated_file hash_line file_hash exit_code
  local mismatch_count=0
  typeset -A before_hashes

  "$generator_name"
  exit_code=$?
  if (( exit_code != 0 )); then
    echo "Error: generator failed on first pass: $generator_name" >&2
    return "$exit_code"
  fi

  for generated_file in "$@"; do
    if [[ ! -f "$generated_file" ]]; then
      echo "Error: generated output not found after first pass: $generated_file" >&2
      return 1
    fi
    hash_line="$(shasum -a 256 "$generated_file")"
    exit_code=$?
    if (( exit_code != 0 )); then
      echo "Error: failed to hash generated output: $generated_file" >&2
      return "$exit_code"
    fi
    if [[ -z "$hash_line" ]]; then
      echo "Error: failed to hash generated output: $generated_file" >&2
      return 1
    fi
    file_hash="${hash_line%% *}"
    before_hashes[$generated_file]="$file_hash"
  done

  "$generator_name"
  exit_code=$?
  if (( exit_code != 0 )); then
    echo "Error: generator failed on second pass: $generator_name" >&2
    return "$exit_code"
  fi

  for generated_file in "$@"; do
    if [[ ! -f "$generated_file" ]]; then
      echo "Error: generated output not found after second pass: $generated_file" >&2
      return 1
    fi
    hash_line="$(shasum -a 256 "$generated_file")"
    exit_code=$?
    if (( exit_code != 0 )); then
      echo "Error: failed to hash generated output: $generated_file" >&2
      return "$exit_code"
    fi
    if [[ -z "$hash_line" ]]; then
      echo "Error: failed to hash generated output: $generated_file" >&2
      return 1
    fi
    file_hash="${hash_line%% *}"
    if [[ "${before_hashes[$generated_file]}" != "$file_hash" ]]; then
      echo "Error: generated output changed on second pass: $generated_file" >&2
      mismatch_count=$((mismatch_count + 1))
    fi
  done

  if (( mismatch_count != 0 )); then
    return 1
  fi
  echo "Verified idempotent generation for ${output_count} output(s)."
}

function verify_ai_skill_generation_idempotency() {
  local generated_files=()
  local entry

  for entry in "${CODEX_CORE_SKILL_ENTRIES[@]}"; do
    generated_files+=("${Repo}ai/codex/skills/${entry%%:*}/SKILL.md")
  done
  for entry in "${GEMINI_CORE_SKILL_ENTRIES[@]}"; do
    generated_files+=("${Repo}ai/gemini/skills/${entry%%:*}/SKILL.md")
  done

  verify_generator_idempotency generate_ai_skills "${generated_files[@]}"
}

function verify_review_fix_agent_generation_idempotency() {
  verify_generator_idempotency generate_review_fix_agents \
    "${Repo}ai/codex/agents/review_fix_designer.toml" \
    "${Repo}ai/codex/agents/review_fix_implementer.toml"
}

# 全プラットフォームの audit-fix サブエージェントを一括生成する（冪等性検証用ラッパー）
function generate_audit_fix_agents_all() {
  local platform
  for platform in claude gemini codex; do
    generate_audit_fix_agents "$platform" || return 1
  done
}

function verify_audit_fix_agent_generation_idempotency() {
  verify_generator_idempotency generate_audit_fix_agents_all \
    "${Repo}ai/claude/agents/audit-fix-designer.md" \
    "${Repo}ai/claude/agents/audit-fix-implementer.md" \
    "${Repo}ai/claude/agents/audit-fix-considerer.md" \
    "${Repo}ai/gemini/agents/audit-fix-designer.md" \
    "${Repo}ai/gemini/agents/audit-fix-implementer.md" \
    "${Repo}ai/gemini/agents/audit-fix-considerer.md" \
    "${Repo}ai/codex/agents/audit_fix_designer.toml" \
    "${Repo}ai/codex/agents/audit_fix_implementer.toml" \
    "${Repo}ai/codex/agents/audit_fix_considerer.toml"
}

# 全プラットフォームの敵対的検証エージェントを一括生成する（冪等性検証用ラッパー）
function generate_pr_review_verifier_agents_all() {
  local platform
  for platform in claude gemini codex; do
    generate_pr_review_verifier_agents "$platform" || return 1
  done
}

function verify_pr_review_verifier_agent_generation_idempotency() {
  verify_generator_idempotency generate_pr_review_verifier_agents_all \
    "${Repo}ai/claude/agents/pr-review-verifier.md" \
    "${Repo}ai/gemini/agents/pr-review-verifier.md" \
    "${Repo}ai/codex/agents/pr_review_verifier.toml"
}

function require_ai_setup_command() {
  local command_name="$1"

  if ! command -v "$command_name" >/dev/null 2>&1; then
    echo "Error: $command_name is not installed or not on PATH." >&2
    return 1
  fi
}

function setup_obsidian_skills() {
  local skill_name canonical claude_path lock_file
  lock_file="${XDG_STATE_HOME:-$HOME/.local/state}/skills/.skill-lock.json"
  require_ai_setup_command npx || return 1
  require_ai_setup_command jq || return 1

  for skill_name in obsidian-cli obsidian-markdown; do
    canonical="$HOME/.agents/skills/$skill_name"
    claude_path="$HOME/.claude/skills/$skill_name"
    if [[ -e "$canonical" || -L "$canonical" ]]; then
      if [[ ! -d "$canonical" || -L "$canonical" ]] || ! jq -e --arg name "$skill_name" '.skills[$name].source == "obsidianmd/obsidian-skills"' "$lock_file" >/dev/null 2>&1; then
        echo "Error: unmanaged Obsidian skill: $canonical" >&2
        return 1
      fi
    fi
    if [[ -e "$claude_path" || -L "$claude_path" ]]; then
      if [[ ! -L "$claude_path" || "$(/bin/realpath "$claude_path" 2>/dev/null)" != "$(/bin/realpath "$canonical" 2>/dev/null)" ]]; then
        echo "Error: unmanaged Obsidian skill: $claude_path" >&2
        return 1
      fi
    fi
  done

  npx --yes skills add obsidianmd/obsidian-skills --skill obsidian-cli --skill obsidian-markdown --agent claude-code --agent codex --global --yes || return 1
  npx --yes skills update obsidian-cli obsidian-markdown --global --yes || return 1
}

