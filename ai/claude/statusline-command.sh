#!/bin/bash
# Claude Code status line — 2-line emoji layout with cost, rate limits, and worktree support

input=$(cat)

usagebar_statusline="$HOME/.claude/herdr-agent-usage-statusline.sh"
if [[ -L "$usagebar_statusline" && -f "$usagebar_statusline" ]]; then
  printf '%s' "$input" | /bin/bash "$usagebar_statusline" >/dev/null 2>&1 || true
fi

# Extract fields from JSON
model=$(echo "$input" | jq -r '.model.display_name // ""')
effort=$(echo "$input" | jq -r '.effort.level // ""')
ctx_used=$(echo "$input" | jq -r '.context_window.used_percentage // empty')
ctx_current=$(echo "$input" | jq -r '
  .context_window.current_usage as $cu |
  if $cu | type == "object" then
    (($cu.input_tokens // 0) +
     ($cu.cache_creation_input_tokens // 0) + ($cu.cache_read_input_tokens // 0)) | tostring
  else ($cu // empty | tostring)
  end
' 2>/dev/null)
ctx_tokens=$(echo "$input" | jq -r '.context_window.total_input_tokens // empty')
cost=$(echo "$input" | jq -r '.cost.total_cost_usd // empty')
duration_ms=$(echo "$input" | jq -r '.cost.total_duration_ms // empty')
cwd=$(echo "$input" | jq -r '.workspace.current_dir // .cwd // ""')
worktree_name=$(echo "$input" | jq -r '.worktree.name // ""')
branch=$(echo "$input" | jq -r '.worktree.branch // ""')

# worktree.branch はworktreeセッション限定フィールドなので、通常セッションではgitコマンドで取得
if [ -z "$branch" ]; then
  real_cwd="${cwd/#\~/$HOME}"
  if git -C "$real_cwd" --no-optional-locks rev-parse --git-dir >/dev/null 2>&1; then
    branch=$(git -C "$real_cwd" --no-optional-locks symbolic-ref --short HEAD 2>/dev/null \
             || git -C "$real_cwd" --no-optional-locks rev-parse --short HEAD 2>/dev/null)
  fi
fi
five_pct=$(echo "$input" | jq -r '.rate_limits.five_hour.used_percentage // empty')
five_resets=$(echo "$input" | jq -r '.rate_limits.five_hour.resets_at // empty')
seven_pct=$(echo "$input" | jq -r '.rate_limits.seven_day.used_percentage // empty')
seven_resets=$(echo "$input" | jq -r '.rate_limits.seven_day.resets_at // empty')

# Shorten home directory to ~
cwd="${cwd/#$HOME/\~}"

# Color helper: green <70%, yellow 70-89%, red 90%+
pct_color() {
  local pct=$1
  if [ "$pct" -ge 90 ]; then
    printf '\033[31m'
  elif [ "$pct" -ge 70 ]; then
    printf '\033[33m'
  else
    printf '\033[32m'
  fi
}

# Human-readable time from unix epoch resets_at
time_until() {
  local resets_at=$1
  local now
  now=$(date +%s)
  local diff=$((resets_at - now))
  if [ "$diff" -le 0 ]; then
    printf 'now'
    return
  fi
  local days=$((diff / 86400))
  local hours=$(( (diff % 86400) / 3600 ))
  local mins=$(( (diff % 3600) / 60 ))
  if [ "$days" -ge 1 ]; then
    printf '%dd%dh' "$days" "$hours"
  else
    printf '%dh%dm' "$hours" "$mins"
  fi
}

# Human-readable token count (e.g. 12.3k, 1M)
format_tokens() {
  local n=$1
  if [ "$n" -ge 1000000 ]; then
    printf '%.1fM' "$(echo "scale=1; $n / 1000000" | bc)"
  elif [ "$n" -ge 1000 ]; then
    printf '%.1fk' "$(echo "scale=1; $n / 1000" | bc)"
  else
    printf '%d' "$n"
  fi
}

# Human-readable duration from milliseconds
format_duration_ms() {
  local ms=$1
  local total_s=$((ms / 1000))
  local hours=$((total_s / 3600))
  local mins=$(( (total_s % 3600) / 60 ))
  local secs=$((total_s % 60))
  if [ "$hours" -ge 1 ]; then
    printf '%dh%dm' "$hours" "$mins"
  elif [ "$mins" -ge 1 ]; then
    printf '%dm%ds' "$mins" "$secs"
  else
    printf '%ds' "$secs"
  fi
}

# --- Line 1: Model | Context Cost Duration | Rate limits ---

# 🤖 Model (+ reasoning effort level, when the model supports it)
if [ -n "$model" ]; then
  if [ -n "$effort" ]; then
    printf '\033[34m🤖 %s (%s)\033[0m' "$model" "$effort"
  else
    printf '\033[34m🤖 %s\033[0m' "$model"
  fi
fi

printf ' |'

# 🧠 Context used — "12.3k / 300k (4%)"
# used_percentage は「入力トークン ÷ auto-compact窓」(組織設定等で context_window_size と異なる)。
# 分母は表示と同じ基準になるよう used_percentage から逆算する。逆算不能なら % のみ表示
ctx_window=""
used_tokens=""
if [ -n "$ctx_used" ]; then
  ctx_int=$(printf '%.0f' "$ctx_used")
  ctx_color=$(pct_color "$ctx_int")
  # input側トークン合計(current_usage) > total_input_tokens。output は % の基準外なので含めない
  if [ -n "$ctx_current" ] && [ "$ctx_current" != "0" ]; then
    used_tokens="$ctx_current"
  elif [ -n "$ctx_tokens" ]; then
    used_tokens="$ctx_tokens"
  fi
  if [ -n "$used_tokens" ] && [ "$used_tokens" -gt 0 ] 2>/dev/null; then
    ctx_window=$(awk -v t="$used_tokens" -v p="$ctx_used" 'BEGIN { if (p > 0) printf "%.0f", t * 100 / p }')
  fi
  if [ -n "$ctx_window" ] && [ "$ctx_window" -gt 0 ] 2>/dev/null; then
    printf " ${ctx_color}🧠 %s / %s (%s%%)\033[0m" "$(format_tokens "$used_tokens")" "$(format_tokens "$ctx_window")" "$ctx_int"
  else
    printf " ${ctx_color}🧠 %s%%\033[0m" "$ctx_int"
  fi
fi

# 💰 Cost (2 decimal places)
if [ -n "$cost" ]; then
  printf ' \033[97m💰 $%s\033[0m' "$(printf '%.2f' "$cost")"
fi

# ⏳ Duration
if [ -n "$duration_ms" ]; then
  dur_str=$(format_duration_ms "$duration_ms")
  printf ' \033[90m⏳ %s\033[0m' "$dur_str"
fi

# Rate limits section
if [ -n "$five_pct" ] || [ -n "$seven_pct" ]; then
  printf ' |'

  if [ -n "$five_pct" ]; then
    five_int=$(printf '%.0f' "$five_pct")
    five_color=$(pct_color "$five_int")
    reset_str=""
    if [ -n "$five_resets" ]; then
      reset_str=" ↻$(time_until "$five_resets")"
    fi
    printf " ${five_color}🕰️ %s%%%s\033[0m" "$five_int" "$reset_str"
  fi

  if [ -n "$seven_pct" ]; then
    seven_int=$(printf '%.0f' "$seven_pct")
    seven_color=$(pct_color "$seven_int")
    reset_str=""
    if [ -n "$seven_resets" ]; then
      reset_str=" ↻$(time_until "$seven_resets")"
    fi
    printf " ${seven_color}📅 %s%%%s\033[0m" "$seven_int" "$reset_str"
  fi
fi

# 💳 Enterprise 月次usage credits。statusline JSONには来ない。~/.claude.json の
# cachedUsageUtilization は本体の更新が遅い(数時間)ので、OAuth usage APIを裏で取得して
# 独自キャッシュ(TTL 5分)に置き、両者のうち fetchedAtMs が新しい方を表示する。
# 欠落・無効時は何も出さない
credits_json="$HOME/.claude.json"
usage_dir="${XDG_CACHE_HOME:-$HOME/.cache}/claude-statusline"
usage_cache="$usage_dir/usage.json"
usage_ttl=300

usage_fetched=0
if [ -f "$usage_cache" ]; then
  usage_fetched=$(jq -r '(.fetchedAtMs // 0) | floor' "$usage_cache" 2>/dev/null)
fi
if [ $(( $(date +%s) - ${usage_fetched:-0} / 1000 )) -ge "$usage_ttl" ]; then
  # 描画をブロックしないようデタッチ。失敗・トークン無しではロックを残し、
  # 60秒で期限切れになるまでの間を再試行のバックオフにする(429連打回避)
  (
    mkdir -p "$usage_dir" 2>/dev/null
    if [ -n "$(find "$usage_dir/lock" -maxdepth 0 -mmin +1 2>/dev/null)" ]; then
      rmdir "$usage_dir/lock" 2>/dev/null
    fi
    mkdir "$usage_dir/lock" 2>/dev/null || exit 0
    token=$(security find-generic-password -s "Claude Code-credentials" -w 2>/dev/null \
      | jq -r '.claudeAiOauth.accessToken // empty' 2>/dev/null)
    [ -n "$token" ] || exit 0
    tmp=$(mktemp "$usage_dir/usage.XXXXXX") || exit 0
    if curl -sf -m 8 -H "Authorization: Bearer $token" -H "anthropic-beta: oauth-2025-04-20" \
         https://api.anthropic.com/api/oauth/usage 2>/dev/null \
       | jq -e --argjson now "$(( $(date +%s) * 1000 ))" \
           '{fetchedAtMs: $now, utilization: .} | select((.utilization.extra_usage | type) == "object")' \
           >"$tmp" 2>/dev/null; then
      mv "$tmp" "$usage_cache" && rmdir "$usage_dir/lock" 2>/dev/null
    else
      rm -f "$tmp"
    fi
  ) </dev/null >/dev/null 2>&1 &
fi

credits_files=()
for credits_src in "$usage_cache" "$credits_json"; do
  [ -f "$credits_src" ] && credits_files+=("$credits_src")
done
if [ ${#credits_files[@]} -gt 0 ]; then
  IFS=$'\t' read -r cr_used cr_limit cr_pct cr_cur cr_fetched < <(
    jq -rs '
      [.[] | (.cachedUsageUtilization // .)
           | select(type == "object" and (.utilization.extra_usage | type) == "object")]
      | (max_by(.fetchedAtMs // 0) // empty) as $c
      | $c.utilization.extra_usage
      | select(.is_enabled == true
               and (.monthly_limit | type) == "number"
               and (.used_credits | type) == "number"
               and (.utilization | type) == "number")
      | (.decimal_places // 2) as $d
      | [(.used_credits / pow(10; $d) | round),
         (.monthly_limit / pow(10; $d) | round),
         (.utilization | round),
         (.currency // "USD"),
         ($c.fetchedAtMs // 0)]
      | @tsv' "${credits_files[@]}" 2>/dev/null
  )
  if [ -n "$cr_used" ]; then
    cr_color=$(pct_color "$cr_pct")
    if [ "$cr_cur" = "USD" ]; then cr_sym='$'; else cr_sym="$cr_cur "; fi
    cr_stale=""
    if [ "$cr_fetched" -gt 0 ] 2>/dev/null; then
      cr_age=$(( $(date +%s) - cr_fetched / 1000 ))
      # キャッシュが1時間超古ければ経過時間を付記（月替わり直後の先月値の誤読防止）
      if [ "$cr_age" -ge 3600 ]; then
        cr_stale=" \033[90m·$((cr_age / 3600))h前"
      fi
    fi
    printf ' |'
    printf " ${cr_color}💳 %s%s/%s%s (%s%%)%b\033[0m" \
      "$cr_sym" "$cr_used" "$cr_sym" "$cr_limit" "$cr_pct" "$cr_stale"
  fi
fi

echo

# --- Line 2: Directory + Branch + Worktree ---

printf '\033[33m📂 %s\033[0m' "$cwd"

if [ -n "$branch" ]; then
  printf ' \033[35m🌿 %s\033[0m' "$branch"
fi

if [ -n "$worktree_name" ]; then
  printf ' \033[36m🌲 %s\033[0m' "$worktree_name"
fi

echo

# --- context逼迫アラート ---
# used_percentage がある場合のみ評価（stdout を汚さないよう全出力を抑制）
if [ -n "$ctx_used" ]; then
  _ctx_alert_session_id=$(echo "$input" | jq -r '.session_id // empty' 2>/dev/null)
  # shellcheck source=/dev/null
  source "${SET:-$HOME/Desktop/repository/SettingFiles/}shell/zsh/alias/context-alert.zsh" 2>/dev/null || true
  if declare -f ctx_alert_evaluate >/dev/null 2>&1; then
    # EMOJI_ID_CLAUDE は context-alert.zsh が tmux_emoji.conf をロード済みなので参照可
    ctx_alert_evaluate "claude" "${_ctx_alert_session_id}" "${ctx_used}" \
      "${EMOJI_ID_CLAUDE:-✴️}" "${ctx_window}" "${used_tokens}" \
      >/dev/null 2>&1 || true
  fi
fi
