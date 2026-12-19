import importlib.util
import json
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from unittest import mock


from support import REPO_ROOT
SCRIPT = REPO_ROOT / "shell" / "common" / "pr" / "serve_review_report.py"

spec = importlib.util.spec_from_file_location("serve_review_report", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class ReviewServerTest(unittest.TestCase):
    def test_requested_port_and_busy_port(self):
        with self.assertRaises(OSError):
            mod.ReviewServer(self.run_dir, 60, port=self.server.server_port)

    def test_invalid_port_rejected(self):
        for port in ("0", "65536", "abc"):
            with self.subTest(port=port), self.assertRaises(SystemExit):
                mod.main([str(self.run_dir), "--port", port])

    def test_reuse_respects_requested_port(self):
        self.server.write_server_info()
        with mock.patch.object(mod, "ReviewServer", side_effect=OSError("occupied")) as create:
            with self.assertRaises(OSError):
                mod.serve(self.run_dir, port=self.server.server_port + 1)
            create.assert_called_once()
        with mock.patch.object(mod, "ReviewServer") as create:
            mod.serve(self.run_dir, port=self.server.server_port)
            create.assert_not_called()

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.run_dir = Path(self.temp.name)
        (self.run_dir / "merged.json").write_text(
            json.dumps({"items": [{"id": 1}, {"id": 2}]}), encoding="utf-8"
        )
        (self.run_dir / "report.html").write_text("<h1>report</h1>", encoding="utf-8")
        self.server = mod.ReviewServer(self.run_dir, idle_timeout=60)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.stop_server)

    def stop_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, path, method="GET", body=None, content_type=None):
        headers = {"Content-Type": content_type} if content_type else {}
        request = Request(self.server.url.removesuffix("/report.html") + path, body, headers, method=method)
        return urlopen(request, timeout=2)

    def valid_state(self):
        return {
            "schema_version": 2,
            "items": {
                "1": {"decision": "fix"},
                "2": {"decision": "post"},
            },
        }

    def test_serves_only_report(self):
        with self.request("/report.html") as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.read(), b"<h1>report</h1>")
        with self.assertRaises(HTTPError) as error:
            self.request("/merged.json")
        self.assertEqual(error.exception.code, 404)
        error.exception.close()

    def test_valid_state_is_saved_atomically(self):
        body = json.dumps(self.valid_state()).encode()
        with self.request("/api/state", "POST", body, "application/json") as response:
            self.assertEqual(response.status, 204)
        state_path = self.run_dir / "state.json"
        self.assertEqual(json.loads(state_path.read_text(encoding="utf-8")), self.valid_state())
        self.assertEqual(list(self.run_dir.glob(".state.json.*.tmp")), [])

    def test_invalid_state_is_rejected_without_writing(self):
        invalid = self.valid_state()
        invalid["items"]["1"] = {"decision": "both"}
        with self.assertRaises(HTTPError) as error:
            self.request("/api/state", "POST", json.dumps(invalid).encode(), "application/json")
        self.assertEqual(error.exception.code, 400)
        error.exception.close()
        self.assertFalse((self.run_dir / "state.json").exists())

    def test_review_note_roundtrip_for_every_decision_and_invalid_state(self):
        with self.request("/api/state") as missing:
            self.assertEqual(missing.status, 204)
        state = self.valid_state()
        for decision in ("fix", "post", "consider", "dismiss"):
            with self.subTest(decision=decision):
                state["items"]["1"] = {"decision": decision, "note": "反映する点\n補足"}
                with self.request("/api/state", "POST", json.dumps(state).encode(), "application/json") as response:
                    self.assertEqual(response.status, 204)
                with self.request("/api/state") as response:
                    self.assertEqual(json.load(response), state)
        state["items"]["1"]["note"] = 1
        with self.assertRaises(HTTPError) as invalid:
            self.request("/api/state", "POST", json.dumps(state).encode(), "application/json")
        self.assertEqual(invalid.exception.code, 400)
        invalid.exception.close()
        (self.run_dir / "state.json").write_text("{broken", encoding="utf-8")
        with self.assertRaises(HTTPError) as broken:
            self.request("/api/state")
        self.assertEqual(broken.exception.code, 500)
        broken.exception.close()

    def test_write_error_returns_details(self):
        with mock.patch.object(mod, "write_state", side_effect=PermissionError("permission denied")):
            with self.assertRaises(HTTPError) as error:
                self.request("/api/state", "POST", json.dumps(self.valid_state()).encode(), "application/json")
        self.assertEqual(error.exception.code, 500)
        self.assertIn("permission denied", error.exception.read().decode())
        error.exception.close()

    def test_schema_version_1_payload_is_rejected(self):
        legacy = {
            "schema_version": 1,
            "items": {
                "1": {"reviewed": False, "adopt": True},
                "2": {"reviewed": True, "adopt": False},
            },
        }
        with self.assertRaises(HTTPError) as error:
            self.request("/api/state", "POST", json.dumps(legacy).encode(), "application/json")
        self.assertEqual(error.exception.code, 400)
        error.exception.close()
        self.assertFalse((self.run_dir / "state.json").exists())

    def test_null_decision_is_accepted(self):
        partial = self.valid_state()
        partial["items"]["2"] = {"decision": None}
        body = json.dumps(partial).encode()
        with self.request("/api/state", "POST", body, "application/json") as response:
            self.assertEqual(response.status, 204)
        self.assertEqual(
            json.loads((self.run_dir / "state.json").read_text(encoding="utf-8")), partial
        )

    def test_missing_item_key_is_rejected(self):
        incomplete = self.valid_state()
        del incomplete["items"]["2"]
        with self.assertRaises(HTTPError) as error:
            self.request("/api/state", "POST", json.dumps(incomplete).encode(), "application/json")
        self.assertEqual(error.exception.code, 400)
        error.exception.close()
        self.assertFalse((self.run_dir / "state.json").exists())

    def test_unknown_item_and_non_json_requests_are_rejected(self):
        invalid = self.valid_state()
        invalid["items"]["3"] = invalid["items"].pop("2")
        with self.assertRaises(HTTPError) as unknown_error:
            self.request("/api/state", "POST", json.dumps(invalid).encode(), "application/json")
        self.assertEqual(unknown_error.exception.code, 400)
        unknown_error.exception.close()
        with self.assertRaises(HTTPError) as type_error:
            self.request("/api/state", "POST", b"{}", "text/plain")
        self.assertEqual(type_error.exception.code, 415)
        type_error.exception.close()
        self.assertFalse((self.run_dir / "state.json").exists())

    def test_heartbeat_is_accepted(self):
        with self.request("/api/heartbeat", "POST", b"") as response:
            self.assertEqual(response.status, 204)

    def test_api_info_returns_run_dir(self):
        with self.request("/api/info") as response:
            self.assertEqual(response.status, 200)
            body = json.loads(response.read())
        self.assertEqual(body["run_dir"], str(self.run_dir.resolve()))

    def test_shutdown_runs_cleanup_returns_its_message_and_stops_server(self):
        with mock.patch.object(mod, "cleanup_temp_worktree", return_value="削除しました") as cleanup:
            with self.request("/api/shutdown", "POST", b"{}", "application/json") as response:
                self.assertEqual(response.status, 200)
                self.assertEqual(response.read().decode("utf-8"), "削除しました")
            self.thread.join(timeout=3)
        cleanup.assert_called_once_with(self.server.run_dir)
        self.assertFalse(self.thread.is_alive())

    def test_shutdown_without_json_content_type_is_rejected_and_server_keeps_running(self):
        # CSRF対策: application/jsonでないPOSTは終了もcleanupもさせない
        with mock.patch.object(mod, "cleanup_temp_worktree") as cleanup:
            with self.assertRaises(HTTPError) as error:
                self.request("/api/shutdown", "POST", b"", "text/plain")
            self.assertEqual(error.exception.code, 415)
            error.exception.close()
        cleanup.assert_not_called()
        self.assertTrue(self.thread.is_alive())


class ExplicitEndCleanupTest(unittest.TestCase):
    """一時worktreeの削除は明示終了（終了ボタン/Ctrl-C）限定であることを固定する。"""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.run_dir = Path(self.temp.name)
        (self.run_dir / "merged.json").write_text(json.dumps({"items": [{"id": 1}]}), encoding="utf-8")
        (self.run_dir / "report.html").write_text("<h1>report</h1>", encoding="utf-8")

    def test_cleanup_is_skipped_without_marker(self):
        with mock.patch.object(mod.subprocess, "run") as run:
            self.assertEqual(mod.cleanup_temp_worktree(self.run_dir), "")
        run.assert_not_called()

    def test_cleanup_runs_script_with_run_dir_when_marker_exists(self):
        (self.run_dir / "temp_worktree").write_text("/x\nbranch\n", encoding="utf-8")
        stub = self.run_dir / "stub.sh"
        stub.write_text('#!/bin/bash\necho "cleanup:$1"\n', encoding="utf-8")
        with mock.patch.object(mod, "CLEANUP_SCRIPT", stub):
            message = mod.cleanup_temp_worktree(self.run_dir)
        self.assertEqual(message, f"cleanup:{self.run_dir}")

    def test_ctrl_c_confirms_cleanup(self):
        (self.run_dir / "temp_worktree").write_text("/x\nbranch\n", encoding="utf-8")
        for answer in ("n", "", EOFError(), KeyboardInterrupt(), "y"):
            with self.subTest(answer=answer), \
                    mock.patch.object(mod.ReviewServer, "serve_forever", side_effect=KeyboardInterrupt), \
                    mock.patch("builtins.input", side_effect=answer if isinstance(answer, BaseException) else None, return_value=answer), \
                    mock.patch.object(mod, "cleanup_temp_worktree", return_value="削除しました") as cleanup:
                mod.serve(self.run_dir, idle_timeout=60)
                self.assertEqual(cleanup.call_count, int(answer == "y"))
        self.assertIn("削除しました", (self.run_dir / "worktree_cleanup.log").read_text(encoding="utf-8"))

    def test_ctrl_c_shows_name_and_absolute_path(self):
        (self.run_dir / "temp_worktree").write_text("/tmp/example-worktree\n", encoding="utf-8")
        with mock.patch.object(mod.ReviewServer, "serve_forever", side_effect=KeyboardInterrupt), \
                mock.patch("builtins.input", return_value="n") as prompt:
            mod.serve(self.run_dir, idle_timeout=60)
        self.assertIn(f"example-worktree ({Path('/tmp/example-worktree').resolve()})", prompt.call_args.args[0])

    def test_ctrl_c_empty_marker_never_cleans(self):
        (self.run_dir / "temp_worktree").write_text("\n", encoding="utf-8")
        with mock.patch.object(mod.ReviewServer, "serve_forever", side_effect=KeyboardInterrupt), \
                mock.patch("builtins.input") as prompt, \
                mock.patch.object(mod, "cleanup_temp_worktree") as cleanup:
            mod.serve(self.run_dir, idle_timeout=60)
        prompt.assert_not_called()
        cleanup.assert_not_called()

    def test_ctrl_c_without_marker_does_not_prompt(self):
        with mock.patch.object(mod.ReviewServer, "serve_forever", side_effect=KeyboardInterrupt), \
                mock.patch("builtins.input") as prompt, \
                mock.patch.object(mod, "cleanup_temp_worktree") as cleanup:
            mod.serve(self.run_dir, idle_timeout=60)
        prompt.assert_not_called()
        cleanup.assert_not_called()

    def test_idle_shutdown_never_runs_cleanup(self):
        # アイドル停止は「ユーザーが明示的に終了した」ではないため、worktreeを削除してはならない
        server = mod.ReviewServer(self.run_dir, idle_timeout=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        with mock.patch.object(mod, "cleanup_temp_worktree") as cleanup:
            mod.stop_after_idle(server)
            thread.join(timeout=3)
        cleanup.assert_not_called()
        self.assertFalse(thread.is_alive())


class ServerInfoFileTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.run_dir = Path(self.temp.name)
        (self.run_dir / "merged.json").write_text(
            json.dumps({"items": [{"id": 1}]}), encoding="utf-8"
        )
        (self.run_dir / "report.html").write_text("<h1>report</h1>", encoding="utf-8")

    def start_server(self):
        server = mod.ReviewServer(self.run_dir, idle_timeout=60)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()

        def stop():
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

        self.addCleanup(stop)
        return server

    def test_write_server_info_creates_file_with_url_port_pid(self):
        server = self.start_server()
        server.write_server_info()
        info = json.loads((self.run_dir / ".server.json").read_text(encoding="utf-8"))
        self.assertEqual(info["url"], server.url)
        self.assertEqual(info["port"], server.server_port)
        self.assertEqual(info["pid"], mod.os.getpid())

    def test_remove_server_info_deletes_own_pid_file(self):
        server = self.start_server()
        server.write_server_info()
        server.remove_server_info()
        self.assertFalse((self.run_dir / ".server.json").exists())

    def test_remove_server_info_preserves_other_pid_file(self):
        server = self.start_server()
        server_info_path = self.run_dir / ".server.json"
        mod.write_json_atomically(
            server_info_path, {"schema_version": 1, "url": "http://x", "port": 1, "pid": 999999}
        )
        server.remove_server_info()
        self.assertTrue(server_info_path.exists())
        info = json.loads(server_info_path.read_text(encoding="utf-8"))
        self.assertEqual(info["pid"], 999999)

    def test_probe_reusable_server_returns_url_when_run_dir_matches(self):
        server = self.start_server()
        server.write_server_info()
        url = mod.probe_reusable_server(self.run_dir / ".server.json", self.run_dir.resolve())
        self.assertEqual(url, server.url)

    def test_probe_reusable_server_none_when_run_dir_mismatches(self):
        server = self.start_server()
        server.write_server_info()
        other_dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, other_dir, ignore_errors=True)
        url = mod.probe_reusable_server(self.run_dir / ".server.json", other_dir)
        self.assertIsNone(url)

    def test_probe_reusable_server_none_when_stale(self):
        server_info_path = self.run_dir / ".server.json"
        # 生存確認できない閉じたポートを指すstaleな.server.json
        mod.write_json_atomically(
            server_info_path, {"schema_version": 1, "url": "http://127.0.0.1:1/report.html", "port": 1, "pid": 999999}
        )
        url = mod.probe_reusable_server(server_info_path, self.run_dir.resolve())
        self.assertIsNone(url)

    def test_probe_reusable_server_none_when_missing(self):
        url = mod.probe_reusable_server(self.run_dir / ".server.json", self.run_dir.resolve())
        self.assertIsNone(url)

    def test_serve_reuses_existing_server_without_starting_new_one(self):
        server = self.start_server()
        server.write_server_info()
        with mock.patch.object(mod, "ReviewServer") as review_server_cls:
            mod.serve(self.run_dir, idle_timeout=60, open_browser=False)
        review_server_cls.assert_not_called()

    def test_main_default_idle_timeout_is_43200(self):
        with mock.patch.object(mod, "serve") as serve_mock:
            mod.main([str(self.run_dir)])
        self.assertEqual(serve_mock.call_args.args[1], 43200)
