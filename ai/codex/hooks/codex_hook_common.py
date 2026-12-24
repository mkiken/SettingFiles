#!/usr/bin/env python3
# herdrのnotify-richプラグイン（stripped PATH）からはシステムpython 3.9で実行される。
# PEP 604注釈（str | None）をdef時評価させないため future import が必須。
from __future__ import annotations

import json
import os
import re
import shlex
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# 時間フィールド計算はClaude analyzer（shell/tmux/）と共有する。
# symlinkデプロイでも resolve() がリポジトリ実体へ解決するため相対で辿れる。
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "shell" / "tmux"))
from claude_transcript_analyze import build_time_fields
from herdr_review_sessions import output_matches


QUESTION_SCAN_TAIL_LENGTH = 500
WEBSOCKET_EVENT_MARKER = "websocket event: "
CODEX_CONTEXT_BASELINE_TOKENS = 12000


def normalize_message(message: str) -> str:
    return re.sub(r"\s+", " ", message).strip()


def assistant_response_question_scan_text(message: str) -> str:
    stripped = re.sub(r"(?s)(```.*?```|~~~.*?~~~)", " ", message)
    stripped = re.sub(r"`[^`\n]*`", " ", stripped)
    stripped = re.sub(r"\b(?:https?://|www\.)\S+", " ", stripped)
    return normalize_message(stripped)[-QUESTION_SCAN_TAIL_LENGTH:]


def assistant_response_plan_scan_text(message: str) -> str:
    stripped = re.sub(r"(?s)(```.*?```|~~~.*?~~~)", " ", message)
    return re.sub(r"`[^`\n]*`", " ", stripped)


def assistant_response_contains_proposed_plan(message: str) -> bool:
    scan_text = assistant_response_plan_scan_text(message)
    has_line_bounded_block = re.search(
        r"(?ms)^\s*<proposed_plan>\s*$.*?^\s*</proposed_plan>\s*$",
        scan_text,
    ) is not None
    if has_line_bounded_block:
        return True

    normalized = normalize_message(scan_text)
    return re.search(r"<proposed_plan>\s*\S.*?</proposed_plan>", normalized) is not None


def assistant_response_needs_user_input(message: str) -> bool:
    normalized = normalize_message(message)
    if not normalized:
        return False

    if assistant_response_contains_proposed_plan(message):
        return True

    model_menu = re.search(
        r"(?m)^[ \t]*1\.[ \t]+\*{0,2}Use (Luna|Terra|Sol) subagent\b[^\n]*\n"
        r"[ \t]*2\.[ \t]+\*{0,2}Continue with current model\b[^\n]*\n"
        r"[ \t]*3\.[ \t]+\*{0,2}Use (Luna|Terra|Sol) subagent\b[^\n]*\n"
        r"[ \t]*4\.[ \t]+\*{0,2}Use (Luna|Terra|Sol) subagent\b[^\n]*$",
        assistant_response_plan_scan_text(message),
    )
    if model_menu and set(model_menu.groups()) == {"Luna", "Terra", "Sol"}:
        return True

    request_scan_text = assistant_response_question_scan_text(message)

    if re.search(r"[？?]", request_scan_text):
        return True

    if "コミット操作を選択して" in normalized or "コミット方針を指示して" in normalized:
        return True

    if all(option in normalized for option in ("コミットしてプッシュ", "コミットのみ", "コミットしない")):
        return True

    if all(option in normalized for option in ("すべて削除", "個別に選択", "削除しない")):
        return True

    if re.search(
        r"(選択|指定|指示|返信|返答|回答|入力)して(ください)?(?=[。.!！]|$)",
        request_scan_text,
    ):
        return True

    if re.search(r"教えて(ください)?(?=[。.!！]|$)", request_scan_text):
        return True

    if re.search(
        r"\d+[.．]\s+\S[^.]{0,80}?\s+[—–]\s+\S.*?\d+[.．]\s+\S[^.]{0,80}?\s+[—–]\s+\S.*?\s*$",
        normalized,
    ):
        return True

    if re.search(
        r"(確認|選択|お選び|選んで|どれ|いずれ)[:：]\s*1[.．]\s+\S.*?\s+2[.．]\s+\S",
        normalized,
    ):
        return True

    if re.search(r"(どうする|どうします|どれにする|どちらにする|続行するか|実行するか|作成するか|削除するか|コミットするか)", normalized):
        return True

    return False


def is_subagent_metadata(data: dict[str, Any]) -> bool:
    source = data.get("source")
    has_subagent_source = isinstance(source, dict) and source.get("subagent") is not None
    return has_subagent_source or bool(data.get("agent_role")) or bool(data.get("agent_nickname"))


def is_system_user_message(message: str) -> bool:
    if re.fullmatch(
        r"# AGENTS\.md instructions "
        r"(?:for\b\s+(?:(?!</?INSTRUCTIONS>|\s+<INSTRUCTIONS>).)+\s+)?"
        r"<INSTRUCTIONS>(?:(?!</?INSTRUCTIONS>).)*</INSTRUCTIONS>\s*"
        r"(?:<environment_context>"
        r"(?:(?!</?environment_context>).)*</environment_context>\s*)?",
        message,
        flags=re.DOTALL,
    ):
        return True
    if re.fullmatch(
        r"\s*<(?P<tag>skill|subagent_notification|turn_aborted|user_shell_command|send_user_message_question_reply)>"
        r"(?:(?!</?(?P=tag)>).)*</(?P=tag)>\s*",
        message,
        flags=re.DOTALL,
    ):
        return True
    if message.startswith("<environment_context>"):
        return True
    if message.startswith("<command-message>"):
        return True
    if message.startswith("/"):
        return False
    if re.match(r"\s*<(system-reminder|user-prompt-submit-hook|tool-result|antml)", message):
        return True
    if message.startswith("Caveat:"):
        return True
    return len(message) < 4


def iter_transcript_events(transcript_path: str | None):
    if not transcript_path or transcript_path == "null":
        return

    path = Path(transcript_path)
    if not path.is_file():
        return

    try:
        with path.open(encoding="utf-8") as transcript:
            for line in transcript:
                if not line.strip():
                    continue

                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue
    except Exception:
        return


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME", Path.home() / ".codex")).expanduser()


def format_epoch_timestamp(epoch_seconds: int | float | None) -> str:
    if epoch_seconds is None:
        return ""

    try:
        return datetime.fromtimestamp(epoch_seconds, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    except (OSError, OverflowError, ValueError, TypeError):
        return ""


def find_session_transcript_path(session_id: str | None) -> str | None:
    if not session_id:
        return None

    sessions_dir = codex_home() / "sessions"
    if not sessions_dir.is_dir():
        return None

    try:
        candidates = [path for path in sessions_dir.rglob(f"*{session_id}.jsonl") if path.is_file()]
    except OSError:
        return None

    if not candidates:
        return None

    try:
        candidates.sort(key=lambda path: path.stat().st_mtime, reverse=True)
    except OSError:
        candidates.sort()

    return str(candidates[0])


def resolve_transcript_path(input_data: dict[str, Any]) -> str | None:
    transcript_path = input_data.get("transcript_path")
    if transcript_path and transcript_path != "null" and Path(str(transcript_path)).is_file():
        return str(transcript_path)

    return find_session_transcript_path(input_data.get("session_id"))


def extract_message_text(payload: dict[str, Any], preserve_format: bool = False) -> str:
    content = payload.get("content")
    if not isinstance(content, list):
        return ""

    parts = [
        item.get("text", "")
        for item in content
        if isinstance(item, dict) and item.get("type") in {"input_text", "output_text"}
    ]
    if preserve_format:
        return "\n".join(part for part in parts if part).strip()

    return normalize_message(" ".join(parts))


def iter_history_user_messages(session_id: str | None):
    if not session_id:
        return

    history_path = codex_home() / "history.jsonl"
    if not history_path.is_file():
        return

    try:
        with history_path.open(encoding="utf-8") as history:
            for line in history:
                if not line.strip():
                    continue

                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue

                if event.get("session_id") != session_id:
                    continue

                text = normalize_message(str(event.get("text") or ""))
                if text and not is_system_user_message(text):
                    yield format_epoch_timestamp(event.get("ts")), text
    except Exception:
        return


def decode_websocket_event(log_body: str) -> dict[str, Any] | None:
    marker_index = log_body.find(WEBSOCKET_EVENT_MARKER)
    if marker_index < 0:
        return None

    json_text = log_body[marker_index + len(WEBSOCKET_EVENT_MARKER) :]
    try:
        event, _ = json.JSONDecoder().raw_decode(json_text)
    except json.JSONDecodeError:
        return None

    return event if isinstance(event, dict) else None


def iter_log_assistant_messages(session_id: str | None):
    if not session_id:
        return

    # sqlite fallbackは transcript も history も空のときだけ通る稀な経路のため、
    # 通常経路の起動コストを増やさないよう遅延importする
    import sqlite3

    logs_path = codex_home() / "logs_2.sqlite"
    if not logs_path.is_file():
        return

    try:
        connection = sqlite3.connect(f"file:{logs_path}?mode=ro", uri=True, timeout=0.2)
    except sqlite3.Error:
        return

    try:
        cursor = connection.execute(
            """
            SELECT ts, feedback_log_body
            FROM logs
            WHERE thread_id = ?
              AND feedback_log_body LIKE ?
            ORDER BY ts, ts_nanos, id
            """,
            (session_id, f"%{WEBSOCKET_EVENT_MARKER}%response.output_text.done%"),
        )

        for ts, log_body in cursor:
            if not isinstance(log_body, str):
                continue

            event = decode_websocket_event(log_body)
            if not event or event.get("type") != "response.output_text.done":
                continue

            text = str(event.get("text") or "").strip()
            if text:
                yield format_epoch_timestamp(ts), text
    except sqlite3.Error:
        return
    finally:
        connection.close()


def analyze_hook_input(input_data: dict[str, Any]) -> dict[str, Any]:
    session_id = input_data.get("session_id")
    transcript_path = resolve_transcript_path(input_data)
    user_messages: list[str] = []
    assistant_messages: list[str] = []
    assistant_messages_for_detection: list[str] = []
    first_timestamp = ""
    last_timestamp = ""
    has_subagent_session_meta = False

    for event in iter_transcript_events(transcript_path):
        if event.get("type") != "session_meta":
            timestamp = event.get("timestamp")
            if timestamp:
                if not first_timestamp:
                    first_timestamp = timestamp
                last_timestamp = timestamp

        if event.get("type") == "session_meta":
            payload = event.get("payload")
            if isinstance(payload, dict) and is_subagent_metadata(payload):
                has_subagent_session_meta = True
            continue

        if event.get("type") != "response_item":
            continue

        payload = event.get("payload")
        if not isinstance(payload, dict):
            continue
        if payload.get("type") != "message":
            continue

        role = payload.get("role")
        if role == "developer":
            continue

        message_text = extract_message_text(payload)
        if not message_text:
            continue

        if role == "user":
            if not is_system_user_message(message_text):
                user_messages.append(message_text)
        elif role == "assistant":
            assistant_messages.append(message_text)
            raw_message_text = extract_message_text(payload, preserve_format=True)
            assistant_messages_for_detection.append(raw_message_text or message_text)

    if not user_messages and not assistant_messages:
        for timestamp, message_text in iter_history_user_messages(session_id):
            if timestamp:
                if not first_timestamp:
                    first_timestamp = timestamp
                last_timestamp = timestamp
            user_messages.append(message_text)

        for timestamp, message_text in iter_log_assistant_messages(session_id):
            if timestamp:
                if not first_timestamp:
                    first_timestamp = timestamp
                last_timestamp = timestamp
            assistant_messages.append(normalize_message(message_text))
            assistant_messages_for_detection.append(message_text)

    last_assistant_message = assistant_messages[-1] if assistant_messages else ""
    last_assistant_message_for_detection = (
        assistant_messages_for_detection[-1] if assistant_messages_for_detection else last_assistant_message
    )
    is_subagent = is_subagent_metadata(input_data) or has_subagent_session_meta
    waiting_for_user_response = assistant_response_needs_user_input(last_assistant_message_for_detection)
    herdr_review_suppressed = (
        input_data.get("check_herdr_review_completion") is True
        and waiting_for_user_response
        and output_matches("codex", session_id, last_assistant_message_for_detection, assistant_response_needs_user_input)
    )

    return {
        "is_subagent_session": is_subagent,
        "waiting_for_user_response": waiting_for_user_response,
        "herdr_review_suppressed": herdr_review_suppressed,
        "first_user_message": user_messages[0] if user_messages else "",
        "last_user_message": user_messages[-1] if user_messages else "",
        "last_assistant_message": last_assistant_message,
        "user_message_count": len(user_messages),
        "assistant_message_count": len(assistant_messages),
        "first_timestamp": first_timestamp,
        "last_timestamp": last_timestamp,
    }


def is_subagent_session(input_data: dict[str, Any]) -> bool:
    return bool(analyze_hook_input(input_data)["is_subagent_session"])


def format_analysis_for_eval(result: dict[str, Any]) -> str:
    """analyze結果をシェルがeval 1回で取り込めるshlex引用済み VAR=値 行に整形する。

    claude_transcript_analyze.py と同じ出力契約。boolはシェル側の
    `== "true"` 比較に合わせて小文字の true/false で出力する。
    時間フィールドもここで計算し、シェル側のdateサブプロセス連鎖を不要にする。
    """
    duration, completion = build_time_fields(
        str(result.get("first_timestamp") or ""),
        str(result.get("last_timestamp") or ""),
    )
    return "\n".join(
        [
            f"IS_SUBAGENT_SESSION={str(bool(result.get('is_subagent_session'))).lower()}",
            f"WAITING_FOR_USER_RESPONSE={str(bool(result.get('waiting_for_user_response'))).lower()}",
            f"FIRST_USER_MESSAGE={shlex.quote(str(result.get('first_user_message') or ''))}",
            f"LAST_USER_MESSAGE={shlex.quote(str(result.get('last_user_message') or ''))}",
            f"LAST_ASSISTANT_MESSAGE={shlex.quote(str(result.get('last_assistant_message') or ''))}",
            f"USER_MESSAGE_COUNT={int(result.get('user_message_count') or 0)}",
            f"ASSISTANT_MESSAGE_COUNT={int(result.get('assistant_message_count') or 0)}",
            f"FIRST_TIMESTAMP={shlex.quote(str(result.get('first_timestamp') or ''))}",
            f"LAST_TIMESTAMP={shlex.quote(str(result.get('last_timestamp') or ''))}",
            f"SESSION_DURATION_FORMATTED={shlex.quote(duration)}",
            f"COMPLETION_TIME_JST={shlex.quote(completion)}",
            *(["HERDR_REVIEW_SUPPRESSED=true"] if result.get("herdr_review_suppressed") else []),
        ]
    )


def extract_context_usage(input_data: dict[str, Any]) -> dict[str, Any]:
    """transcript から context 使用率を抽出する。

    Codex session JSONL 内の token_count イベントを検索し、最後のものから
    Codex TUI と同じ last_token_usage ベースの context window 使用率を返す。

    Returns:
        {
            "used_pct": int,            # 0–100
            "total_tokens": int,
            "context_window_tokens": int,
            "remaining_pct": int,
            "model_context_window": int,
        }
        いずれかが取得できない場合は空 dict を返す。
    """
    transcript_path = resolve_transcript_path(input_data)
    last_token_count_event: dict[str, Any] | None = None

    for event in iter_transcript_events(transcript_path):
        if event.get("type") == "event_msg":
            payload = event.get("payload")
            if isinstance(payload, dict) and payload.get("type") == "token_count":
                last_token_count_event = payload

    if last_token_count_event is None:
        return {}

    info = last_token_count_event.get("info", {})
    if not isinstance(info, dict):
        return {}

    total_usage = info.get("total_token_usage", {})
    last_usage = info.get("last_token_usage", {})
    total_tokens: int | None = total_usage.get("total_tokens") if isinstance(total_usage, dict) else None
    context_window_tokens: int | None = last_usage.get("total_tokens") if isinstance(last_usage, dict) else None
    model_context_window: int | None = info.get("model_context_window")

    if context_window_tokens is None or model_context_window is None or model_context_window <= 0:
        return {}

    if model_context_window <= CODEX_CONTEXT_BASELINE_TOKENS:
        remaining_pct = 0
    else:
        effective_window = model_context_window - CODEX_CONTEXT_BASELINE_TOKENS
        used_tokens = max(context_window_tokens - CODEX_CONTEXT_BASELINE_TOKENS, 0)
        remaining_tokens = max(effective_window - used_tokens, 0)
        remaining_pct = int(min(100.0, max(0.0, remaining_tokens / effective_window * 100.0)) + 0.5)

    used_pct = 100 - remaining_pct
    return {
        "used_pct": used_pct,
        "total_tokens": total_tokens if total_tokens is not None else context_window_tokens,
        "context_window_tokens": context_window_tokens,
        "remaining_pct": remaining_pct,
        "model_context_window": model_context_window,
    }


def main() -> int:
    if len(sys.argv) != 2 or sys.argv[1] not in ("analyze", "context-usage"):
        print("usage: codex_hook_common.py analyze|context-usage", file=sys.stderr)
        return 2

    try:
        input_data = json.load(sys.stdin)
    except json.JSONDecodeError as exc:
        print(f"invalid hook input JSON: {exc}", file=sys.stderr)
        return 1

    if sys.argv[1] == "context-usage":
        print(json.dumps(extract_context_usage(input_data), ensure_ascii=False))
        return 0

    print(format_analysis_for_eval(analyze_hook_input(input_data)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
