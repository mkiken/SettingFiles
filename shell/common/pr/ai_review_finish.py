#!/usr/bin/env python3
"""レビュー後スキルの終了時に、一時worktreeを片付けてよいか判定し、片付ける。

check <run_dir>   全項目が対応済みか判定する。終了コード:
                  0 = 全項目対応済みで、一時worktreeはclean・push済み（削除確認へ進める）
                  1 = 未対応項目あり、またはstate.jsonが使えない（理由を標準出力へ）
                  3 = 一時worktreeの記録（temp_worktree）が無い（何もしない）
                  4 = 全項目対応済みだが、一時worktreeに未コミット変更か未pushコミットがある
cleanup <run_dir> レポートサーバーが生きていれば /api/shutdown で、無ければ直接、一時worktreeを削除する
"""

import json
import subprocess
import sys
from pathlib import Path
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parent))
from serve_review_report import (  # noqa: E402
    cleanup_temp_worktree,
    expected_item_ids,
    probe_reusable_server,
    validate_state,
)

DONE_STATUSES = {
    "fix": ("fix/fix_state.json", {"fixed", "skipped", "rejected"}),
    "post": ("post/post_state.json", {"posted", "skipped"}),
}
SHUTDOWN_TIMEOUT = 90


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except FileNotFoundError:
        return None, f"{path.name}が無い"
    except (OSError, ValueError) as error:
        return None, f"{path.name}を読めない: {error}"


def action_pending_reason(run_dir, action, item_id):
    """fix/postの実行結果ファイルを見て、未対応なら理由を返す。済みならNone。"""
    relative, done = DONE_STATUSES[action]
    state, error = read_json(run_dir / relative)
    if error:
        return error
    entry = (state.get("items") or {}).get(item_id)
    status = entry.get("status") if isinstance(entry, dict) else None
    if status not in done:
        return f"{relative}の状態が{status}"
    return None


def pending_reason(run_dir, item_id, decision):
    if decision is None:
        return "未判断"
    if decision == "dismiss":
        return None
    if decision in DONE_STATUSES:
        return action_pending_reason(run_dir, decision, item_id)
    if decision == "consider":
        state, error = read_json(run_dir / "consider" / "consider_state.json")
        if error:
            return error
        entry = (state.get("items") or {}).get(item_id)
        if not isinstance(entry, dict) or entry.get("status") != "approved" or not entry.get("action"):
            return "考察が未承認"
        if entry["action"] == "dismiss":
            return None
        if entry["action"] in DONE_STATUSES:
            return action_pending_reason(run_dir, entry["action"], item_id)
        return f"不明なaction: {entry['action']}"
    return f"不明な判断: {decision}"


def worktree_blocker(marker):
    """ai_review_cleanup_worktree.shが削除を断る条件と同じものを返す。無ければNone。"""
    path = marker.read_text(encoding="utf-8").splitlines()[:1]
    if not path or not Path(path[0]).is_dir():
        return None
    worktree = path[0]
    status = subprocess.run(
        ["git", "-C", worktree, "status", "--porcelain"], capture_output=True, text=True
    ).stdout
    if status.strip():
        return "未コミットの変更"
    unpushed = subprocess.run(
        ["git", "-C", worktree, "rev-list", "HEAD", "--not", "--remotes"],
        capture_output=True,
        text=True,
    ).stdout
    if unpushed.strip():
        return "未pushのコミット"
    return None


def check(run_dir):
    marker = run_dir / "temp_worktree"
    if not marker.is_file():
        return 3

    state, error = read_json(run_dir / "state.json")
    try:
        if error:
            raise ValueError(error)
        item_ids = expected_item_ids(run_dir, "review")
        validate_state(state, item_ids, "review")
    except (OSError, ValueError) as error:
        print(f"state.jsonを使えない: {error}")
        return 1

    pending = []
    for item_id in sorted(state["items"], key=int):
        decision = state["items"][item_id].get("decision")
        reason = pending_reason(run_dir, item_id, decision)
        if reason:
            pending.append(f"#{item_id} {decision}: {reason}")
    if pending:
        print("\n".join(pending))
        return 1

    blocker = worktree_blocker(marker)
    if blocker:
        print(blocker)
        return 4
    return 0


def cleanup(run_dir):
    server_url = probe_reusable_server(run_dir / ".server.json", run_dir)
    if server_url is None:
        print(cleanup_temp_worktree(run_dir))
        return 0
    request = Request(
        server_url.rsplit("/", 1)[0] + "/api/shutdown",
        data=b"{}",
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urlopen(request, timeout=SHUTDOWN_TIMEOUT) as response:
        print(response.read().decode("utf-8").strip())
    return 0


def main(argv):
    if len(argv) != 3 or argv[1] not in ("check", "cleanup"):
        print("使い方: ai_review_finish.py check|cleanup <run_dir>", file=sys.stderr)
        return 2
    run_dir = Path(argv[2]).resolve()
    return check(run_dir) if argv[1] == "check" else cleanup(run_dir)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
