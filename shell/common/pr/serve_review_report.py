#!/usr/bin/env python3
"""Serve one AI review report and persist its state on the loopback interface."""

import argparse
import json
import os
import subprocess
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen


MAX_STATE_BYTES = 1024 * 1024
PROBE_TIMEOUT = 0.5
CLEANUP_TIMEOUT = 60
# freviewが作った一時worktreeを安全確認つきで削除するスクリプト（同じディレクトリに置く）
CLEANUP_SCRIPT = Path(__file__).resolve().parent / "ai_review_cleanup_worktree.sh"


# PRレビューと設定監査で同じサーバーを使う。run_dir内のマニフェストファイル名でどちらかを判別する。
PROFILES = {
    "review": {
        "manifest": "merged.json",
        "schema_version": 2,
        "decisions": frozenset({"fix", "post", "consider", "dismiss", None}),
    },
    "audit": {
        "manifest": "audit.json",
        "schema_version": 1,
        "decisions": frozenset({"apply", "consider", "dismiss", None}),
    },
}


def detect_profile(run_dir):
    for name, profile in PROFILES.items():
        if (Path(run_dir) / profile["manifest"]).is_file():
            return name
    return None


def expected_item_ids(run_dir, profile_name):
    manifest = PROFILES[profile_name]["manifest"]
    with (run_dir / manifest).open(encoding="utf-8") as source:
        data = json.load(source)
    return {str(item["id"]) for item in data.get("items", [])}


def validate_state(payload, item_ids, profile_name):
    profile = PROFILES[profile_name]
    expected_version = profile["schema_version"]
    if not isinstance(payload, dict) or payload.get("schema_version") != expected_version:
        raise ValueError(f"schema_version must be {expected_version}")
    items = payload.get("items")
    if not isinstance(items, dict) or set(items) != item_ids:
        raise ValueError("state items do not match this report")
    allowed = profile["decisions"]
    for item_id, entry in items.items():
        if not isinstance(item_id, str) or not isinstance(entry, dict):
            raise ValueError("invalid state item")
        decision = entry.get("decision")
        # None は「未判断」。保存ボタンはHTML側で全項目確定まで非活性なので通常は届かないが、
        # 部分保存自体はサーバー側で拒否しない。
        if decision is not None and not isinstance(decision, str) or decision not in allowed:
            names = " / ".join(sorted(v for v in allowed if v is not None))
            raise ValueError(f"decision must be one of {names} / null")
        if not isinstance(entry.get("note", ""), str):
            raise ValueError("note must be a string")


def write_json_atomically(path, payload):
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with temporary.open("w", encoding="utf-8") as output:
            json.dump(payload, output, ensure_ascii=False, indent=1)
            output.write("\n")
        os.replace(temporary, path)
    finally:
        if temporary.exists():
            temporary.unlink()


def write_state(path, payload):
    write_json_atomically(path, payload)


def read_server_info(server_info_path):
    try:
        return json.loads(server_info_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def probe_reusable_server(server_info_path, run_dir):
    """既存.server.jsonが同じrun_dirを指す生存サーバーなら、そのURLを返す。"""
    info = read_server_info(server_info_path)
    if not isinstance(info, dict):
        return None
    port = info.get("port")
    url = info.get("url")
    if not isinstance(port, int) or not isinstance(url, str):
        return None
    try:
        with urlopen(
            Request(f"http://127.0.0.1:{port}/api/info"), timeout=PROBE_TIMEOUT
        ) as response:
            remote = json.loads(response.read().decode("utf-8"))
    except (URLError, OSError, ValueError, TimeoutError):
        return None
    # ポート番号はOSに再利用されうるため、run_dir一致をもって初めて同一サーバーとみなす。
    # heartbeatの200/204応答だけでは別プロセスへの誤接続を排除できない。
    if remote.get("run_dir") != str(run_dir):
        return None
    return url


def cleanup_temp_worktree(run_dir):
    """明示終了時にだけ呼ぶ: run_dirに一時worktreeの記録があれば削除し、結果メッセージを返す。

    アイドル停止・SIGTERM/SIGHUP（タブを閉じる等）では呼ばない。削除は
    ai_review_cleanup_worktree.sh側で未コミット変更・未pushコミットを確認する。
    """
    if not (Path(run_dir) / "temp_worktree").is_file():
        return ""
    try:
        result = subprocess.run(
            ["bash", str(CLEANUP_SCRIPT), str(run_dir)],
            capture_output=True,
            text=True,
            timeout=CLEANUP_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as error:
        return f"一時worktreeの削除を実行できませんでした: {error}"
    return (result.stdout + result.stderr).strip()


class ReviewServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, run_dir, idle_timeout, profile_name=None, port=0):
        self.run_dir = Path(run_dir).resolve()
        self.report_path = self.run_dir / "report.html"
        self.state_path = self.run_dir / "state.json"
        self.server_info_path = self.run_dir / ".server.json"
        self.tab_id = os.environ.get("HERDR_TAB_ID", "") if sys.stdin.isatty() else ""
        self.profile_name = profile_name or detect_profile(self.run_dir)
        if self.profile_name is None:
            raise ValueError("run_dir contains neither merged.json nor audit.json")
        self.item_ids = expected_item_ids(self.run_dir, self.profile_name)
        self.idle_timeout = idle_timeout
        self.last_activity = time.monotonic()
        super().__init__(("127.0.0.1", port), ReviewHandler)

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}/report.html"

    def touch(self):
        self.last_activity = time.monotonic()

    def write_server_info(self):
        write_json_atomically(
            self.server_info_path,
            {"schema_version": 1, "url": self.url, "port": self.server_port, "pid": os.getpid()},
        )

    def remove_server_info(self):
        # 自分が書いたものだけ消す: 別プロセスが上書き済みなら他プロセスの情報を破壊しない
        info = read_server_info(self.server_info_path)
        if isinstance(info, dict) and info.get("pid") == os.getpid():
            try:
                self.server_info_path.unlink()
            except FileNotFoundError:
                pass


class ReviewHandler(BaseHTTPRequestHandler):
    server: ReviewServer

    def log_message(self, format, *args):
        return

    def send_text(self, status, text="", content_type="text/plain; charset=utf-8"):
        body = text.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = urlparse(self.path).path
        if path == "/api/info":
            # 再利用検出用のprobeなので、生存確認だけでlast_activityは更新しない
            # （probeだけでアイドル判定を遅らせて孤児サーバーを不必要に延命させない）
            self.send_text(
                HTTPStatus.OK, json.dumps({"run_dir": str(self.server.run_dir), "tab_id": self.server.tab_id}), "application/json"
            )
            return
        self.server.touch()
        if path == "/api/state":
            try:
                payload = json.loads(self.server.state_path.read_text(encoding="utf-8"))
                validate_state(payload, self.server.item_ids, self.server.profile_name)
            except FileNotFoundError:
                self.send_text(HTTPStatus.NO_CONTENT)
                return
            except (OSError, ValueError, UnicodeDecodeError) as error:
                self.send_text(HTTPStatus.INTERNAL_SERVER_ERROR, str(error))
                return
            self.send_text(HTTPStatus.OK, json.dumps(payload), "application/json")
            return
        if path not in ("/", "/report.html"):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        try:
            report = self.server.report_path.read_bytes()
        except FileNotFoundError:
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(report)))
        self.end_headers()
        self.wfile.write(report)

    def do_POST(self):
        path = urlparse(self.path).path
        self.server.touch()
        if path == "/api/heartbeat":
            self.send_response(HTTPStatus.NO_CONTENT)
            self.end_headers()
            return
        if path not in ("/api/state", "/api/shutdown"):
            self.send_error(HTTPStatus.NOT_FOUND)
            return
        # 他オリジンのページからのCSRFを防ぐ: application/jsonはCORS preflightを要求し、
        # このサーバーはpreflightに応答しないため、ブラウザは別オリジンからの送信を止める
        if self.headers.get_content_type() != "application/json":
            self.send_text(HTTPStatus.UNSUPPORTED_MEDIA_TYPE, "application/json is required")
            return
        if path == "/api/shutdown":
            # ユーザーが「レビュー終了」を明示した経路。結果を返してからサーバーを止める
            message = cleanup_temp_worktree(self.server.run_dir)
            self.send_text(HTTPStatus.OK, message)
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            length = -1
        if length < 0 or length > MAX_STATE_BYTES:
            self.send_text(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "invalid state size")
            return
        try:
            payload = json.loads(self.rfile.read(length))
            validate_state(payload, self.server.item_ids, self.server.profile_name)
            write_state(self.server.state_path, payload)
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as error:
            self.send_text(HTTPStatus.BAD_REQUEST, str(error))
            return
        except OSError as error:
            self.send_text(HTTPStatus.INTERNAL_SERVER_ERROR, str(error))
            return
        self.send_response(HTTPStatus.NO_CONTENT)
        self.end_headers()


def stop_after_idle(server):
    while True:
        time.sleep(1)
        if time.monotonic() - server.last_activity > server.idle_timeout:
            server.shutdown()
            return


def serve(run_dir, idle_timeout=43200, open_browser=False, profile_name=None, port=None):
    run_dir = Path(run_dir).resolve()
    reusable_url = probe_reusable_server(run_dir / ".server.json", run_dir)
    if reusable_url is not None and (port is None or urlparse(reusable_url).port == port):
        if open_browser:
            subprocess.run(["open", "-a", "Google Chrome", reusable_url], check=False)
        print(reusable_url, flush=True)
        return

    server = ReviewServer(run_dir, idle_timeout, profile_name, port or 0)
    server.write_server_info()
    watchdog = threading.Thread(target=stop_after_idle, args=(server,), daemon=True)
    watchdog.start()
    if open_browser:
        subprocess.run(["open", "-a", "Google Chrome", server.url], check=False)
    print(server.url, flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        # 前面実行中のサーバーへのCtrl-Cも明示終了とみなす。タブはexecで即閉じるため
        # 結果はログファイルにも残す
        marker = run_dir / "temp_worktree"
        message = ""
        if marker.is_file():
            try:
                target = marker.read_text(encoding="utf-8").splitlines()[0]
                if not target.strip():
                    raise ValueError("empty worktree path")
                target = str(Path(target).resolve())
                answer = input(f"一時worktree {Path(target).name} ({target}) を削除しますか？ [y/N] ")
                if answer.strip().lower() in ("y", "yes"):
                    message = cleanup_temp_worktree(run_dir)
            except (EOFError, KeyboardInterrupt, OSError, UnicodeError, IndexError, ValueError):
                print("\n一時worktreeを残します。", flush=True)
        if message:
            print(message, flush=True)
            with open(run_dir / "worktree_cleanup.log", "a", encoding="utf-8") as log:
                log.write(message + "\n")
    finally:
        server.remove_server_info()
        server.server_close()


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--open", action="store_true", dest="open_browser")
    parser.add_argument("--probe", action="store_true")
    parser.add_argument("--idle-timeout", type=int, default=43200)
    parser.add_argument("--profile", choices=sorted(PROFILES), default=None)
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args(argv)
    if args.idle_timeout <= 0:
        parser.error("--idle-timeout must be positive")
    if args.port is not None and not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    profile_name = args.profile or detect_profile(args.run_dir)
    if profile_name is None:
        parser.error("run_dir must contain merged.json or audit.json")
    manifest = PROFILES[profile_name]["manifest"]
    if not (args.run_dir / manifest).is_file() or not (args.run_dir / "report.html").is_file():
        parser.error(f"run_dir must contain {manifest} and report.html")
    if args.probe:
        run_dir = args.run_dir.resolve()
        url = probe_reusable_server(run_dir / ".server.json", run_dir)
        if url is None or (args.port is not None and urlparse(url).port != args.port):
            return 1
        with urlopen(Request(url.replace("/report.html", "/api/info")), timeout=PROBE_TIMEOUT) as response:
            info = json.loads(response.read().decode("utf-8"))
        print(json.dumps({"url": url, "tab_id": info.get("tab_id", "")}))
        return 0
    serve(args.run_dir, args.idle_timeout, args.open_browser, profile_name, args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
