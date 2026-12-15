#!/usr/bin/env python3
"""Claude Code / Codex / Gemini CLI の会話履歴を横断して全文検索する（`ais` のバックエンド）。

サブコマンド:
  list                         全セッションを新しい順に TSV で出力
  search <query>               本文（user/assistant のテキスト）に全語を含むセッションだけ出力
  preview <agent> <file> [q]   fzf プレビュー用に会話を整形して出力

TSV 列: agent, session_id, cwd, file, 表示文字列
"""

import functools
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

# AI 種別アイコンは Herdr/tmux と同じ定義（tmux_emoji.conf）を共有する。
# symlink 経由で起動されても実パスから兄弟ディレクトリを解決する。
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tmux"))
import tmux_emoji  # noqa: E402

AGENTS = ("claude", "codex", "gemini")
ICONS = {
    "claude": tmux_emoji.EMOJI_ID_CLAUDE,
    "codex": tmux_emoji.EMOJI_ID_CODEX,
    "gemini": tmux_emoji.EMOJI_ID_GEMINI,
}

# harness が user ロールで注入するメッセージ（<environment_context> 等）を本文から除く。
# 先頭がタグ形式で始まる実ユーザー発話も落ちるが、検索・表示への影響は小さいので許容する。
_INJECTED_RE = re.compile(r"\s*(<[A-Za-z][\w\-]*[ >]|# AGENTS\.md instructions)")

# gemini の a2a-server が書く内部ログ。user 発話が無く `--resume` でも選べず、実測で
# 604 ファイル中 585 を占めるため、全件パースする前にメタ行だけで除外する。
_GEMINI_A2A_SESSION_ID = "a2a-server"

_PREVIEW_MESSAGE_LIMIT = 3000
_MATCH_START, _MATCH_END = "\x1b[1;33m", "\x1b[0m"


@dataclass
class Session:
    agent: str
    sid: str
    cwd: str
    path: Path
    mtime: float
    title: str = ""


def _env_root(name, default):
    value = os.environ.get(name)
    return Path(value) if value else Path.home() / default


def roots():
    gemini_home = os.environ.get("GEMINI_CLI_HOME")
    return {
        "claude": _env_root("CLAUDE_CONFIG_DIR", ".claude") / "projects",
        "codex": _env_root("CODEX_HOME", ".codex") / "sessions",
        "gemini": (Path(gemini_home) if gemini_home else Path.home()) / ".gemini" / "tmp",
    }


def discover(agent):
    root = roots()[agent]
    if agent == "claude":
        paths = root.glob("*/*.jsonl")
    elif agent == "codex":
        paths = root.rglob("rollout-*.jsonl")
    else:
        paths = (p for pattern in ("*/chats/session-*.json", "*/chats/session-*.jsonl") for p in root.glob(pattern))
    return sorted(paths)


def _jsonl(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if isinstance(obj, dict):
                    yield obj
    except OSError:
        return


def _blocks_text(content, kinds):
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts = [
        block.get("text", "")
        for block in content
        if isinstance(block, dict) and (kinds is None or block.get("type") in kinds)
    ]
    return "\n".join(part for part in parts if isinstance(part, str))


def _keep(role, text):
    if not text.strip():
        return False
    return not (role == "user" and _INJECTED_RE.match(text))


def claude_messages(path):
    for obj in _jsonl(path):
        role = obj.get("type")
        if role not in ("user", "assistant") or obj.get("isSidechain") or obj.get("isMeta"):
            continue
        message = obj.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        text = _blocks_text(content, ("text",))
        if _keep(role, text):
            yield role, text


def codex_messages(path):
    for obj in _jsonl(path):
        payload = obj.get("payload")
        if obj.get("type") != "response_item" or not isinstance(payload, dict):
            continue
        role = payload.get("role")
        if payload.get("type") != "message" or role not in ("user", "assistant"):
            continue
        text = _blocks_text(payload.get("content"), ("input_text", "output_text"))
        if _keep(role, text):
            yield role, text


def _gemini_raw_messages(path):
    """`.json` は messages 配列、`.jsonl` は最後の `$set.messages` と後続の単独行（id で重複排除）。"""
    if path.suffix == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, ValueError):
            return []
        messages = data.get("messages", []) if isinstance(data, dict) else []
        return [m for m in messages if isinstance(m, dict)]
    messages = []
    for obj in _jsonl(path):
        if "$set" in obj:
            replaced = obj["$set"].get("messages") if isinstance(obj["$set"], dict) else None
            if isinstance(replaced, list):
                messages = [m for m in replaced if isinstance(m, dict)]
        elif "type" in obj and "id" in obj:
            messages.append(obj)
    seen, unique = set(), []
    for message in messages:
        key = message.get("id")
        if key is None or key not in seen:
            seen.add(key)
            unique.append(message)
    return unique


def gemini_messages(path):
    for message in _gemini_raw_messages(path):
        role = {"user": "user", "gemini": "assistant"}.get(message.get("type"))
        if role is None:
            continue
        text = _blocks_text(message.get("content"), None)
        if _keep(role, text):
            yield role, text


MESSAGE_READERS = {"claude": claude_messages, "codex": codex_messages, "gemini": gemini_messages}


@functools.lru_cache(maxsize=None)
def gemini_project_dirs():
    """projectHash（プロジェクト絶対パスの sha256）から cwd を逆引きする表。"""
    gemini_home = os.environ.get("GEMINI_CLI_HOME")
    projects_file = (Path(gemini_home) if gemini_home else Path.home()) / ".gemini" / "projects.json"
    try:
        data = json.loads(projects_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    projects = data.get("projects", {}) if isinstance(data, dict) else {}
    return {hashlib.sha256(p.encode()).hexdigest(): p for p in projects}


def _first_user_text(messages):
    for role, text in messages:
        if role == "user":
            return text
    return None


def _last_field(path, marker, key):
    """`marker` を含む行だけを JSON として読み、最後に現れた `key` の文字列値を返す。"""
    value = ""
    try:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                if marker not in line:
                    continue
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(obj, dict):
                    continue
                # Gemini の jsonl は更新を `{"$set": {...}}` 行で書く
                updates = obj.get("$set")
                found = obj.get(key)
                if found is None and isinstance(updates, dict):
                    found = updates.get(key)
                if isinstance(found, str) and found:
                    value = found
    except OSError:
        pass
    return value


def _claude_session(path):
    cwd = ""
    for obj in _jsonl(path):
        if isinstance(obj.get("cwd"), str):
            cwd = obj["cwd"]
            break
    summary = _last_field(path, '"ai-title"', "aiTitle")
    return path.stem, cwd, summary, _first_user_text(claude_messages(path))


@functools.lru_cache(maxsize=None)
def codex_thread_names():
    """Codex の概要はトランスクリプトに無く、session_index.jsonl の thread_name にある（id ごとに最後の行）。"""
    names = {}
    for obj in _jsonl(_env_root("CODEX_HOME", ".codex") / "session_index.jsonl"):
        if isinstance(obj.get("id"), str) and isinstance(obj.get("thread_name"), str) and obj["thread_name"]:
            names[obj["id"]] = obj["thread_name"]
    return names


def _codex_session(path):
    sid = cwd = ""
    for obj in _jsonl(path):
        if obj.get("type") == "session_meta" and isinstance(obj.get("payload"), dict):
            sid, cwd = obj["payload"].get("id", ""), obj["payload"].get("cwd", "")
        break
    return sid, cwd, codex_thread_names().get(sid, ""), _first_user_text(codex_messages(path))


def _gemini_session(path):
    meta = {}
    if path.suffix == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8", errors="replace"))
            meta = data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            pass
    else:
        meta = next(_jsonl(path), {})
    sid = meta.get("sessionId", "")
    if sid == _GEMINI_A2A_SESSION_ID:
        return "", "", "", None
    cwd = gemini_project_dirs().get(meta.get("projectHash", ""), "")
    if path.suffix == ".json":
        summary = meta.get("summary") if isinstance(meta.get("summary"), str) else ""
    else:
        summary = _last_field(path, '"summary"', "summary")
    return sid, cwd, summary, _first_user_text(gemini_messages(path))


def load_session(agent, path, mtime=None):
    """user 発話を持たない・ID を持たないファイルは None（resume 対象外）。

    タイトルは概要（Claude の ai-title・Codex の thread_name・Gemini の summary）を優先し、
    無ければ最初のユーザー発話を使う。概要は検索対象の本文には含めない。
    """
    if mtime is None:
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return None
    if agent == "claude":
        sid, cwd, summary, first_prompt = _claude_session(path)
    elif agent == "codex":
        sid, cwd, summary, first_prompt = _codex_session(path)
    else:
        sid, cwd, summary, first_prompt = _gemini_session(path)
    if not sid or first_prompt is None:
        return None
    return Session(agent, sid, cwd, path, mtime, " ".join((summary or first_prompt).split()))


_DIR_LABEL_WIDTH = 16


def _dir_label(cwd):
    """一覧の列幅を節約するため、ディレクトリは末尾の名前だけを出す。"""
    if not cwd:
        return "-"
    if cwd == str(Path.home()):
        return "~"
    name = Path(cwd).name or cwd
    return name if len(name) <= _DIR_LABEL_WIDTH else name[: _DIR_LABEL_WIDTH - 1] + "…"


def format_row(session, extra=""):
    stamp = datetime.fromtimestamp(session.mtime).strftime("%y-%m-%d %H:%M")
    title = session.title[:200]
    display = f"{stamp} {ICONS[session.agent]} {_dir_label(session.cwd):<{_DIR_LABEL_WIDTH}} {title}{extra}"
    fields = (session.agent, session.sid, session.cwd, str(session.path), display)
    return "\t".join(field.replace("\t", " ").replace("\n", " ") for field in fields)


def all_paths(days=None):
    cutoff = time.time() - days * 86400 if days is not None else None
    paths = []
    for agent in AGENTS:
        for path in discover(agent):
            try:
                mtime = path.stat().st_mtime
            except OSError:
                continue
            if cutoff is None or mtime >= cutoff:
                paths.append((agent, path, mtime))
    return sorted(paths, key=lambda item: item[2], reverse=True)


def list_sessions(paths=None):
    for agent, path, mtime in all_paths() if paths is None else paths:
        session = load_session(agent, path, mtime)
        if session:
            yield session


def _escaped(term):
    """生ファイル上の表現（JSON エスケープ済み・非 ASCII は生 UTF-8）で rg に渡す。"""
    return json.dumps(term, ensure_ascii=False)[1:-1]


def prefilter(terms, paths):
    """更新日時順の小さな単位で rg を実行し、一致候補を順に返す。"""
    rg = shutil.which("rg")
    if rg is None:
        yield from paths
        return
    needle = _escaped(max(terms, key=len))
    for start in range(0, len(paths), 32):
        batch = paths[start:start + 32]
        result = subprocess.run(
            ["xargs", "-0", rg, "-l", "-0", "-i", "-F", "--no-config", "-e", needle, "--"],
            input=b"".join(os.fsencode(path) + b"\0" for _, path, _ in batch),
            capture_output=True, check=False,
        )
        hits = set(result.stdout.split(b"\0"))
        yield from (item for item in batch if os.fsencode(item[1]) in hits)


def _snippet(text, term):
    index = text.casefold().find(term.casefold())
    if index < 0:
        return ""
    start = max(0, index - 20)
    return " ".join(text[start : index + len(term) + 40].split())


def search(query, paths=None):
    terms = query.split()
    paths = all_paths() if paths is None else paths
    if not terms:
        yield from (format_row(s) for s in list_sessions(paths))
        return
    for agent, path, mtime in prefilter(terms, paths):
        if agent == "gemini":
            session = load_session(agent, path, mtime)
            if session is None:
                continue
        texts = [text for _, text in MESSAGE_READERS[agent](path)]
        folded = "\n".join(texts).casefold()
        if not all(term.casefold() in folded for term in terms):
            continue
        if agent != "gemini":
            session = load_session(agent, path, mtime)
            if session is None:
                continue
        snippet = next((_snippet(t, terms[0]) for t in texts if terms[0].casefold() in t.casefold()), "")
        yield format_row(session, f"  | …{snippet}…" if snippet else "")


def _highlight(text, terms):
    for term in terms:
        text = re.sub(re.escape(term), lambda m: f"{_MATCH_START}{m.group(0)}{_MATCH_END}", text, flags=re.IGNORECASE)
    return text


def preview(agent, file, query=""):
    """query があれば該当メッセージだけ、無ければ会話の先頭から整形する。"""
    terms = query.split()
    lines = []
    for role, text in MESSAGE_READERS[agent](Path(file)):
        if terms and not any(term.casefold() in text.casefold() for term in terms):
            continue
        label = "User" if role == "user" else "Assistant"
        body = text if len(text) <= _PREVIEW_MESSAGE_LIMIT else text[:_PREVIEW_MESSAGE_LIMIT] + "\n…(truncated)"
        lines.append(f"── {label} ──\n{_highlight(body, terms)}\n")
    return "\n".join(lines)


def main(argv):
    if len(argv) < 2 or argv[1] not in ("list", "search", "preview"):
        print(__doc__, file=sys.stderr)
        return 2
    command, args = argv[1], argv[2:]
    if command == "preview":
        if len(args) < 2 or args[0] not in AGENTS:
            print("usage: preview <claude|codex|gemini> <file> [query]", file=sys.stderr)
            return 2
        sys.stdout.write(preview(args[0], args[1], " ".join(args[2:])))
        return 0
    days = None
    if args and args[0] == "--days":
        if len(args) < 2 or not re.fullmatch(r"[0-9]+", args[1]) or int(args[1]) < 1:
            print("invalid --days", file=sys.stderr)
            return 2
        days, args = int(args[1]), args[2:]
    elif args and args[0] == "--all":
        args = args[1:]
    if args and args[0] == "--":
        args = args[1:]
    paths = all_paths(days)
    output = (format_row(s) for s in list_sessions(paths)) if command == "list" else search(" ".join(args), paths)
    for line in output:
        print(line, flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv))
    except BrokenPipeError:
        sys.exit(0)
