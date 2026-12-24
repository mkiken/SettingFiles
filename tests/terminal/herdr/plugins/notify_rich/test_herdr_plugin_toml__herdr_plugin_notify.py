import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


from support import REPO_ROOT, sanitized_env
PLUGIN_SCRIPT = REPO_ROOT / "terminal/herdr/plugins/notify-rich/notify-on-agent-status.sh"
PLUGIN_MANIFEST = REPO_ROOT / "terminal/herdr/plugins/notify-rich/herdr-plugin.toml"


class HerdrPluginManifestTest(unittest.TestCase):
    def test_subscribes_to_supported_tab_refresh_events(self):
        manifest = PLUGIN_MANIFEST.read_text(encoding="utf-8")

        for event_name in (
            "pane.agent_status_changed",
            "pane.agent_detected",
            "pane.focused",
        ):
            with self.subTest(event_name=event_name):
                self.assertIn(f'on = "{event_name}"', manifest)

        # pane.updatedはプラグインフックregistryが受けない（herdr 0.7.5実測:
        # link時に`unknown event`警告、かつタイトル変化はフック可能イベントを
        # 一切発火させない）。詳細は .claude/skills/herdr-dev/SKILL.md の
        # プラグインイベント制約の段落を参照。
        self.assertNotIn('on = "pane.updated"', manifest)


class HerdrPluginNotifyTest(unittest.TestCase):
    """notify-on-agent-status.sh のロジック単体テスト。

    実herdr CLI/terminal-notifierには依存せず、fake_bin/herdrとnotify()スタブで
    引数を記録し、done/blocked判定・絵文字出し分け・本文末尾の場所行(space/tab番号+名前)
    整形・場所行省略(名前が取れない時)を検証する。タイトルには場所情報を持たせない
    （🖥️は本文側だけに出る）ことも合わせて検証する。
    """

    def run_plugin(
        self,
        *,
        agent: str = "claude",
        agent_status: str = "done",
        pane_id: str = "w1:p7",
        tab_id: str = "w1:t4",
        workspace_id: str = "w1",
        tab_label: str = "4",
        tab_number: str = "2",
        ws_label: str = "ai-work",
        ws_number: str = "7",
        title_text: str = "Herdr通知をカスタマイズしてworkspace情報を表示",
        session_id: str = "session-abc",
        herdr_present: bool = True,
        pane_get_empty: bool = False,
        include_tab_id: bool = True,
        jq_present: bool = True,
        event_name: str = "pane.agent_status_changed",
        codex_transcript: str | None = None,
        claude_transcript: str | None = None,
        initial_managed_label: str | None = None,
        initial_state_session_id: str | None = None,
        socket_path: str = "/tmp/herdr.sock",
        notification_rc: int = 0,
        rename_observer: list[str] | None = None,
        break_label_analyzer: bool = False,
        review_session: bool = False,
        review_record: str | None = None,
        review_output: str | None = None,
        review_output_state: str = "fresh",
        live_pane_status: str | None = None,
        live_session_id: str | None = None,
    ) -> tuple[subprocess.CompletedProcess[str], Path]:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            fake_repo = root / "repo"
            fake_bin = root / "bin"
            fake_bin.mkdir()
            events = root / "events"
            rename_calls = root / "rename_calls"
            state_root = root / "state"

            # タブラベル状態ファイル（TabIconTest側と同じキー式）。通知本文の
            # last_auto_labelフォールバック検証に使う。
            def state_key(value: str) -> str:
                return "".join(
                    char if char.isascii() and (char.isalnum() or char in "._-") else "_"
                    for char in value
                )

            if initial_managed_label is not None:
                state_file = (
                    state_root / "tab-labels" / state_key(socket_path) / state_key(tab_id)
                )
                state_file.parent.mkdir(parents=True)
                state_content = initial_managed_label + "\n"
                if initial_state_session_id is not None:
                    state_content += initial_state_session_id + "\n"
                state_file.write_text(state_content, encoding="utf-8")

            dependencies = {
                "shell/zsh/alias/notification.zsh": (
                    'function notify() {\n'
                    '  {\n'
                    '    print -r -- "title=$1"\n'
                    '    print -r -- "message=$2"\n'
                    '    print -r -- "sound=$3"\n'
                    '    print -r -- "group=$4"\n'
                    '  } >> "$HERDR_TEST_EVENTS"\n'
                    '}\n'
                ),
                "shell/tmux/tmux_emoji.conf": (
                    "EMOJI_ID_CLAUDE=CLAUDE_ID\n"
                    "EMOJI_ID_GEMINI=GEMINI_ID\n"
                    "EMOJI_ID_CODEX=CODEX_ID\n"
                    "EMOJI_STATUS_COMPLETED=DONE\n"
                    "EMOJI_STATUS_NOTIFICATION=WAIT\n"
                    # screen_labelがbase_label経由でtmux_emoji.py/tmux_window_name.pyを
                    # 呼ぶため、未使用でも_load_conf()がKeyErrorしないよう全キーを埋める。
                    "EMOJI_STATUS_ONGOING=ONGOING\n"
                    "EMOJI_STATUS_ERROR=ERROR\n"
                    "EMOJI_STATUS_IDLE=IDLE\n"
                    "EMOJI_CONTEXT_ALERT=ALERT\n"
                ),
            }
            for relative_path, content in dependencies.items():
                file_path = fake_repo / relative_path
                file_path.parent.mkdir(parents=True, exist_ok=True)
                file_path.write_text(content, encoding="utf-8")

            # screen_labelはタブ処理ブロックが確定させるbase_labelに依存するため、
            # is-herdr-default-label判定(tmux_window_name.py)とstrip_emoji_prefix
            # (tmux_emoji.py)の実体が必要。ASCIIスタブのtmux_emoji.conf(上記)には
            # 絵文字が無く、strip_emoji_prefixは絵文字を含まない文字列に対しては
            # 恒等関数なのでtitleのASCII識別子アサーションと衝突しない。
            fake_tmux_dir = fake_repo / "shell/tmux"
            fake_tmux_dir.mkdir(parents=True, exist_ok=True)
            # ai_notification_sound.sh はプラグインが冒頭でsourceするため必須
            # （イベント種別→音名マップ）。
            for name in (
                "tmux_emoji.py",
                "tmux_window_name.py",
                "ai_notification_sound.sh",
            ):
                real_file = REPO_ROOT / "shell/tmux" / name
                (fake_tmux_dir / name).write_text(
                    real_file.read_text(encoding="utf-8"), encoding="utf-8"
                )
            # herdr_status_icon.sh は Herdr 専用なので shell/herdr/ 側にある。
            # 自身の隣ではなく ../tmux/ から共有モジュールを解決するため、
            # フィクスチャでも同じ配置を再現する。
            fake_herdr_dir = fake_repo / "shell/herdr"
            fake_herdr_dir.mkdir(parents=True, exist_ok=True)
            (fake_herdr_dir / "herdr_status_icon.sh").write_text(
                (REPO_ROOT / "shell/herdr/herdr_status_icon.sh").read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            if break_label_analyzer:
                (fake_tmux_dir / "tmux_window_name.py").write_text(
                    "import sys\n"
                    'if len(sys.argv) > 1 and sys.argv[1] == "analyze-herdr-label":\n'
                    "    sys.exit(2)\n"
                    "sys.exit(64)\n",
                    encoding="utf-8",
                )

            # codex通知本文のtranscript概要パスはプラグインが実体を呼ぶため実物を
            # コピーする。codex_hook_common.pyはPath(__file__).parents[3]/shell/tmux
            # で解析器を解決するので、リポジトリと同じレイアウトを維持する。
            for relative_path in (
                "shell/tmux/ai_notification_summary.sh",
                "shell/tmux/claude_transcript_analyze.py",
                "shell/tmux/herdr_review_sessions.py",
                "ai/codex/hooks/codex_hook_common.py",
            ):
                real_file = REPO_ROOT / relative_path
                target = fake_repo / relative_path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(
                    real_file.read_text(encoding="utf-8"), encoding="utf-8"
                )

            # herdrプラグイン実環境（stripped PATH）のpython3はシステム3.9。Homebrew
            # jqのマシンではjqのPATH経由で新しいpython3に解決され、3.9回帰（PEP 604
            # 注釈のdef時評価等）が素通りするため、テストでは3.9実行に固定する。
            os.symlink("/usr/bin/python3", fake_bin / "python3")

            # CODEX_HOMEは常にテスト専用dirへ隔離する（未設定だとtranscript解決が
            # 実~/.codexへフォールバックし、開発機の実データがテストに漏れ込む）。
            # CLAUDE_CONFIG_DIRも常にテスト専用dirへ隔離する（未設定だとclaudeの
            # doneガードのtranscript解決が実~/.claudeへフォールバックし、開発機の
            # 実データがテストに漏れ込む。CODEX_HOME隔離と同じ思想）。
            claude_home = root / "claude_home"
            claude_home.mkdir()
            if claude_transcript is not None:
                claude_transcript_file = (
                    claude_home / "projects/test-project" / f"{session_id}.jsonl"
                )
                claude_transcript_file.parent.mkdir(parents=True)
                claude_transcript_file.write_text(claude_transcript, encoding="utf-8")

            codex_home = root / "codex_home"
            codex_home.mkdir()
            if codex_transcript is not None:
                transcript_file = (
                    codex_home
                    / "sessions/2026/07/24"
                    / f"rollout-2026-07-24T10-00-00-{session_id}.jsonl"
                )
                transcript_file.parent.mkdir(parents=True)
                transcript_file.write_text(codex_transcript, encoding="utf-8")

            if herdr_present:
                pane_fields = {
                    "agent": agent,
                    "agent_status": agent_status,
                    "terminal_title_stripped": title_text,
                    "agent_session": {"value": session_id},
                }
                if include_tab_id:
                    pane_fields["tab_id"] = tab_id
                pane_result = (
                    {"result": {"pane": {}}}
                    if pane_get_empty
                    else {"result": {"pane": pane_fields}}
                )
                live_fields = {**pane_fields, "agent_status": live_pane_status or agent_status,
                               "agent_session": {"value": live_session_id or session_id}}
                live_result = {"result": {"pane": live_fields}}
                tab_fields = {"agent_status": agent_status, "label": tab_label}
                if tab_number:
                    tab_fields["number"] = tab_number
                tab_result = {"result": {"tab": tab_fields}}
                ws_fields = {"workspace_id": workspace_id}
                if ws_label:
                    ws_fields["label"] = ws_label
                if ws_number:
                    ws_fields["number"] = ws_number
                workspace_result = {"result": {"workspaces": [ws_fields]}}
                fake_herdr = fake_bin / "herdr"
                fake_herdr.write_text(
                    "#!/bin/bash\n"
                    'if [[ "$1" == "pane" && "$2" == "get" ]]; then\n'
                    f"  if [[ -f '{root}/pane_seen' ]]; then echo '{json.dumps(live_result)}'; else touch '{root}/pane_seen'; echo '{json.dumps(pane_result)}'; fi\n"
                    'elif [[ "$1" == "tab" && "$2" == "get" ]]; then\n'
                    f"  echo '{json.dumps(tab_result)}'\n"
                    'elif [[ "$1" == "tab" && "$2" == "rename" ]]; then\n'
                    '  echo "$3|$4" >> "$HERDR_TEST_RENAME_CALLS"\n'
                    'elif [[ "$1" == "workspace" && "$2" == "list" ]]; then\n'
                    f"  echo '{json.dumps(workspace_result)}'\n"
                    'elif [[ "$1" == "notification" && "$2" == "show" ]]; then\n'
                    f"  if (( {notification_rc} != 0 )); then exit {notification_rc}; fi\n"
                    '  {\n'
                    '    printf "%s\\n" "title=$3"\n'
                    '    printf "%s\\n" "message=$5"\n'
                    '    printf "%s\\n" "sound=$7"\n'
                    '  } >> "$HERDR_TEST_EVENTS"\n'
                    # 実装は.result.shownで成否判定するため、exit 0時はJSON応答も返す
                    # （sound=falseのfallback経路は姉妹テストfullのHERDR_STUB_NOTIFICATION_SHOWNで担保済み）。
                    '  printf \'{"result":{"shown":true}}\'\n'
                    "fi\n",
                    encoding="utf-8",
                )
                fake_herdr.chmod(0o755)

            if review_session:
                key = hashlib.sha256(f"{agent}\0{session_id}".encode()).hexdigest()
                state_file = root / ".cache/herdr-review-sessions" / key
                state_file.parent.mkdir(parents=True)
                output = root / "review.md"
                if review_output is not None:
                    if review_output_state == "unreadable":
                        output.mkdir()
                    elif review_output_state != "missing":
                        output.write_text(review_output, encoding="utf-8")
                record = [agent, session_id, str(output)] if review_output is not None else [agent, session_id]
                state_file.write_text(review_record if review_record is not None else json.dumps(record), encoding="utf-8")
                if review_output is not None and review_output_state == "fresh":
                    os.utime(output, ns=(state_file.stat().st_mtime_ns + 1_000_000_000,) * 2)

            env = sanitized_env()
            # 実herdrの[[events]]フック環境にはLANGが無い。プラグイン冒頭の
            # export LANGフォールバックが無いとzshの${#x}/スライスがバイト単位に
            # なり日本語が壊れるため、テストでも剥がして実環境相当で検証する。
            for key in ("LANG", "LC_ALL", "LC_CTYPE"):
                env.pop(key, None)
            path_entries = [str(fake_bin)]
            if jq_present:
                real_jq = shutil.which("jq")
                self.assertIsNotNone(real_jq)
                path_entries.append(os.path.dirname(real_jq))
            path_entries.append("/usr/bin:/bin")
            if event_name == "pane.agent_status_changed":
                event_data = {
                    "pane_id": pane_id,
                    "workspace_id": workspace_id,
                    "agent_status": agent_status,
                    "agent": agent,
                }
            elif event_name == "pane.agent_detected":
                event_data = {
                    "pane_id": pane_id,
                    "workspace_id": workspace_id,
                    "agent": agent,
                }
            else:
                event_data = {
                    "pane_id": pane_id,
                    "workspace_id": workspace_id,
                }
            env.update(
                {
                    "HOME": str(root),
                    "HERDR_TEST_EVENTS": str(events),
                    "HERDR_TEST_RENAME_CALLS": str(rename_calls),
                    "CLAUDE_CONFIG_DIR": str(claude_home),
                    "CODEX_HOME": str(codex_home),
                    "HERDR_PLUGIN_STATE_DIR": str(state_root),
                    "HERDR_SOCKET_PATH": socket_path,
                    "XDG_CONFIG_HOME": str(root / "xdg"),
                    "SET": str(fake_repo) + "/",
                    "HERDR_PLUGIN_EVENT_JSON": json.dumps(
                        {
                            "event": event_name.replace(".", "_"),
                            "data": event_data,
                        }
                    ),
                    "HERDR_PLUGIN_EVENT": event_name,
                    "HERDR_PLUGIN_CONTEXT_JSON": json.dumps({"workspace_id": workspace_id}),
                    "HERDR_PANE_ID": pane_id,
                    "HERDR_WORKSPACE_ID": workspace_id,
                    "PATH": ":".join(path_entries),
                }
            )

            result = subprocess.run(
                ["zsh", str(PLUGIN_SCRIPT)],
                cwd=REPO_ROOT,
                env=env,
                text=True,
                capture_output=True,
                check=False,
            )
            event_lines = events.read_text(encoding="utf-8").splitlines() if events.exists() else []
            if rename_observer is not None:
                rename_observer.extend(
                    rename_calls.read_text(encoding="utf-8").splitlines()
                    if rename_calls.exists()
                    else []
                )
            return result, event_lines

    def test_review_completion_is_suppressed(self):
        for agent in ("claude", "codex"):
            with self.subTest(agent=agent):
                kwargs = {f"{agent}_transcript": getattr(self, f"{agent}_transcript_fixture")() if agent == "codex" else self.claude_summary_transcript()}
                result, events = self.run_plugin(agent=agent, review_session=True, **kwargs)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(events, [])

    def test_review_keeps_waiting_and_failed_analysis_notifications(self):
        cases = (
            dict(agent="claude", agent_status="blocked", claude_transcript=self.claude_summary_transcript()),
            dict(agent="codex", agent_status="blocked", codex_transcript=self.codex_transcript_fixture()),
            dict(agent="codex", codex_transcript=self.codex_transcript_fixture(assistant_text="どちらにしますか？")),
            dict(agent="claude", claude_transcript=None),
            dict(agent="claude", claude_transcript="not json"),
            dict(agent="codex", codex_transcript="not json"),
            dict(agent="codex", codex_transcript=None),
            dict(agent="claude", claude_transcript=self.claude_summary_transcript(), review_record="broken"),
            dict(agent="claude", claude_transcript=self.claude_summary_transcript(), review_record=json.dumps(["codex", "session-abc"])),
        )
        for case in cases:
            with self.subTest(case=case):
                result, events = self.run_plugin(review_session=True, **case)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(events)

    def test_codex_review_waiting_output_matches_only_fresh_readable_artifact(self):
        answer = "レビュー結果です。\n投稿する番号を指定してください。"
        transcript = self.codex_transcript_fixture(assistant_text=answer)
        cases = (
            ("fresh", answer.replace("\n", "  "), "done", True, False),
            ("missing", answer, "done", True, True),
            ("old", answer, "done", True, True),
            ("fresh", "異なる結果", "done", True, True),
            ("fresh", "", "done", True, True),
            ("unreadable", answer, "done", True, True),
            ("fresh", answer, "blocked", True, True),
            ("fresh", answer, "done", False, True),
        )
        for state, output, status, review, should_notify in cases:
            with self.subTest(state=state, output=output, status=status, review=review):
                renames = []
                result, events = self.run_plugin(
                    agent="codex", agent_status=status, codex_transcript=transcript,
                    review_session=review, review_output=output, review_output_state=state,
                    rename_observer=renames,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(bool(events), should_notify, events)
                self.assertEqual(renames, ["w1:t4|CODEX_IDWAIT4" if should_notify else "w1:t4|CODEX_IDDONE4"])

    def test_done_status_notifies_with_completion_title(self):
        result, events = self.run_plugin(agent="claude", agent_status="done")

        self.assertEqual(result.returncode, 0, result.stderr)
        title_line = next(line for line in events if line.startswith("title="))
        # 時刻(🕰️HH:MM:SS)は非決定的なため、プレフィックス一致のみ検証する。
        # タイトルは場所情報を持たない（🖥️は本文側の場所行にのみ出る）。
        self.assertTrue(
            title_line.startswith("title=CLAUDE_IDDONE Claude完了 🕰️"),
            title_line,
        )
        # tab名はclaudeの会話概要（title_text）採用時のbase_label由来（record_auto_label==true）。
        # base_labelはタブ処理ブロックで会話概要20字にtruncate済みのものが場所行にも使われる
        # （タブ名truncateはこの変更と無関係の既存挙動）。
        # Herdrのシステム通知音はdone。
        self.assertEqual(
            events[1:],
            [
                "message=Herdr通知をカスタマイズしてworkspace情報を表示",
                "🖥️ [7] ai-work : [2] Herdr通知をカスタマイズしてwork",
                "sound=done",
            ],
        )

    def test_blocked_status_notifies_with_waiting_title(self):
        result, events = self.run_plugin(agent="claude", agent_status="blocked")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("message=Herdr通知をカスタマイズしてworkspace情報を表示", events)
        # Herdrのシステム通知音はrequest。
        self.assertIn("sound=request", events)
        # タイトルは場所情報を持たない（🖥️は本文側の場所行にのみ出る）。
        self.assertTrue(
            any(
                line.startswith("title=CLAUDE_IDWAIT Claude入力待ち 🕰️")
                for line in events
            )
        )

    # 本セッションでライブ計測したnvim実タイトル（プロンプト外部エディタ編集中）
    EDITOR_TITLE = (
        "claude-prompt-93285509-1acc-4720-81fa-d5abaa99870a.md"
        " (/private/tmp/claude-501) - Nvim"
    )

    def test_editor_title_not_used_as_notify_body(self):
        # nvimがタイトルを所有中にdone/blockedイベントが走っても、Mac通知本文が
        # claude-prompt-….mdにならず、採用済み概要(state fileのlast_auto_label)へ
        # フォールバックする（タブ名ゲートと同じis-editor-set-title判定を共有）。
        result, events = self.run_plugin(
            agent="claude",
            agent_status="done",
            title_text=self.EDITOR_TITLE,
            initial_managed_label="採用済みの概要",
            initial_state_session_id="session-abc",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("message=採用済みの概要", events)

    def test_editor_title_without_state_falls_back_to_no_title(self):
        # 採用済み概要が無い（state file不在の）場合のフォールバック境界。
        result, events = self.run_plugin(
            agent="claude",
            agent_status="done",
            title_text=self.EDITOR_TITLE,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("message=(no title)", events)

    def test_analyzer_failure_skips_rename_and_uses_notification_fallback(self):
        rename_calls = []
        result, events = self.run_plugin(
            agent="claude",
            agent_status="done",
            title_text="判定不能な概要",
            initial_managed_label="採用済みの概要",
            initial_state_session_id="session-abc",
            rename_observer=rename_calls,
            break_label_analyzer=True,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(rename_calls, [])
        self.assertIn("message=採用済みの概要", events)

    def test_idle_working_unknown_do_not_notify(self):
        for agent_status in ("idle", "working", "unknown", ""):
            with self.subTest(agent_status=agent_status):
                result, events = self.run_plugin(agent_status=agent_status)

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(events, [])

    def test_non_status_events_do_not_notify(self):
        for event_name in ("pane.agent_detected", "pane.focused"):
            with self.subTest(event_name=event_name):
                result, events = self.run_plugin(
                    agent_status="done",
                    event_name=event_name,
                )

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(events, [])

    def test_codex_uses_its_own_id_emoji(self):
        result, events = self.run_plugin(agent="codex", agent_status="done")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(any(line.startswith("title=CODEX_IDDONE") for line in events))

    # --- codex通知本文のtranscript概要差し替え検証 ---
    # codexのterminal_title_strippedは会話概要として無意味なため、通知本文は
    # agent_session.value（codexのsession_id）で解決したtranscriptから
    # build_session_summary形式（tmuxフックと同形式）で生成する。claudeは従来どおり
    # title_textを本文に使う。選択肢プロンプトはcodex hookを発火させないため、
    # 通知経路自体はnotify-richのまま（blockedはherdr検知でのみ通知される）。

    @staticmethod
    def codex_transcript_fixture(
        assistant_text: str = "修正しました。テストも追加しています。",
        user_text: str = "通知のバグを修正して",
        include_messages: bool = True,
        followup_messages: tuple[str, ...] = (),
        earlier_assistant_text: str = "以前の応答です。",
    ) -> str:
        lines = [json.dumps({"type": "session_meta", "payload": {"id": "session-abc"}})]
        if include_messages:
            lines.append(
                json.dumps(
                    {
                        "timestamp": "2026-07-24T10:00:00.000Z",
                        "type": "response_item",
                        "payload": {
                            "type": "message",
                            "role": "user",
                            "content": [{"type": "input_text", "text": user_text}],
                        },
                    }
                )
            )
            if followup_messages:
                lines.append(json.dumps({
                    "type": "response_item", "payload": {
                        "type": "message", "role": "assistant",
                        "content": [{"type": "output_text", "text": earlier_assistant_text}],
                    },
                }))
            for text in followup_messages:
                lines.append(json.dumps({
                    "type": "response_item", "payload": {
                        "type": "message", "role": "user",
                        "content": [{"type": "input_text", "text": text}],
                    },
                }))
            lines.append(
                json.dumps(
                    {
                        "timestamp": "2026-07-24T10:05:02.000Z",
                        "type": "response_item",
                        "payload": {
                            "type": "message",
                            "role": "assistant",
                            "content": [{"type": "output_text", "text": assistant_text}],
                        },
                    }
                )
            )
        return "\n".join(lines) + "\n"

    def test_codex_done_notifies_with_transcript_summary(self):
        # 完了はタスク種別絵文字＋最新のアシスタントメッセージ。
        # 「修正」を含むユーザーメッセージ→💻。統計行は廃止済みのため出ない。
        # tab_label(既定"4")はcodexなので会話概要に置き換わらず場所行にそのまま出る。
        # Herdrのシステム通知音はdone。
        result, events = self.run_plugin(
            agent="codex",
            agent_status="done",
            codex_transcript=self.codex_transcript_fixture(followup_messages=(
                "設計を調査して", "Implement the plan.",
                '<send_user_message_question_reply>[{"answers": ["commit"]}]</send_user_message_question_reply>',
            )),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            events[1:],
            [
                "message=💻 修正しました。テストも追加しています。",
                "🖥️ [7] ai-work : [2] 4",
                "sound=done",
            ],
        )

    def test_codex_done_without_assistant_message_uses_latest_user_message(self):
        result, events = self.run_plugin(
            agent="codex",
            agent_status="done",
            codex_transcript=self.codex_transcript_fixture(
                assistant_text="", followup_messages=("最新の依頼です",), earlier_assistant_text="",
            ),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("message=💻 最新の依頼です", events)

    def test_codex_blocked_notifies_with_assistant_message(self):
        # 入力待ちはtmuxの✋応答待ちと同形式: ✋＋最終アシスタントメッセージ。
        # 統計行は廃止済みのため出ない。
        # Herdrのシステム通知音はrequest。
        result, events = self.run_plugin(
            agent="codex",
            agent_status="blocked",
            codex_transcript=self.codex_transcript_fixture(),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            events[1:],
            [
                "message=✋ 修正しました。テストも追加しています。",
                "🖥️ [7] ai-work : [2] 4",
                "sound=request",
            ],
        )

    def test_codex_done_with_pending_question_uses_wait_summary(self):
        # doneでもアシスタントが質問で終えた場合（WAITING_FOR_USER_RESPONSE=true）は
        # tmuxと同じく✋＋アシスタントメッセージを本文にする。
        renames = []
        result, events = self.run_plugin(
            agent="codex",
            agent_status="done",
            tab_label="[1] custom",
            rename_observer=renames,
            codex_transcript=self.codex_transcript_fixture(
                assistant_text="どちらの方式にしますか？",
                followup_messages=("Implement the plan.",)
            ),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("message=✋ どちらの方式にしますか？", events)
        self.assertTrue(events[0].startswith("title=CODEX_IDWAIT Codex応答待ち "), events)
        self.assertIn("sound=request", events)
        self.assertEqual(renames, ["w1:t4|[1] CODEX_IDWAITcustom"])

    def test_codex_waiting_label_requires_same_live_session_and_status(self):
        transcript = self.codex_transcript_fixture(assistant_text="どちらにしますか？")
        for change in ({"live_pane_status": "working"}, {"live_session_id": "other"}):
            with self.subTest(change=change):
                renames = []
                result, _ = self.run_plugin(agent="codex", codex_transcript=transcript,
                                            rename_observer=renames, **change)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(renames, ["w1:t4|CODEX_IDDONE4"])

    def test_codex_review_completion_label_with_posting_guidance(self):
        answer = "レビュー結果です。投稿する番号を指定してください。"
        guidance = (
            "",
            '\n\n> To post any findings as GitHub PR comments, use the `pr-comment-post` skill:'
            '\n> Tell me: "pr-comment-post スキルで 1 3 5 を投稿して" (specifying item numbers)',
            "\n\n> GitHub に指摘を投稿する場合は「`pr-comment-post` スキルで 1 3 を投稿して」"
            "のように番号を指定してください。\n\nレビュー用の一時ファイルは削除済みです。"
            "\n\n### 未完了・未決\nなし\n\n### 自己改善チェック\n該当なし",
        )
        for footer in guidance:
            with self.subTest(footer=footer):
                renames = []
                result, events = self.run_plugin(
                    agent="codex", codex_transcript=self.codex_transcript_fixture(assistant_text=answer + footer),
                    review_session=True, review_output=answer, rename_observer=renames,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(events, [])
                self.assertEqual(renames, ["w1:t4|CODEX_IDDONE4"])

        renames = []
        result, events = self.run_plugin(
            agent="codex",
            codex_transcript=self.codex_transcript_fixture(
                assistant_text=answer + guidance[-1] + "\n\n対象ブランチを教えてください。",
            ),
            review_session=True, review_output=answer, rename_observer=renames,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("sound=request", events)
        self.assertEqual(renames, ["w1:t4|CODEX_IDWAIT4"])

    def test_codex_review_completion_with_posting_guidance_among_followup_notes(self):
        output = "レビュー結果です。"
        for posting in (
            "GitHub に投稿する場合は「`pr-comment-post` スキルで 1 を投稿して」と指定してください。",
            "GitHub に指摘を投稿する場合は「`pr-comment-post` スキルで 1  3 を投稿して」"
            "のように番号を指定してください。",
        ):
            message = (
                f"{output}\n\nレビュー結果は[指定ファイル](/tmp/codex.md)に保存しました。{posting}"
                "\n\n### 推測・仮定\n再現テストで確認しました。"
                "\n\n### 未完了・未決\n- [ ] 指摘1の対応方針を PR 作成者が決める。"
                "\n\n### 自己改善チェック\n該当なし"
            )
            for followup in ("", "\n\n対象ブランチを教えてください。"):
                with self.subTest(posting=posting, followup=followup):
                    renames = []
                    result, events = self.run_plugin(
                        agent="codex", review_session=True, review_output=output,
                        codex_transcript=self.codex_transcript_fixture(assistant_text=message + followup),
                        rename_observer=renames,
                    )
                    self.assertEqual(result.returncode, 0, result.stderr)
                    if followup:
                        self.assertEqual(renames, ["w1:t4|CODEX_IDWAIT4"])
                        self.assertIn("sound=request", events)
                    else:
                        self.assertEqual(renames, ["w1:t4|CODEX_IDDONE4"])
                        self.assertEqual(events, [])

    def test_codex_done_with_implementation_model_menu_uses_wait_summary(self):
        message = ("Luna を推奨します。\n\n"
                   "1. Use Luna subagent (Recommended)\n"
                   "2. Continue with current model\n"
                   "3. Use Terra subagent\n"
                   "4. Use Sol subagent\n\n"
                   "番号で選べます。\n\n### 残っていること\n実装を続けます。")
        result, events = self.run_plugin(
            agent="codex", agent_status="done",
            codex_transcript=self.codex_transcript_fixture(assistant_text=message),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(events[0].startswith("title=CODEX_IDWAIT Codex応答待ち "), events)
        self.assertTrue(events[1].startswith("message=✋ Luna を推奨します。"), events)
        self.assertIn("sound=request", events)

    def test_codex_pending_question_notification_api_failure_uses_waiting_fallback(self):
        result, events = self.run_plugin(
            agent="codex",
            agent_status="done",
            notification_rc=1,
            codex_transcript=self.codex_transcript_fixture(
                assistant_text='"A" と "B"、\nどちらの方式にしますか？',
                followup_messages=("Implement the plan.",),
            ),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(events[0].startswith("title=CODEX_IDWAIT Codex応答待ち "), events)
        self.assertIn('message=✋ "A" と "B"、 どちらの方式にしますか？', events)
        self.assertIn("sound=Glass", events)

    def test_codex_long_message_truncates_at_character_boundary(self):
        # LANG無しの実herdr環境でも80文字truncateがバイト単位にならず文字境界で
        # 切れること（プラグイン冒頭の export LANG フォールバックの回帰ガード）。
        result, events = self.run_plugin(
            agent="codex",
            agent_status="done",
            codex_transcript=self.codex_transcript_fixture(assistant_text="あ" * 100, followup_messages=("別の依頼です",)),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        message_line = next(line for line in events if line.startswith("message="))
        self.assertEqual(message_line, "message=💻 " + "あ" * 75 + "...")
        self.assertNotIn("�", message_line)

    def test_codex_missing_transcript_falls_back_to_title(self):
        # session_idからtranscriptを解決できない場合は従来のtitle_text本文に
        # フォールバックする（通知自体は必ず出す — fail-safe方針）。
        result, events = self.run_plugin(agent="codex", agent_status="done")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(events[0].startswith("title=CODEX_IDDONE Codex完了 "), events)
        self.assertIn("sound=done", events)
        self.assertIn(
            "message=Herdr通知をカスタマイズしてworkspace情報を表示", events
        )

    def test_codex_empty_transcript_falls_back_to_title(self):
        # Empty transcripts and internal-only input both have zero ordinary requests.
        for include_messages in (False, True):
            with self.subTest(include_messages=include_messages):
                result, events = self.run_plugin(
                    agent="codex",
                    agent_status="done",
                    codex_transcript=self.codex_transcript_fixture(
                        include_messages=include_messages,
                        user_text="<send_user_message_question_reply>[]</send_user_message_question_reply>",
                    ),
                )

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(events[0].startswith("title=CODEX_IDDONE Codex完了 "), events)
                self.assertIn("sound=done", events)
                self.assertIn(
                    "message=Herdr通知をカスタマイズしてworkspace情報を表示", events
                )

    @staticmethod
    def claude_summary_transcript(assistant_text: str | None = "修正しました。") -> str:
        lines = [
            json.dumps(
                {"message": {"role": "user", "content": "バグを修正して"}},
                ensure_ascii=False,
            )
        ]
        if assistant_text is not None:
            lines.append(
                json.dumps(
                    {
                        "message": {
                            "role": "assistant",
                            "content": [{"type": "text", "text": assistant_text}],
                        }
                    },
                    ensure_ascii=False,
                )
            )
        return "\n".join(lines) + "\n"

    def test_claude_done_body_uses_transcript_summary(self):
        # 完了はcodexと同じ「タスク種別絵文字＋最新の応答」。terminal_titleは本文に出ない。
        result, events = self.run_plugin(
            agent="claude",
            agent_status="done",
            claude_transcript=self.claude_summary_transcript(),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("message=💻 修正しました。", events)
        self.assertNotIn(
            "message=Herdr通知をカスタマイズしてworkspace情報を表示", events
        )

    def test_claude_done_without_assistant_message_uses_latest_user_message(self):
        result, events = self.run_plugin(
            agent="claude",
            agent_status="done",
            claude_transcript=self.claude_summary_transcript(assistant_text=None),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("message=💻 バグを修正して", events)

    def test_claude_blocked_body_uses_wait_summary(self):
        result, events = self.run_plugin(
            agent="claude",
            agent_status="blocked",
            claude_transcript=self.claude_summary_transcript("どちらにしますか？"),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("message=✋ どちらにしますか？", events)

    def test_claude_done_missing_transcript_keeps_title_body(self):
        # transcript未解決はtitle_textへフォールバックする。
        result, events = self.run_plugin(
            agent="claude", agent_status="done", claude_transcript=None
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "message=Herdr通知をカスタマイズしてworkspace情報を表示", events
        )

    def test_claude_api_error_body_still_includes_location_line(self):
        # APIエラー停止時はnotify_bodyがエラー種別本文へ上書きされるが、場所行は
        # そのより後段で追記されるため、エラー時も場所を特定できるよう付く。
        api_error_transcript = "\n".join(
            [
                json.dumps(
                    {
                        "type": "assistant",
                        "isApiErrorMessage": True,
                        "error": "server_error",
                        "timestamp": "2026-07-11T12:00:00.000Z",
                        "message": {
                            "role": "assistant",
                            "stop_reason": "stop_sequence",
                            "content": [
                                {
                                    "type": "text",
                                    "text": "API Error: Connection closed mid-response.",
                                }
                            ],
                        },
                    }
                )
            ]
        ) + "\n"
        result, events = self.run_plugin(
            agent="claude",
            agent_status="done",
            claude_transcript=api_error_transcript,
            review_session=True,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "message=API Error: Connection closed mid-response.", events
        )
        self.assertIn("🖥️ [7] ai-work : [2] Herdr通知をカスタマイズしてwork", events)

    # claudeのdone完了通知はtranscript解析のPENDING_BACKGROUND_WORKでゲートされる
    # （async Agent完了待ち中のターン終了で誤報しない）。fixtureは
    # tests/shell/tmux/test_claude_transcript_analyze.py の launch_result_line 系と同形状。
    @staticmethod
    def claude_transcript_fixture(*, task_id: str = "abc123def", completed: bool) -> str:
        launch_text = (
            "Async agent launched successfully. (This tool result is internal metadata)\n"
            f"agentId: {task_id} (internal ID - do not mention to user)"
        )
        lines = [
            json.dumps(
                {"message": {"role": "user", "content": "テストスイートを実行して"}},
                ensure_ascii=False,
            ),
            json.dumps(
                {
                    "message": {
                        "role": "user",
                        "content": [
                            {
                                "type": "tool_result",
                                "tool_use_id": "toolu_x",
                                "content": [{"type": "text", "text": launch_text}],
                            }
                        ],
                    }
                }
            ),
        ]
        if completed:
            lines.append(
                json.dumps(
                    {
                        "message": {
                            "role": "user",
                            "content": (
                                f"<task-notification>\n<task-id>{task_id}</task-id>\n"
                                "<status>completed</status>\n</task-notification>"
                            ),
                        }
                    }
                )
            )
        return "\n".join(lines) + "\n"

    def test_claude_done_with_pending_background_work_skips_notification(self):
        result, events = self.run_plugin(
            agent="claude",
            agent_status="done",
            claude_transcript=self.claude_transcript_fixture(completed=False),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(events, [])

    def test_claude_done_after_background_completion_notifies(self):
        result, events = self.run_plugin(
            agent="claude",
            agent_status="done",
            claude_transcript=self.claude_transcript_fixture(completed=True),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(any(line.startswith("title=CLAUDE_IDDONE Claude完了") for line in events))

    def test_claude_done_missing_transcript_notifies(self):
        # transcript未解決（session_idに対応するjsonlが無い）はfail-safeで従来どおり通知。
        result, events = self.run_plugin(
            agent="claude", agent_status="done", claude_transcript=None
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(any(line.startswith("title=CLAUDE_IDDONE Claude完了") for line in events))

    def test_claude_blocked_ignores_pending_background_work(self):
        # 入力待ち(blocked)は承認待ち等の実要求なので、pending中でも通知を止めない。
        result, events = self.run_plugin(
            agent="claude",
            agent_status="blocked",
            claude_transcript=self.claude_transcript_fixture(completed=False),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(any(line.startswith("title=CLAUDE_IDWAIT Claude入力待ち") for line in events))

    def test_unrecognized_agent_falls_back_to_robot_emoji(self):
        result, events = self.run_plugin(agent="unknown-agent", agent_status="done")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(any(line.startswith("title=🤖DONE") for line in events))

    def test_title_never_contains_location_info(self):
        # タイトルは短さ優先で場所情報を持たない。🖥️は本文側の場所行にのみ出る
        # （旧screen_label機構の廃止をピン留めする否定アサート）。
        result, events = self.run_plugin(agent_status="done")

        self.assertEqual(result.returncode, 0, result.stderr)
        title_line = next(line for line in events if line.startswith("title="))
        self.assertNotIn("🖥️", title_line)

    def test_missing_tab_id_keeps_workspace_part_only(self):
        # tab_id が取れない -> tab get 自体が呼ばれず tab側の名前は空になるが、
        # workspace解決はtab_idと無関係に行われるため、場所行はws部分のみ残る。
        result, events = self.run_plugin(agent_status="done", include_tab_id=False)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("🖥️ [7] ai-work", events)

    def test_missing_tab_label_omits_tab_part_only(self):
        # tab get は成功するが応答の label が空 -> tab側の名前が空 -> 場所行はws側のみ
        # （会話概要へはフォールバックしない。title_text は概要置換を避けるため無効化）。
        # 区切り" : "はws側/tab側の両方が揃った時だけ挿入される。
        result, events = self.run_plugin(agent_status="done", tab_label="", title_text="")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("🖥️ [7] ai-work", events)
        self.assertNotIn("🖥️ [7] ai-work : ", events)

    def test_missing_workspace_label_omits_location_line_when_tab_also_missing(self):
        result, events = self.run_plugin(agent_status="done", ws_label="", tab_label="", title_text="")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any(line.startswith("🖥️") for line in events))

    def test_location_line_format_is_bracketed_index_and_colon_separated(self):
        # 会話概要への置換を避けるため title_text を無効化し、素のタブ名(tab_label)を使う。
        result, events = self.run_plugin(
            agent_status="done",
            ws_label="ws2",
            ws_number="7",
            tab_label="tab7",
            tab_number="2",
            title_text="",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("🖥️ [7] ws2 : [2] tab7", events)

    def test_index_shown_with_manual_tab_label_and_index(self):
        # 旧screen_labelは会話概要採用時(record_auto_label==true)に本文と被るとして
        # ":tab名"を省いていたが、場所行は本文と別内容(index+名前)なので被らない。
        # tab_label="[3] My Task"はHerdrデフォルト(連番)でも既存の管理ラベルでもない
        # 手動ラベルのため会話概要には置き換わらず(auto_managed==false)、tab_baseは
        # 装飾除去後の"My Task"のまま。この手動ラベルのケースでも場所行が省略されず
        # 出ることをピン留めする。
        rename_calls = []
        result, events = self.run_plugin(
            agent="claude",
            agent_status="done",
            ws_label="[2] ai-work",
            ws_number="2",
            tab_label="[3] My Task",
            tab_number="3",
            title_text="概要文",
            rename_observer=rename_calls,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("🖥️ [2] ai-work : [3] My Task", events)
        self.assertEqual(rename_calls, ["w1:t4|[3] CLAUDE_IDDONEMy Task"])

    def test_workspace_label_prefix_stripping_is_exact(self):
        cases = (
            ("one_digit_jump_index", "[9] team", "🖥️ [9] team : [2] My Task"),
            ("two_digit_text", "[10] team", "🖥️ [7] [10] team : [2] My Task"),
            ("non_numeric_text", "[x] team", "🖥️ [7] [x] team : [2] My Task"),
        )
        for name, ws_label, expected in cases:
            with self.subTest(case=name):
                result, events = self.run_plugin(
                    agent="claude",
                    agent_status="done",
                    ws_label=ws_label,
                    ws_number="9" if name == "one_digit_jump_index" else "7",
                    tab_label="My Task",
                    title_text="概要文",
                )

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(expected, events)

    def test_claude_manual_label_keeps_tab_name_in_location_line(self):
        # 手動タブ名（連番/Herdrデフォルトでない）は会話概要に置き換わらない
        # （record_auto_label==false）ので、場所行にそのままの名前が出る。
        result, events = self.run_plugin(
            agent="claude",
            agent_status="done",
            tab_label="My Task",
            title_text="概要文",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("🖥️ [7] ai-work : [2] My Task", events)

    def test_codex_keeps_tab_name_despite_conversation_summary(self):
        # codexは会話概要をタブ名に採用しない（record_auto_label==false）ため、
        # terminal_title_strippedが概要でも場所行のtab名は維持される。
        result, events = self.run_plugin(
            agent="codex",
            agent_status="done",
            tab_label="4",
            title_text="ここに会話概要が入る",
            codex_transcript=self.codex_transcript_fixture(),
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("🖥️ [7] ai-work : [2] 4", events)

    def test_location_line_does_not_truncate_long_names(self):
        # 旧screen_labelは10文字超で".."に丸めていたが、本文側の場所行は横幅に
        # 余裕があるためtruncateしない（10文字超の名前もフル表示される）。
        long_ws = "a" * 20
        long_tab = "あ" * 20
        result, events = self.run_plugin(
            agent_status="done",
            ws_label=long_ws,
            tab_label=long_tab,
            title_text="",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"🖥️ [7] {long_ws} : [2] {long_tab}", events)

    def test_location_line_omits_bracketed_index_when_number_missing(self):
        # index取得失敗はfail-safe: [N] だけ省いて名前は残す（場所行自体は消えない）。
        result, events = self.run_plugin(
            agent_status="done",
            ws_label="ai-work",
            ws_number="",
            tab_label="My Task",
            tab_number="",
            title_text="",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("🖥️ ai-work : My Task", events)

    def test_empty_conversation_title_uses_placeholder(self):
        result, events = self.run_plugin(agent_status="done", title_text="")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("message=(no title)", events)

    def test_pane_get_failure_skips_notification(self):
        result, events = self.run_plugin(agent_status="done", herdr_present=False)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(events, [])

    def test_empty_pane_result_skips_notification(self):
        # pane get succeeds but returns no usable pane fields (empty title -> placeholder).
        result, events = self.run_plugin(agent_status="done", pane_get_empty=True)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("message=(no title)", events)

    def test_notification_api_failure_uses_terminal_notifier_fallback(self):
        result, events = self.run_plugin(agent_status="done", notification_rc=1)

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("sound=Hero", events)
        self.assertIn("group=claude-session-abc", events)

    def test_gemini_done_does_not_notify(self):
        # Gemini has no Herdr installer integration; its agent_status is derived solely
        # from screen-manifest detection and oscillates, firing this gate many times per
        # response. Gemini opts out of notify-rich entirely (see the agent=="gemini"
        # guard) and notifies via its own hooks instead (ai/gemini/hooks/notification.sh).
        result, events = self.run_plugin(agent="gemini", agent_status="done")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(events, [])

    def test_gemini_blocked_does_not_notify(self):
        result, events = self.run_plugin(agent="gemini", agent_status="blocked")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(events, [])


class HerdrPluginTabIconTest(unittest.TestCase):
    """notify-on-agent-status.sh のタブ名アイコン付与ロジック単体テスト。

    fake herdr に `tab get` / `tab rename` の応答を追加し、agent_status→絵文字
    マッピング・スタック防止・idle/unknown時の除去・カスタムラベル保持を検証する。
    """

    def run_plugin(
        self,
        *,
        agent: str = "claude",
        agent_status: str = "done",
        tab_status: str = "done",
        current_label: str = "1",
        pane_id: str = "w1:p7",
        tab_id: str = "w1:t1",
        workspace_id: str = "w1",
        include_tab_id: bool = True,
        title_text: str = "title",
        event_name: str = "pane.agent_status_changed",
        initial_managed_label: str | None = None,
        initial_state_session_id: str | None = None,
        state_observer: list[str | None] | None = None,
        socket_path: str = "/tmp/herdr.sock",
        include_pane_agent_key: bool | None = None,
        input_wait_marker: str | None = None,
        marker_age_seconds: int = 0,
        marker_observer: list[str | None] | None = None,
        shell_status_state: str | None = None,
        shell_status_state_observer: list[str | None] | None = None,
        break_status_icon_source: bool = False,
        break_editor_predicate: bool = False,
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            fake_repo = root / "repo"
            fake_bin = root / "bin"
            fake_bin.mkdir()
            rename_calls = root / "rename_calls"
            state_root = root / "state"
            cache_dir = root / "cache"

            def state_key(value: str) -> str:
                return "".join(
                    char if char.isascii() and (char.isalnum() or char in "._-") else "_"
                    for char in value
                )

            state_file = (
                state_root
                / "tab-labels"
                / state_key(socket_path)
                / state_key(tab_id)
            )
            if initial_managed_label is not None:
                state_file.parent.mkdir(parents=True)
                # 2行目（採用時session_id）は省略可: 省略時は旧1行形式を再現する
                state_content = initial_managed_label + "\n"
                if initial_state_session_id is not None:
                    state_content += initial_state_session_id + "\n"
                state_file.write_text(state_content, encoding="utf-8")

            # シェル所有✋マーカー（herdr_status_icon.shと同じキー式）。存在中は
            # プラグインが状態グリフを✋にピン留めすることを検証する
            marker_file = (
                cache_dir
                / "herdr-shell-status"
                / state_key(socket_path)
                / state_key(tab_id)
            )
            if input_wait_marker is not None:
                marker_file.parent.mkdir(parents=True)
                marker_file.write_text(input_wait_marker + "\n", encoding="utf-8")
                if marker_age_seconds:
                    past = marker_file.stat().st_mtime - marker_age_seconds
                    os.utime(marker_file, (past, past))

            # シェル所有✅/❌状態キャッシュ。pane.focused でだけ
            # clear_herdr_shell_status_state が消すことを検証する
            shell_state_file = (
                cache_dir
                / "herdr-shell-status-state"
                / state_key(socket_path)
                / state_key(tab_id)
            )
            if shell_status_state is not None:
                shell_state_file.parent.mkdir(parents=True, exist_ok=True)
                shell_state_file.write_text(
                    shell_status_state + "\n", encoding="utf-8"
                )

            dependencies = {
                "shell/zsh/alias/notification.zsh": (
                    'function notify() { :; }\n'
                ),
            }
            for relative_path, content in dependencies.items():
                file_path = fake_repo / relative_path
                file_path.parent.mkdir(parents=True, exist_ok=True)
                file_path.write_text(content, encoding="utf-8")
            # tmux_emoji.conf / tmux_emoji.py / tmux_window_name.py はリポジトリの実物を
            # そのまま使う。strip_emoji_prefixはUnicode絵文字専用のパターンなので、ASCII
            # スタブ絵文字では剥がれず、スタック防止・idle除去のテストが検証できない。
            # tmux_window_name.py はプラグインが is-herdr-default-label CLI サブコマンドで
            # 呼び出す（既知agentラベル→会話概要への差し替え判定）。
            fake_tmux_dir = fake_repo / "shell/tmux"
            fake_tmux_dir.mkdir(parents=True, exist_ok=True)
            # herdr_status_icon.sh はプラグインが✋マーカーreadヘルパーとしてsourceする。
            # コピーし忘れるとsource失敗がfail-safeで握り潰されピンが動かないまま
            # テストが緑になるため、ピン発火を直接アサートするテストと対で守る。
            for name in (
                "tmux_emoji.conf",
                "tmux_emoji.py",
                "tmux_window_name.py",
            ):
                real_file = REPO_ROOT / "shell/tmux" / name
                (fake_tmux_dir / name).write_text(
                    real_file.read_text(encoding="utf-8"), encoding="utf-8"
                )
            # herdr_status_icon.sh は shell/herdr/ 側（run_plugin と同じ理由）。
            fake_herdr_dir = fake_repo / "shell/herdr"
            fake_herdr_dir.mkdir(parents=True, exist_ok=True)
            (fake_herdr_dir / "herdr_status_icon.sh").write_text(
                (REPO_ROOT / "shell/herdr/herdr_status_icon.sh").read_text(encoding="utf-8"),
                encoding="utf-8",
            )

            # source失敗時もプラグインが落ちないこと（focusクリアと✋ピンが
            # 無効になるだけ）を検証するためのスタブ。
            if break_status_icon_source:
                (fake_herdr_dir / "herdr_status_icon.sh").write_text(
                    "return 1\n", encoding="utf-8"
                )

            # 統合analyzerがクラッシュ相当で終わる状況を再現するスタブ。
            # プラグインが判定不能時にrenameしない（fail-closed）ことの検証用。
            if break_editor_predicate:
                (fake_tmux_dir / "tmux_window_name.py").write_text(
                    "import sys\n"
                    'cmd = sys.argv[1] if len(sys.argv) > 1 else ""\n'
                    'if cmd == "analyze-herdr-label":\n'
                    "    sys.exit(2)\n"
                    "sys.exit(64)\n",
                    encoding="utf-8",
                )

            # 実環境ではagent未検出paneのpane getにagent/agent_sessionキー自体が
            # 存在しない。include_pane_agent_key=None（既定）はその実挙動に合わせ、
            # agentが空ならキーを省略する。Trueで空文字キー明示の境界も再現できる。
            if include_pane_agent_key is None:
                include_pane_agent_key = bool(agent)
            pane_result = {
                "result": {
                    "pane": {
                        **({"agent": agent} if include_pane_agent_key else {}),
                        "agent_status": agent_status,
                        "terminal_title_stripped": title_text,
                        **(
                            {"agent_session": {"value": "session-abc"}}
                            if agent
                            else {}
                        ),
                        **({"tab_id": tab_id} if include_tab_id else {}),
                    }
                }
            }
            tab_result = {
                "result": {
                    "tab": {
                        "agent_status": tab_status,
                        "label": current_label,
                    }
                }
            }
            workspace_result = {
                "result": {"workspaces": [{"workspace_id": workspace_id, "number": 1}]}
            }
            fake_herdr = fake_bin / "herdr"
            fake_herdr.write_text(
                "#!/bin/bash\n"
                'if [[ "$1" == "pane" && "$2" == "get" ]]; then\n'
                f"  echo '{json.dumps(pane_result)}'\n"
                'elif [[ "$1" == "tab" && "$2" == "get" ]]; then\n'
                f"  echo '{json.dumps(tab_result)}'\n"
                'elif [[ "$1" == "tab" && "$2" == "rename" ]]; then\n'
                '  echo "$3 $4" >> "$HERDR_TEST_RENAME_CALLS"\n'
                'elif [[ "$1" == "workspace" && "$2" == "list" ]]; then\n'
                f"  echo '{json.dumps(workspace_result)}'\n"
                "fi\n",
                encoding="utf-8",
            )
            fake_herdr.chmod(0o755)

            env = sanitized_env()
            # NotifyTest側と同じく、LANG無しの実herdrフック環境を再現する
            # （日本語ラベルのtruncate ${title_text[1,20]} が文字単位で切れることの保証）。
            for key in ("LANG", "LC_ALL", "LC_CTYPE"):
                env.pop(key, None)
            real_jq = shutil.which("jq")
            self.assertIsNotNone(real_jq)
            path_entries = [str(fake_bin), os.path.dirname(real_jq), "/usr/bin:/bin"]
            if event_name == "pane.agent_status_changed":
                event_data = {
                    "pane_id": pane_id,
                    "workspace_id": workspace_id,
                    "agent_status": agent_status,
                    "agent": agent,
                }
            elif event_name == "pane.agent_detected":
                event_data = {
                    "pane_id": pane_id,
                    "workspace_id": workspace_id,
                    "agent": agent,
                }
            else:
                event_data = {
                    "pane_id": pane_id,
                    "workspace_id": workspace_id,
                }
            env.update(
                {
                    "HERDR_TEST_EVENTS": str(root / "events"),
                    "HERDR_TEST_RENAME_CALLS": str(rename_calls),
                    "SET": str(fake_repo) + "/",
                    "HERDR_PLUGIN_EVENT_JSON": json.dumps(
                        {
                            "event": event_name.replace(".", "_"),
                            "data": event_data,
                        }
                    ),
                    "HERDR_PLUGIN_EVENT": event_name,
                    "HERDR_PLUGIN_CONTEXT_JSON": json.dumps(
                        {"workspace_id": workspace_id, "tab_label": "2"}
                    ),
                    "HERDR_PLUGIN_STATE_DIR": str(state_root),
                    "HERDR_SOCKET_PATH": socket_path,
                    "XDG_CONFIG_HOME": str(root / "xdg"),
                    "HERDR_PANE_ID": pane_id,
                    "HERDR_WORKSPACE_ID": workspace_id,
                    "PATH": ":".join(path_entries),
                    # 実環境 ~/.cache のマーカーがテストへ漏れ込まないよう必ず隔離する
                    "XDG_CACHE_HOME": str(cache_dir),
                }
            )

            result = subprocess.run(
                ["zsh", str(PLUGIN_SCRIPT)],
                cwd=REPO_ROOT,
                env=env,
                text=True,
                capture_output=True,
                check=False,
            )
            calls = (
                rename_calls.read_text(encoding="utf-8").splitlines()
                if rename_calls.exists()
                else []
            )
            if state_observer is not None:
                state_observer.append(
                    state_file.read_text(encoding="utf-8").rstrip("\n")
                    if state_file.exists()
                    else None
                )
            if marker_observer is not None:
                marker_observer.append(
                    marker_file.read_text(encoding="utf-8").rstrip("\n")
                    if marker_file.exists()
                    else None
                )
            if shell_status_state_observer is not None:
                shell_status_state_observer.append(
                    shell_state_file.read_text(encoding="utf-8").rstrip("\n")
                    if shell_state_file.exists()
                    else None
                )
            return result, calls

    def test_working_status_renames_tab_with_ongoing_icon(self):
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="1",
            title_text="",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️🤖1"])

    def test_blocked_status_renames_tab_with_waiting_icon(self):
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="blocked",
            tab_status="blocked",
            current_label="1",
            title_text="",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️✋1"])

    def test_done_status_renames_tab_with_completed_icon(self):
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="done",
            tab_status="done",
            current_label="1",
            title_text="",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️✅1"])

    def test_idle_status_strips_icon_back_to_base_label(self):
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="idle",
            tab_status="idle",
            current_label="✴️🤖1",
            title_text="",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 1"])

    def test_unknown_status_strips_icon_back_to_base_label(self):
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="unknown",
            tab_status="unknown",
            current_label="✴️✅1",
            title_text="",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 1"])

    def test_existing_icon_is_replaced_not_stacked(self):
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="✴️✅1",
            title_text="",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️🤖1"])

    def test_jump_index_stays_outside_identifier_during_status_change(self):
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="[2] ✴️✅1",
            title_text="",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 [2] ✴️🤖1"])

    def test_indexed_label_is_stable_on_repeated_event(self):
        for event_name in (
            "pane.focused",
            "pane.agent_detected",
            "pane.agent_status_changed",
        ):
            with self.subTest(event_name=event_name):
                result, calls = self.run_plugin(
                    agent="claude",
                    agent_status="working",
                    tab_status="working",
                    current_label="[2] ✴️🤖1",
                    title_text="",
                    event_name=event_name,
                )

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(calls, [])

    def test_codex_uses_its_own_id_emoji(self):
        result, calls = self.run_plugin(
            agent="codex",
            agent_status="working",
            tab_status="working",
            current_label="1",
            title_text="",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 🪷🤖1"])

    def test_codex_numeric_label_is_not_replaced_by_conversation_title(self):
        # Conversation-title labeling is claude-only; codex keeps its identifier
        # emoji + status icon but the numeric label is left untouched even though
        # codex also sets terminal_title_stripped to a conversation summary.
        state = []
        result, calls = self.run_plugin(
            agent="codex",
            agent_status="working",
            tab_status="working",
            current_label="1",
            title_text="ここに会話概要が入る",
            state_observer=state,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 🪷🤖1"])
        self.assertEqual(state, [None])

    def test_codex_custom_label_survives_conversation_title(self):
        result, calls = self.run_plugin(
            agent="codex",
            agent_status="done",
            tab_status="done",
            current_label="gm",
            title_text="ここに会話概要が入る",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 🪷✅gm"])

    def test_gemini_working_does_not_rename_tab(self):
        # Gemini opts out of notify-rich entirely (tab renaming included), not just
        # notifications — see the agent=="gemini" guard near the top of the script.
        result, calls = self.run_plugin(
            agent="gemini",
            agent_status="working",
            tab_status="working",
            current_label="1",
            title_text="",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [])

    def test_unrecognized_agent_falls_back_to_robot_emoji(self):
        result, calls = self.run_plugin(
            agent="unknown-agent",
            agent_status="working",
            tab_status="working",
            current_label="1",
            title_text="",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 🤖🤖1"])

    def test_custom_label_is_preserved_across_status_changes(self):
        result, calls = self.run_plugin(
            agent="claude", agent_status="working", tab_status="working", current_label="gm"
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️🤖gm"])

    def test_no_rename_when_label_already_matches(self):
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="✴️🤖1",
            title_text="",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [])

    def test_missing_tab_id_skips_rename(self):
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="1",
            include_tab_id=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [])

    def test_default_numeric_label_is_replaced_by_conversation_title(self):
        state = []
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="1",
            title_text="ここに会話概要が入る",
            state_observer=state,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️🤖ここに会話概要が入る"])
        self.assertEqual(state, ["ここに会話概要が入る\nsession-abc"])

    def test_indexed_default_label_adopts_conversation_title_inside_prefix(self):
        state = []
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="[2] 1",
            title_text="ここに会話概要が入る",
            state_observer=state,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 [2] ✴️🤖ここに会話概要が入る"])
        self.assertEqual(state, ["ここに会話概要が入る\nsession-abc"])

    def test_conversation_title_length_boundary(self):
        cases = (
            (19, 19),
            (20, 20),
            (21, 20),
        )
        for input_length, expected_length in cases:
            with self.subTest(input_length=input_length):
                title_text = "あ" * input_length
                result, calls = self.run_plugin(
                    agent="claude",
                    agent_status="working",
                    tab_status="working",
                    current_label="1",
                    title_text=title_text,
                )

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(calls, ["w1:t1 ✴️🤖" + "あ" * expected_length])

    def test_custom_label_is_not_replaced_by_conversation_title(self):
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="gm",
            title_text="ここに会話概要が入る",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️🤖gm"])

    def test_multi_digit_numeric_label_is_replaced_by_conversation_title(self):
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="42",
            title_text="概要テキスト",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️🤖概要テキスト"])

    def test_placeholder_conversation_title_falls_back_to_current_label(self):
        for title_text in ("", "Claude Code", "Codex", "Gemini"):
            with self.subTest(title_text=title_text):
                state = []
                result, calls = self.run_plugin(
                    agent="claude",
                    agent_status="working",
                    tab_status="working",
                    current_label="1",
                    title_text=title_text,
                    event_name="pane.focused",
                    state_observer=state,
                )

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(calls, ["w1:t1 ✴️🤖1"])
                self.assertEqual(state, [None])

    def test_placeholder_title_restores_last_managed_label(self):
        # 復元はstateのsession_idが発火paneのsessionと一致する時のみ
        # （同一セッション中の一時的なデフォルトラベル復帰への追従）。
        for title_text in ("", "Claude Code", "Codex", "Gemini"):
            with self.subTest(title_text=title_text):
                state = []
                result, calls = self.run_plugin(
                    agent="claude",
                    agent_status="working",
                    tab_status="working",
                    current_label="Claude Code",
                    title_text=title_text,
                    event_name="pane.focused",
                    initial_managed_label="直前の概要",
                    initial_state_session_id="session-abc",
                    state_observer=state,
                )

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(calls, ["w1:t1 ✴️🤖直前の概要"])
                self.assertEqual(state, ["直前の概要\nsession-abc"])

    def test_known_agent_default_label_is_replaced_by_conversation_title(self):
        # HerdrがAI検出タブに自動命名する既知ラベル（'Claude Code'等）も、
        # 連番数字と同様に会話概要へ差し替える対象。
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="done",
            tab_status="done",
            current_label="Claude Code",
            title_text="タブ名の修正作業",
            event_name="pane.agent_detected",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️✅タブ名の修正作業"])

    def test_known_agent_default_label_working_icon(self):
        # 会話概要でのラベル差し替えはclaude限定。codexのHerdrデフォルトラベル
        # （"Codex"）は概要へは差し替わらず、識別絵文字＋状態アイコンのみ付く。
        result, calls = self.run_plugin(
            agent="codex",
            agent_status="working",
            tab_status="working",
            current_label="Codex",
            title_text="バグ調査",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 🪷🤖Codex"])

    def test_cwd_path_title_is_not_adopted_as_label(self):
        # AI起動直後などterminal_titleがcwdフルパスになっている瞬間にプラグインが
        # 発火しても、フルパスは会話概要とみなさずタブ名に採用しない
        # （ai-all/review実行時にタブ名がフルパス化する回帰のガード）。
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="Claude Code",
            title_text="/Users/a13596/Desktop/repository/SettingFiles",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️🤖Claude Code"])

    def test_cwd_path_title_codex(self):
        # 先頭20文字で切れたフルパス断片（実バグ再現形）でも同様に採用しない。
        result, calls = self.run_plugin(
            agent="codex",
            agent_status="working",
            tab_status="working",
            current_label="Codex",
            title_text="/Users/a13596/Deskt",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 🪷🤖Codex"])

    def test_legit_slash_title_still_adopted(self):
        # スラッシュを含む正当な会話概要（スペースを伴う）まで誤って弾かないことの
        # 回帰防止（is_herdr_default_labelのパス判定はスペース無しに限定している）。
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="Claude Code",
            title_text="feat/x を実装",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️🤖feat/x を実装"])

    # ライブ計測したnvim実タイトル（Claudeプロンプトの外部エディタ編集中）
    EDITOR_TITLE = (
        "claude-prompt-93285509-1acc-4720-81fa-d5abaa99870a.md"
        " (/private/tmp/claude-501) - Nvim"
    )

    def test_editor_prompt_title_is_not_adopted_as_label(self):
        # Claudeが$EDITOR(nvim)を起動して待っている間、ペインのOSC 2タイトルは
        # nvimが所有しclaude-prompt-<uuid>.mdになる。agent=="claude"のままでも
        # このタイトルは会話概要ではないため採用しない（タブ名化けバグの直接ガード）。
        state = []
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="Claude Code",
            title_text=self.EDITOR_TITLE,
            state_observer=state,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️🤖Claude Code"])
        # 不採用なのでstate fileへの永続化（名前の固着）も起きない
        self.assertEqual(state, [None])

    def test_editor_prompt_title_preserves_existing_summary(self):
        # 採用済み概要ラベルが付いたタブでnvimを開いてもラベルと状態が保持される
        # （ユーザー可視のバグを直接エンコードするテスト）。
        state = []
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="採用済みの概要",
            title_text=self.EDITOR_TITLE,
            initial_managed_label="採用済みの概要",
            initial_state_session_id="session-abc",
            state_observer=state,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️🤖採用済みの概要"])
        self.assertEqual(state, ["採用済みの概要\nsession-abc"])

    def test_summary_restored_after_editor_exits(self):
        # nvimイベント→本物の概要イベントの2連続で、2回目に概要が採用される
        # （自動回復の証明。汚染state fileのクリーンアップ処理を入れない判断の根拠:
        # auto_managedの錨が残る限り次の本物概要で自然に上書きされる）。
        state_after_editor = []
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="採用済みの概要",
            title_text=self.EDITOR_TITLE,
            initial_managed_label="採用済みの概要",
            initial_state_session_id="session-abc",
            state_observer=state_after_editor,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(state_after_editor, ["採用済みの概要\nsession-abc"])

        # run_pluginは呼び出しごとに隔離環境を作るため、1回目の終了状態
        # （ラベル・state file）を2回目の初期状態として明示的に引き継ぐ。
        state_after_summary = []
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="採用済みの概要",
            title_text="新しい概要",
            initial_managed_label="採用済みの概要",
            initial_state_session_id="session-abc",
            state_observer=state_after_summary,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️🤖新しい概要"])
        self.assertEqual(state_after_summary, ["新しい概要\nsession-abc"])

    def test_commit_editmsg_title_is_not_adopted_as_label(self):
        # claude pane内でgit commitのエディタが開いた場合も同様に採用しない
        # （VCS編集メッセージ名はsuffix付き実形式で届く）。
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="Claude Code",
            title_text="COMMIT_EDITMSG (~/Desktop/repository/SettingFiles/.git) - Nvim",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️🤖Claude Code"])

    def test_slug_summary_still_adopted(self):
        # スペース無しハイフンスラッグの正当概要は採用される（実測で概要の約4割が
        # この形式。拡張子リスト等の汎用ヒューリスティックへの回帰を防ぐカナリア）。
        state = []
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="Claude Code",
            title_text="mdts-plan-single-file-review",
            state_observer=state,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️🤖mdts-plan-single-fil"])
        self.assertEqual(state, ["mdts-plan-single-fil\nsession-abc"])

    def test_predicate_failure_falls_closed(self):
        # 統合analyzerが失敗した場合、判定不能値によるrenameを止める。
        # 通知処理は後段fallbackへ継続する契約のrename側回帰ガード。
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="Claude Code",
            title_text="正当な概要だが判定不能",
            break_editor_predicate=True,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [])

    def test_known_agent_default_label_without_title_keeps_label(self):
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="done",
            tab_status="done",
            current_label="Claude Code",
            title_text="",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️✅Claude Code"])

    def test_manual_label_is_not_replaced_by_conversation_title(self):
        # 数字でも既知agent自動命名名でもないラベルは、ユーザーが手動で付けた
        # 名前とみなし温存する（差し替え対象外）。
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="done",
            tab_status="done",
            current_label="My Task",
            title_text="概要文",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️✅My Task"])

    def test_worktree_slug_remains_manual_while_status_updates_for_both_agents(self):
        for agent, identifier in (("claude", "✴️"), ("codex", "🪷")):
            with self.subTest(agent=agent):
                result, calls = self.run_plugin(
                    agent=agent,
                    agent_status="done",
                    tab_status="done",
                    current_label=f"[4] {identifier}🤖worktree-tab-name",
                    title_text="different-conversation-summary",
                )

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(
                    calls,
                    [f"w1:t1 [4] {identifier}✅worktree-tab-name"],
                )

    def test_pane_focus_refreshes_managed_conversation_title(self):
        state = []
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="✴️🤖古い概要",
            title_text="新しい概要",
            event_name="pane.focused",
            initial_managed_label="古い概要",
            state_observer=state,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️🤖新しい概要"])
        self.assertEqual(state, ["新しい概要\nsession-abc"])

    def test_pane_focus_preserves_manual_label_after_managed_label(self):
        state = []
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="✴️🤖手動名",
            title_text="新しい概要",
            event_name="pane.focused",
            initial_managed_label="古い概要",
            state_observer=state,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [])
        self.assertEqual(state, ["古い概要"])

    def test_non_agent_pane_title_is_not_adopted(self):
        # 非AI pane（Nvim等）のターミナルタイトルは会話概要ではないため、
        # デフォルト連番ラベルでもタブ名に採用しない
        # （git commit時のCOMMIT_EDITMSG乗っ取りの回帰ガード）。
        # agentキー欠落（実環境の非agent pane）と空文字キーの両境界を検証する。
        for include_pane_agent_key in (False, True):
            with self.subTest(include_pane_agent_key=include_pane_agent_key):
                state = []
                result, calls = self.run_plugin(
                    agent="",
                    tab_status="unknown",
                    current_label="3",
                    title_text="COMMIT_EDITMSG + (~/repos/x/.git) - Nvim",
                    event_name="pane.focused",
                    include_pane_agent_key=include_pane_agent_key,
                    state_observer=state,
                )

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(calls, [])
                self.assertEqual(state, [None])

    def test_non_agent_pane_does_not_readopt_via_state_file(self):
        # 過去に自動管理されたタブ（ラベル==状態ファイル値）でも、非AI paneの
        # タイトルでは再差し替えせずラベルと状態ファイルを温存する。
        state = []
        result, calls = self.run_plugin(
            agent="",
            tab_status="unknown",
            current_label="eternal-generate",
            title_text="COMMIT_EDITMSG + (~/repos/x/.git) - Nvim",
            event_name="pane.focused",
            initial_managed_label="eternal-generate",
            state_observer=state,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [])
        self.assertEqual(state, ["eternal-generate"])

    def test_replaced_label_is_stable_on_next_fire(self):
        state = []
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="done",
            tab_status="done",
            current_label="✴️✅タブ名の修正作業",
            title_text="タブ名の修正作業",
            event_name="pane.focused",
            initial_managed_label="タブ名の修正作業",
            state_observer=state,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [])
        # ラベルは同一でも旧1行stateはsession_id付きの2行形式へ書き直される
        self.assertEqual(state, ["タブ名の修正作業\nsession-abc"])

    # --- タブID再利用×stale stateの復元ガード検証 ---
    # HerdrのタブIDはサーバー再起動で再利用されるため、過去セッションのstateが
    # 同一キーの無関係な新規タブに概要ラベルを「復元」してしまうバグの回帰ガード。

    def test_stale_state_is_not_restored_onto_unrelated_new_tab(self):
        # 本命バグ: agent不在の新規タブ（デフォルト連番ラベル）に、再利用タブIDの
        # stale stateから過去概要が付いてはならない。agentが居ないタブでは
        # stateをstaleとして自己削除する。旧1行形式・session不一致の両方を検証。
        for state_session_id in (None, "session-old"):
            with self.subTest(state_session_id=state_session_id):
                state = []
                result, calls = self.run_plugin(
                    agent="",
                    tab_status="unknown",
                    current_label="2",
                    title_text="",
                    event_name="pane.focused",
                    initial_managed_label="過去の概要",
                    initial_state_session_id=state_session_id,
                    state_observer=state,
                )

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(calls, [])
                self.assertEqual(state, [None])

    def test_stale_state_not_restored_for_different_claude_session(self):
        # 再利用タブIDで新しいclaudeセッションが動き出した場合も過去概要は
        # 復元しない。ただしタブ内にagentが居る間はstateを削除しない
        # （タイトル確定後の採用パスが新session_idで上書きする）。
        state = []
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="2",
            title_text="",
            event_name="pane.focused",
            initial_managed_label="過去の概要",
            initial_state_session_id="session-old",
            state_observer=state,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️🤖2"])
        self.assertEqual(state, ["過去の概要\nsession-old"])

    def test_stale_state_survives_on_idle_tab(self):
        # idleはタブ内の別paneがclaudeを保持している可能性があるため、
        # session不一致でもstateを削除しない（マルチpaneタブ保護）。
        state = []
        result, calls = self.run_plugin(
            agent="",
            tab_status="idle",
            current_label="2",
            title_text="",
            event_name="pane.focused",
            initial_managed_label="過去の概要",
            state_observer=state,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [])
        self.assertEqual(state, ["過去の概要"])

    # --- シェル所有✋マーカー存在中のグリフピン留め検証 ---
    # プラグインのラベル再構築（agent_status由来アイコン＋会話概要追従）が、シェルが
    # 設置した入力待ち✋を潰さないこと（優先度 ✋>❌>🤖>✅ の維持）を検証する。

    def test_marker_pins_wait_over_working_icon(self):
        # ピンが実際に発火したことをrename引数で直接アサートする（fake repoへの
        # herdr_status_icon.shコピー漏れはこのテストが検出する）
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="✴️✋1",
            title_text="",
            input_wait_marker="✋",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [])

    def test_marker_pins_wait_over_completed_icon(self):
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="done",
            tab_status="done",
            current_label="✴️✋1",
            title_text="",
            input_wait_marker="✋",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [])

    def test_marker_pin_updates_icon_when_label_lacks_it(self):
        # 現ラベルに✋が無い（プラグインが一度潰した後など）場合はピンで復元する
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="✴️🤖1",
            title_text="",
            input_wait_marker="✋",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️✋1"])

    def test_idle_marker_pins_idle_over_working_icon(self):
        # ⏸️マーカー中にAIが作業中なら、✋同様に⏸️へピン留めする
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="✴️🤖1",
            title_text="",
            input_wait_marker="⏸️",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️⏸️1"])

    def test_idle_marker_does_not_hide_ai_blocked_wait(self):
        # 優先度 ✋>⏸️。分割タブで別ペインの推測⏸️が、AIの確実な入力待ち✋を隠さない
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="blocked",
            tab_status="blocked",
            current_label="✴️🤖1",
            title_text="",
            input_wait_marker="⏸️",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️✋1"])

    def test_marker_pin_keeps_jump_index_outermost(self):
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="[2] ✴️🤖1",
            title_text="",
            input_wait_marker="✋",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 [2] ✴️✋1"])

    def test_marker_preserves_wait_on_agentless_pane_focus(self):
        # AI未検出タブ（tab_status空）のpane.focusedは従来アイコンを全部剥がして
        # いた。マーカー存在中は✋を維持し、renameも発生しない
        result, calls = self.run_plugin(
            agent="",
            agent_status="",
            tab_status="",
            current_label="✋main",
            title_text="",
            event_name="pane.focused",
            input_wait_marker="✋",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, [])

    def test_marker_pin_keeps_conversation_title_follow(self):
        # ピンはグリフだけ差し替え、会話概要へのベース名追従とstate file記録は
        # そのまま活きる（state fileには素のタイトルが入る）
        state = []
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="1",
            title_text="タブ名の修正作業",
            input_wait_marker="✋",
            state_observer=state,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️✋タブ名の修正作業"])
        self.assertEqual(state, ["タブ名の修正作業\nsession-abc"])

    def test_stale_marker_is_ignored_and_deleted(self):
        markers = []
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="✴️✋1",
            title_text="",
            input_wait_marker="✋",
            marker_age_seconds=86400 + 60,
            marker_observer=markers,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️🤖1"])
        self.assertEqual(markers, [None])

    def test_garbage_marker_is_ignored_and_deleted(self):
        markers = []
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="✴️✋1",
            title_text="",
            input_wait_marker="not-an-emoji",
            marker_observer=markers,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️🤖1"])
        self.assertEqual(markers, [None])

    def test_no_marker_keeps_existing_rebuild_behavior(self):
        result, calls = self.run_plugin(
            agent="claude",
            agent_status="working",
            tab_status="working",
            current_label="✴️✋1",
            title_text="",
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls, ["w1:t1 ✴️🤖1"])


if __name__ == "__main__":
    unittest.main()
