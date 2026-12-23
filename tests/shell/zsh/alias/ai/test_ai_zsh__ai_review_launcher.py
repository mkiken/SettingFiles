import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from support import REPO_ROOT, sanitized_env
AI_ZSH = REPO_ROOT / "shell" / "zsh" / "alias" / "ai" / "ai.zsh"


# 自PR判定は実ghを叩くため、判定自体を検証するテスト以外では元のvariantを返すスタブにする
KEEP_VARIANT_STUB = '_review_resolve_self_variant() { print -r -- "$3"; }; '


def run_zsh(snippet, real_self_variant=False):
    env = sanitized_env(AI_REVIEW_ORCHESTRATOR="claude")
    env.pop("AI_REVIEW_RUN_DIR", None)
    stub = "" if real_self_variant else KEEP_VARIANT_STUB
    return subprocess.run(
        ["zsh", "-c", f'SET="{REPO_ROOT}"; source "{AI_ZSH}"; {stub}{snippet}'],
        capture_output=True, text=True, env=env,
    )


class AiReviewLauncherTest(unittest.TestCase):
    def test_self_review_variants_dispatch_to_three_ai_functions(self):
        for entry, variant, fns in (
            ("self-review", "self-review", "cl-pr-review gm-pr-review cx-pr-review"),
            ("self-review-subagents", "self-review-subagents",
             "cl-pr-review-subagents gm-pr-review-subagent cx-pr-review-subagent"),
            ("self-review-mx", "self-review-mx", "clmx-pr-review gmmx-pr-review cxmx-pr-review"),
        ):
            with self.subTest(entry=entry):
                result = run_zsh(f"""
_review_run() {{ print -r -- "RUN:$*"; }}
{entry} 123 'focus on errors'
""")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(),
                                 f"RUN:{variant} {fns} 123 focus on errors")

    def test_self_review_rejects_invalid_provider_before_launch(self):
        for entry in ("self-review", "self-review-subagents"):
            with self.subTest(entry=entry):
                result = run_zsh(f"""
AI_REVIEW_ORCHESTRATOR=invalid
_ai_pr_review_resolve_args() {{ echo SIDE_EFFECT; }}
{entry}
""")
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("SIDE_EFFECT", result.stdout)
                self.assertIn("Invalid AI_REVIEW_ORCHESTRATOR", result.stderr)

    def test_self_review_records_head_oid_marker_and_review_does_not(self):
        for entry, expect_marker in (("self-review 123", True), ("self-review-subagents 123", True),
                                     ("self-review-mx 123", True), ("review 123", False)):
            with self.subTest(entry=entry), tempfile.TemporaryDirectory() as run_dir:
                result = run_zsh(f"""
_ai_multiplexer_kind() {{ echo herdr; }}
_review_launch_herdr() {{ :; }}
bash() {{ echo '{run_dir}'; }}
gh() {{ print -r -- abc123; }}
{entry}
""")
                self.assertEqual(result.returncode, 0, result.stderr)
                marker = Path(run_dir) / "self_fix"
                self.assertEqual(marker.exists(), expect_marker)
                if expect_marker:
                    self.assertEqual(marker.read_text().strip(), "abc123")

    def test_self_review_head_oid_failure_stops_before_launch(self):
        with tempfile.TemporaryDirectory() as run_dir:
            result = run_zsh(f"""
_ai_multiplexer_kind() {{ echo herdr; }}
_review_launch_herdr() {{ echo LAUNCHED; }}
bash() {{ echo '{run_dir}'; }}
gh() {{ return 1; }}
self-review 123
""")
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("LAUNCHED", result.stdout)
            self.assertFalse((Path(run_dir) / "self_fix").exists())

    def test_self_review_no_merge_skips_marker_and_gh(self):
        with tempfile.TemporaryDirectory() as run_dir:
            result = run_zsh(f"""
_ai_multiplexer_kind() {{ echo herdr; }}
_review_launch_herdr() {{ :; }}
bash() {{ echo '{run_dir}'; }}
gh() {{ echo UNEXPECTED_GH; return 1; }}
self-review --no-merge 123
""")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn("UNEXPECTED_GH", result.stdout)
            self.assertFalse((Path(run_dir) / "self_fix").exists())

    def test_review_run_records_temp_worktree_for_explicit_end_cleanup(self):
        # freviewが作った一時worktreeは、レポートサーバー（別プロセス）が削除できるよう
        # 環境変数ではなくrun_dirのファイルで渡す。新規ブランチ無し（既存ブランチ）は2行目が空
        for env, expected in (
            ("AI_REVIEW_TEMP_WORKTREE=/tmp/wt AI_REVIEW_TEMP_BRANCH=feat", "/tmp/wt\nfeat\n"),
            ("AI_REVIEW_TEMP_WORKTREE=/tmp/wt AI_REVIEW_TEMP_BRANCH=", "/tmp/wt\n\n"),
        ):
            with self.subTest(env=env), tempfile.TemporaryDirectory() as run_dir:
                result = run_zsh(f"""
_ai_multiplexer_kind() {{ echo herdr; }}
_review_launch_herdr() {{ :; }}
bash() {{ echo '{run_dir}'; }}
{env} review 123
""")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual((Path(run_dir) / "temp_worktree").read_text(), expected)

    def test_review_run_without_temp_worktree_env_writes_no_marker(self):
        with tempfile.TemporaryDirectory() as run_dir:
            result = run_zsh(f"""
_ai_multiplexer_kind() {{ echo herdr; }}
_review_launch_herdr() {{ :; }}
bash() {{ echo '{run_dir}'; }}
AI_REVIEW_TEMP_WORKTREE= review 123
""")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse((Path(run_dir) / "temp_worktree").exists())

    def run_watch(self, run_dir, finalize_rc=0):
        return run_zsh(f"""
bash() {{ return 0; }}
_review_close_ai_tabs() {{ :; }}
_review_handle_wait_status() {{ return 0; }}
_review_finalize() {{ return {finalize_rc}; }}
_review_watch '{run_dir}' claude.md
echo "RC=$?"
""")

    def test_watch_hints_manual_cleanup_when_temp_worktree_remains_without_server(self):
        # サーバー（=明示終了の手段）が無いまま終わったときだけ手動削除コマンドを案内する。
        # 自動削除はしない: 明示終了以外（指摘ゼロ・マージ保留など）で消してはならない
        with tempfile.TemporaryDirectory() as run_dir:
            (Path(run_dir) / "temp_worktree").write_text("/tmp/wt\nfeat\n")
            result = self.run_watch(run_dir)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(f"review-cleanup {run_dir}", result.stdout)
            self.assertTrue((Path(run_dir) / "temp_worktree").exists())

    def test_watch_keeps_finalize_exit_code_and_still_hints(self):
        with tempfile.TemporaryDirectory() as run_dir:
            (Path(run_dir) / "temp_worktree").write_text("/tmp/wt\n\n")
            result = self.run_watch(run_dir, finalize_rc=3)
            self.assertIn("RC=3", result.stdout)
            self.assertIn("review-cleanup", result.stdout)

    def test_watch_no_hint_while_server_info_exists_or_without_temp_worktree(self):
        with tempfile.TemporaryDirectory() as run_dir:
            (Path(run_dir) / "temp_worktree").write_text("/tmp/wt\nfeat\n")
            (Path(run_dir) / ".server.json").write_text("{}")
            self.assertNotIn("review-cleanup", self.run_watch(run_dir).stdout)
        with tempfile.TemporaryDirectory() as run_dir:
            self.assertNotIn("review-cleanup", self.run_watch(run_dir).stdout)

    def test_review_cleanup_runs_cleanup_script_for_run_dir(self):
        with tempfile.TemporaryDirectory() as run_dir:
            result = run_zsh(f"""
bash() {{ print -r -- "BASH:$*"; }}
review-cleanup '{run_dir}'
""")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(
                result.stdout.strip(),
                f"BASH:{os.environ['HOME']}/.config/ai-pr/bin/ai_review_cleanup_worktree.sh {run_dir}",
            )

    def test_finalize_routes_self_fix_runs_to_orchestrator_self_review(self):
        for setting, expected in (("unset AI_REVIEW_ORCHESTRATOR", "claude"),
                                  ("AI_REVIEW_ORCHESTRATOR=codex", "codex")):
            with self.subTest(setting=setting), tempfile.TemporaryDirectory() as run_dir:
                (Path(run_dir) / "self_fix").write_text("abc123\n")
                result = run_zsh(f"""
{setting}
cl-self-review() {{ printf 'claude:[%s][%s]\\n' "$1" "$2"; }}
cx-self-review() {{ printf 'codex:[%s][%s]\\n' "$1" "$2"; }}
cl-review-merge() {{ echo WRONG_MERGE; }}
cx-review-merge() {{ echo WRONG_MERGE; }}
_review_finalize '{run_dir}'
""")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), f"{expected}:[--from-run][{run_dir}]")

    def test_finalize_without_marker_merges(self):
        with tempfile.TemporaryDirectory() as run_dir:
            result = run_zsh(f"""
cl-review-merge() {{ printf 'MERGE:%s\\n' "$1"; }}
cl-self-review() {{ echo WRONG_SELF; }}
_review_finalize '{run_dir}'
""")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), f"MERGE:{run_dir}")

    def test_orchestrator_selection_and_exit_code(self):
        for setting, expected in (("unset AI_REVIEW_ORCHESTRATOR", "claude"),
                                  ("AI_REVIEW_ORCHESTRATOR=''", "claude"),
                                  ("AI_REVIEW_ORCHESTRATOR=claude", "claude"),
                                  ("AI_REVIEW_ORCHESTRATOR=codex", "codex")):
            for entry in ("_review_merge_selected 'run with spaces'", "review-merge 123"):
                with self.subTest(setting=setting, entry=entry):
                    result = run_zsh(f"""
{setting}
_ai_pr_review_resolve_latest_run_dir() {{ _ai_pr_review_assign "$1" 'run with spaces'; }}
cl-review-merge() {{ printf 'claude:[%s]\\n' "$1"; return 7; }}
cx-review-merge() {{ printf 'codex:[%s]\\n' "$1"; return 7; }}
{entry}
""")
                    self.assertEqual(result.returncode, 7, result.stderr)
                    self.assertEqual(result.stdout.strip(), f"{expected}:[run with spaces]")

    def test_invalid_orchestrator_fails_before_side_effects(self):
        for entry in ("review 123", "review-mx 123", "review-subagents 123",
                      "review-merge 123", "_review_watch /tmp"):
            with self.subTest(entry=entry):
                result = run_zsh(f"""
AI_REVIEW_ORCHESTRATOR=invalid
_ai_pr_review_resolve_args() {{ echo SIDE_EFFECT; }}
_ai_pr_review_resolve_latest_run_dir() {{ echo SIDE_EFFECT; }}
{entry}
""")
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("SIDE_EFFECT", result.stdout)
                self.assertIn("Invalid AI_REVIEW_ORCHESTRATOR", result.stderr)

    def test_provider_validation_before_effects_and_normalization(self):
        for value in ("", "unknown", ",codex", "codex,", "codex,,gemini", " "):
            with self.subTest(value=value):
                result = run_zsh(f"""
AI_REVIEW_PROVIDERS='{value}'
_ai_pr_review_resolve_args() {{ echo SIDE_EFFECT; }}
review 123
""")
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("SIDE_EFFECT", result.stdout)
                self.assertIn("Invalid AI_REVIEW_PROVIDERS", result.stderr)
        for setting, expected in (("unset AI_REVIEW_PROVIDERS", "claude gemini codex"),
                                  ("AI_REVIEW_PROVIDERS=' codex , gemini,codex '", "codex gemini"),
                                  ("AI_REVIEW_PROVIDERS=gemini", "gemini")):
            with self.subTest(setting=setting):
                result = run_zsh(f"""
{setting}
_ai_multiplexer_kind() {{ echo herdr; }}
_review_launch_herdr() {{ print -r -- "PROVIDERS:${{review_providers[*]}}"; }}
bash() {{ echo /tmp/run; }}
review --no-merge 123
""")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"PROVIDERS:{expected}", result.stdout)

    def test_command_scoped_provider_selection_reaches_each_review_variant(self):
        for entry in ("review", "review-mx", "review-subagents"):
            with self.subTest(entry=entry):
                result = run_zsh(f'''
_ai_multiplexer_kind() {{ echo herdr; }}
_review_launch_herdr() {{ print -r -- "PROVIDERS:${{review_providers[*]}}"; }}
bash() {{ echo /tmp/run; }}
AI_REVIEW_PROVIDERS=codex,gemini {entry} --no-merge 123
''')
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("PROVIDERS:codex gemini", result.stdout)

    def test_workspace_passes_selected_orchestrator(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            helper = Path(temp_dir) / "shell/herdr/herdr-workspace-reuse.sh"
            helper.parent.mkdir(parents=True)
            helper.write_text('#!/bin/sh\nprintf "<%s>\\n" "$@"\n')
            helper.chmod(0o755)
            result = run_zsh(f"SET='{temp_dir}'; AI_REVIEW_ORCHESTRATOR=codex; "
                             "_herdr_create_review_workspace review /tmp 'run with spaces'")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('<AI_REVIEW_ORCHESTRATOR=codex>', result.stdout)
        self.assertIn('<AI_REVIEW_RUN_DIR=run with spaces>', result.stdout)

    def test_env_command_prefixes_output_file(self):
        result = run_zsh(
            "_ai_review_env_command /tmp/run/claude.md cl-pr-review 123 'extra note'"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        # zshの ${(q)} はスペースをバックスラッシュでクォートする
        self.assertEqual(
            result.stdout.strip(),
            "AI_REVIEW_OUTPUT_FILE=/tmp/run/claude.md cl-pr-review 123 extra\\ note",
        )

    def test_env_tmux_command_appends_shell(self):
        result = run_zsh("_ai_review_env_tmux_command /tmp/run/codex.md cx-pr-review 9")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.strip().endswith("; zsh"))

    def test_review_all_removed(self):
        for name in ("review-all", "_review_all_tmux", "_review_all_herdr"):
            with self.subTest(name=name):
                result = run_zsh(f"typeset -f -- {name} >/dev/null")
                self.assertNotEqual(result.returncode, 0)

    def test_review_functions_exist(self):
        for name in ("review", "review-mx", "review-subagents", "review-merge", "review-report", "_review_run"):
            with self.subTest(name=name):
                result = run_zsh(f"typeset -f -- {name} >/dev/null")
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_review_variants_dispatch_to_their_ai_functions(self):
        # review=通常版(cl/gm/cx-pr-review)、review-mx=高モデル/高effort版(clmx/gmmx/cxmx-pr-review)。
        # 取り違えるとレビューの重さが黙って入れ替わる
        cases = (
            ("review", "review cl-pr-review gm-pr-review cx-pr-review"),
            ("review-mx", "review-mx clmx-pr-review gmmx-pr-review cxmx-pr-review"),
        )
        for name, expected in cases:
            with self.subTest(name=name):
                snippet = f"_review_run() {{ print -r -- \"$*\"; }}; {name} 123"
                result = run_zsh(snippet)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), f"{expected} 123")

    def test_review_run_message_label_matches_workspace_label(self):
        # _review_run起動メッセージ内のラベル（ai.zsh内の再計算）が
        # _herdr_create_review_workspaceの実体ラベルと乖離しないことの固定
        with tempfile.TemporaryDirectory() as temp_dir:
            run_dir = Path(temp_dir) / "run"
            worktree = Path(temp_dir) / "my-worktree"
            worktree.mkdir()
            snippet = f'''
_ai_multiplexer_kind() {{ echo herdr; }}
_review_launch_herdr() {{ return 0; }}
ai_review_run_dir_sh() {{ printf '%s' "{run_dir}"; }}
bash() {{
    case "$*" in
        *ai_review_run_dir.sh*) ai_review_run_dir_sh ;;
    esac
}}
AI_REVIEW_CWD="{worktree}"
_review_run review-subagents cl-fn gm-fn cx-fn '#123'
'''
            result = run_zsh(snippet)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("review-subagents-my-worktree", result.stdout)
        self.assertNotIn("review-my-worktree", result.stdout)

    def test_review_run_resolves_run_dir_in_ai_review_cwd(self):
        # run_dirのslugはgit remote依存のため、$PWDではなくレビュー対象
        # （AI_REVIEW_CWD）へcdした上でai_review_run_dir.shを実行する
        with tempfile.TemporaryDirectory() as temp_dir:
            run_dir = Path(temp_dir) / "run"
            worktree = Path(temp_dir) / "my-worktree"
            worktree.mkdir()
            snippet = f'''
_ai_multiplexer_kind() {{ echo herdr; }}
_review_launch_herdr() {{ return 0; }}
bash() {{
    case "$*" in
        *ai_review_run_dir.sh*) printf 'RUN_DIR_PWD:%s\\n' "$PWD" >&2; printf '%s' "{run_dir}" ;;
    esac
}}
AI_REVIEW_CWD="{worktree}"
_review_run review cl-fn gm-fn cx-fn '#123'
'''
            result = run_zsh(snippet)
        self.assertEqual(result.returncode, 0, result.stderr)
        # cd -qは論理パスを保つため、渡したパスがそのまま$PWDになる
        self.assertIn(f"RUN_DIR_PWD:{worktree}", result.stderr)

    def test_review_run_errors_when_ai_review_cwd_missing(self):
        # 対象ディレクトリへcdできない場合は起動前に大きく失敗する（fail-safe）
        snippet = '''
_ai_multiplexer_kind() { echo herdr; }
_review_launch_herdr() { echo "LAUNCHED"; }
AI_REVIEW_CWD=/nonexistent/worktree
_review_run review cl-fn gm-fn cx-fn '#123'
echo "rc=$?"
'''
        result = run_zsh(snippet)
        self.assertIn("rc=1", result.stdout)
        self.assertNotIn("LAUNCHED", result.stdout)
        self.assertIn("移動できません", result.stderr)

    def test_review_herdr_label_prefixes_emoji_and_tab_name(self):
        result = run_zsh('_ai_review_herdr_label "🤖" "my-repo#1"')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(result.stdout.strip().startswith("🤖"), result.stdout)
        self.assertTrue(result.stdout.strip().endswith("my-repo#1"), result.stdout)


class ReviewHerdrTabNameTest(unittest.TestCase):
    """_review_herdr_tab_name: <repo本体名>#<PR番号>、取れなければ従来名へフォールバック。"""

    def run_name(self, args, gh_body, with_repo=True):
        with tempfile.TemporaryDirectory() as temp_dir:
            main = Path(temp_dir) / "mainrepo"
            wt = Path(temp_dir) / "wt-ws5"
            log = Path(temp_dir) / "gh.log"
            cwd = main
            if with_repo:
                env = sanitized_env()
                git = ["git", "-C", str(main)]
                subprocess.run(["git", "init", "-q", "-b", "main", str(main)], check=True, env=env)
                subprocess.run(
                    git + ["-c", "user.name=t", "-c", "user.email=t@example.com",
                           "commit", "-q", "--allow-empty", "-m", "i"], check=True, env=env)
                subprocess.run(git + ["worktree", "add", "-q", "-b", "feat", str(wt)],
                               check=True, env=env)
                cwd = wt
            else:
                cwd.mkdir()
            snippet = f'''
gh() {{ echo called >> "{log}"; {gh_body}; }}
_review_window_git_name() {{ echo "fallback-name"; }}
_review_herdr_tab_name "{cwd}" {args}
'''
            result = run_zsh(snippet)
            calls = len(log.read_text().splitlines()) if log.exists() else 0
        return result.stdout.strip(), calls

    def test_pr_from_current_branch_uses_main_repo_name_not_worktree(self):
        name, calls = self.run_name("", "echo 1234")
        self.assertEqual(name, "mainrepo#1234")
        self.assertEqual(calls, 1)

    def test_hash_arg_skips_gh(self):
        name, calls = self.run_name("'#77'", "echo 1")
        self.assertEqual(name, "mainrepo#77")
        self.assertEqual(calls, 0)

    def test_pr_url_arg_skips_gh(self):
        name, calls = self.run_name("https://github.com/o/r/pull/88/files", "echo 1")
        self.assertEqual(name, "mainrepo#88")
        self.assertEqual(calls, 0)

    def test_gh_failure_falls_back_to_git_name(self):
        name, _ = self.run_name("", "return 1")
        self.assertEqual(name, "fallback-name")

    def test_non_git_directory_falls_back_to_git_name(self):
        name, _ = self.run_name("42", "echo 1", with_repo=False)
        self.assertEqual(name, "fallback-name")


class ReviewLaunchHerdrTest(unittest.TestCase):
    """_review_launch_herdr の専用workspace作成とorchestratorタブ委譲（herdr/下位関数はstub）。"""

    WS_JSON = (
        '{"result":{"workspace":{"workspace_id":"ws1"},'
        '"tab":{"tab_id":"t0"},"root_pane":{"pane_id":"p0"}}}'
    )

    def run_launch(self, create_watcher, variant="review", extra_env="",
                   marker_on_attempt=1, ai_marker_on_attempt=1, reused=False):
        """marker_on_attempt: pane runの第何回目でwatch_startedマーカーを作るか。

        0を渡すとマーカーを一度も作らない（投入が届かない事故の再現）。
        ai_marker_on_attempt は3AIタブの launched_<ai> マーカーについて同様。
        """
        with tempfile.TemporaryDirectory() as temp_dir:
            log = Path(temp_dir) / "calls.log"
            run_dir = Path(temp_dir) / "run"
            run_dir.mkdir()
            workspace_json = (
                '{"result":{"workspace":{"workspace_id":"ws1"},"reused":true}}'
                if reused else self.WS_JSON
            )
            snippet = f'''
{extra_env}
# 実時間のsleepでテストが遅くならないよう、投入検証のポーリングを最小化する
AI_REVIEW_POLL_COUNT=1
AI_REVIEW_POLL_INTERVAL=0
LOG="{log}"
MARKER_ON_ATTEMPT={marker_on_attempt}
AI_MARKER_ON_ATTEMPT={ai_marker_on_attempt}
_herdr_create_review_workspace() {{
    printf 'workspace create --label %s-%s --cwd %s --env AI_REVIEW_RUN_DIR=%s --no-focus\\n' \\
        "$1" "${{2:t}}" "$2" "$3" >> "$LOG"
    printf '%s' '{workspace_json}'
}}
herdr() {{
    printf '%s\\n' "$*" >> "$LOG"
    [[ "$1 $2" == "workspace focus" && "${{FAIL_WORKSPACE_FOCUS:-0}}" == "1" ]] && return 1
    if [[ "$1 $2 $4" == "pane run _review_watch" ]]; then
        local n=$(grep -c "^pane run .* _review_watch$" "$LOG")
        (( MARKER_ON_ATTEMPT > 0 && n >= MARKER_ON_ATTEMPT )) && : > "{run_dir}/watch_started"
    fi
    if [[ "$1 $2 $4" == "pane run _review_run_ai" ]]; then
        # paneごとに何回目の投入かを数え、規定回数に達したら該当AIのマーカーを作る
        local n=$(grep -c "^pane run $3 _review_run_ai$" "$LOG")
        local ai="${{AI_BY_PANE[$3]}}"
        (( AI_MARKER_ON_ATTEMPT > 0 && n >= AI_MARKER_ON_ATTEMPT )) \\
            && [[ -n "$ai" ]] && : > "{run_dir}/launched_${{ai}}"
    fi
    return 0
}}
_review_herdr_tab_name() {{ printf 'git_name_arg %s\\n' "$1" >> "$LOG"; echo "my-repo#123"; }}
_herdr_wait_shell_ready() {{ printf 'shell_ready %s\\n' "$1" >> "$LOG"; }}
# 実体は test_ai_zsh__herdr_run_in_new_tab.py で検証済みなので、
# ここでは連番のpane_id/tab_idを代入するstubにする
typeset -gA AI_BY_PANE=()
_herdr_create_tab() {{
    # タブ作成時点で3AIの起動ファイルが揃っているか（書き出し順の検証用）を記録する
    local existing=""
    local name
    for name in claude gemini codex; do
        [[ -f "{run_dir}/launch_${{name}}" ]] && existing+="${{name}},"
    done
    printf 'newtab_launchfiles %s\\n' "${{existing}}" >> "$LOG"
    printf 'newtab %s\\n' "$*" >> "$LOG"
    local n=$(grep -c "^newtab " "$LOG")
    _ai_pr_review_assign "$4" "p${{n}}"
    [[ -n "${{5:-}}" ]] && _ai_pr_review_assign "$5" "t${{n}}"
    # --env の AI_REVIEW_LAUNCH_FILE からAI名を割り出し、pane_idと対応付ける
    local kv
    for kv in "${{@:7}}"; do
        [[ "$kv" == AI_REVIEW_LAUNCH_FILE=*launch_* ]] && AI_BY_PANE[p${{n}}]="${{kv##*launch_}}"
    done
    return 0
}}
_review_launch_herdr {create_watcher} {variant} "{run_dir}" cl-fn gm-fn cx-fn 123
print -r -- "rc=$?"
'''
            result = run_zsh(snippet)
            calls = log.read_text().splitlines() if log.exists() else []
            specs_file = run_dir / "watch_specs"
            specs = specs_file.read_text().splitlines() if specs_file.exists() else None
            launch_files = {
                name: (run_dir / f"launch_{name}").read_text().strip()
                for name in ("claude", "gemini", "codex")
                if (run_dir / f"launch_{name}").exists()
            }
        return result, calls, specs, str(run_dir), launch_files

    def test_creates_per_run_workspace_and_orchestrator_in_root_tab(self):
        result, calls, specs, run_dir, _ = self.run_launch(create_watcher=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("rc=0", result.stdout)
        # レビューごとの専用workspace（review-<ディレクトリ名>）を新規作成する
        creates = [c for c in calls if c.startswith("workspace create ")]
        self.assertEqual(len(creates), 1, calls)
        self.assertIn("--label review-", creates[0])
        # サブタブは3つだけ（orchestratorはworkspaceの初期タブを使うので4つ目は作らない）
        newtabs = [c for c in calls if c.startswith("newtab ")]
        self.assertEqual(len(newtabs), 3, calls)
        # 初期タブ(t0)をorchestratorにラベル付けし、shell-ready後にroot pane(p0)へ_review_watchを投入
        self.assertIn("tab rename t0 🔍orchestrator:my-repo#123", calls)
        self.assertIn("shell_ready p0", calls)
        # 投入コマンドは引数なしの最短形にする（pane run送信の末尾欠落で
        # spec漏れ・別ランのパス成立が起きた事故があったため、
        # spec一覧はファイル渡し、run_dirはworkspaceの--env渡し）
        watch_runs = [c for c in calls if c.startswith("pane run p0 _review_watch")]
        self.assertEqual(len(watch_runs), 1, calls)
        self.assertEqual(watch_runs[0], "pane run p0 _review_watch")
        # run_dirは--envでシェル環境へ渡す
        self.assertIn(f"--env AI_REVIEW_RUN_DIR={run_dir}", creates[0])
        self.assertEqual(
            specs, ["claude.md=t1", "gemini.md=t2", "codex.md=t3"],
        )
        # workspace focus後にorchestratorタブ(t0)へフォーカスする
        self.assertIn("workspace focus ws1", calls)
        self.assertIn("tab focus t0", calls)

    def test_selected_providers_create_only_their_files_tabs_and_specs(self):
        for watcher, reused in ((1, False), (1, True), (0, False)):
            with self.subTest(watcher=watcher, reused=reused):
                result, calls, specs, _, files = self.run_launch(
                    watcher, extra_env="local -a review_providers=(codex gemini)", reused=reused)
                self.assertIn("rc=0", result.stdout, result.stderr)
                # Claude is deliberately excluded from this run.
                self.assertEqual(set(files), {"codex", "gemini"})
                self.assertEqual([x.split("=")[0] for x in specs], ["codex.md", "gemini.md"])
                self.assertEqual(sum("AI_REVIEW_LAUNCH_FILE=" in c and c.startswith("newtab ")
                                     for c in calls), 2)

    def test_launcher_uses_real_tab_helper_output(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            run_dir = Path(temp_dir)
            result = run_zsh(f'''
local -a review_providers=(codex)
_herdr_create_review_workspace() {{ print -r -- '{self.WS_JSON}'; }}
_review_herdr_tab_name() {{ echo repo; }}
_herdr_wait_shell_ready() {{ return 0; }}
herdr() {{
    if [[ "$1 $2" == "tab create" ]]; then
        print -r -- '{{"result":{{"root_pane":{{"pane_id":"actual-pane"}},"tab":{{"tab_id":"actual-tab"}}}}}}'
    fi
    return 0
}}
_review_send_ai_launch() {{ print -r -- "PANE:$1"; }}
_review_launch_herdr 0 review "{run_dir}" cl gm cx 123
''')
            specs = (run_dir / "watch_specs").read_text()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("PANE:actual-pane", result.stdout)
        self.assertEqual(specs, "codex.md=actual-tab\n")

    def test_workspace_label_uses_given_variant(self):
        # reviewとreview-subagentsを取り違えても気づけるよう、workspaceラベルに
        # variantをそのまま前置する（review-<dir> / review-subagents-<dir>）
        result, calls, _, _, _ = self.run_launch(create_watcher=1, variant="review-subagents")
        self.assertEqual(result.returncode, 0, result.stderr)
        creates = [c for c in calls if c.startswith("workspace create ")]
        self.assertEqual(len(creates), 1, calls)
        self.assertIn("--label review-subagents-", creates[0])

        result, calls, _, _, _ = self.run_launch(create_watcher=1, variant="review")
        creates = [c for c in calls if c.startswith("workspace create ")]
        self.assertIn("--label review-", creates[0])
        # "review-" 前置だが "review-subagents-" ではないことを確認する
        # （review-subagentsの"review-"部分一致で誤って通過しないようにするピン留め）
        self.assertNotIn("--label review-subagents-", creates[0])

    def test_tab_names_stay_identical_across_variants(self):
        # orchestrator/3AIタブ名は「workspace内に居れば区別が自明」という設計判断により
        # variant間で意図的に同一のまま。誤って差異を入れる変更を検知するための負のピン留め
        _, review_calls, _, review_run_dir, _ = self.run_launch(
            create_watcher=1, variant="review")
        _, subagents_calls, _, subagents_run_dir, _ = self.run_launch(
            create_watcher=1, variant="review-subagents")

        review_rename = [c for c in review_calls if c.startswith("tab rename ")]
        subagents_rename = [c for c in subagents_calls if c.startswith("tab rename ")]
        self.assertEqual(review_rename, subagents_rename)

        # run_dirは実行ごとのtemp dirで異なるため、正規化してから比較する
        review_newtabs = [
            c.replace(review_run_dir, "<RUN>")
            for c in review_calls if c.startswith("newtab ")
        ]
        subagents_newtabs = [
            c.replace(subagents_run_dir, "<RUN>")
            for c in subagents_calls if c.startswith("newtab ")
        ]
        self.assertEqual(review_newtabs, subagents_newtabs)

    def test_no_watcher_when_disabled(self):
        # --no-merge相当: サブタブ3つのみで、初期タブへの投入・ラベル付け・フォーカスはしない
        result, calls, specs, _, _ = self.run_launch(create_watcher=0)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("rc=0", result.stdout)
        newtabs = [c for c in calls if c.startswith("newtab ")]
        self.assertEqual(len(newtabs), 3, calls)
        self.assertFalse(any("_review_watch" in c for c in calls), calls)
        self.assertFalse(any(c.startswith("tab rename ") for c in calls), calls)
        self.assertFalse(any(c.startswith("tab focus ") for c in calls), calls)
        # watch_specsはwatcher無しでも書く: 後から手動で
        # `_review_watch <run_dir>` を実行できるようにするため
        self.assertEqual(
            specs, ["claude.md=t1", "gemini.md=t2", "codex.md=t3"],
        )

    def test_reused_workspace_adds_new_orchestrator_and_three_ai_tabs(self):
        result, calls, specs, run_dir, _ = self.run_launch(create_watcher=1, reused=True)
        self.assertIn("rc=0", result.stdout, result.stderr)
        self.assertEqual(result.stdout, "rc=0\n")
        newtabs = [c for c in calls if c.startswith("newtab ")]
        self.assertEqual(len(newtabs), 4, calls)
        self.assertIn("orchestrator:my-repo#123", newtabs[0])
        self.assertIn(f"AI_REVIEW_RUN_DIR={run_dir}", newtabs[0])
        self.assertIn("pane run p1 _review_watch", calls)
        self.assertIn("tab focus t1", calls)
        self.assertEqual(specs, ["claude.md=t2", "gemini.md=t3", "codex.md=t4"])

    def test_reused_orchestrator_receives_selection(self):
        result, calls, _, _, _ = self.run_launch(
            create_watcher=1, reused=True, extra_env="AI_REVIEW_ORCHESTRATOR=codex")
        self.assertIn("rc=0", result.stdout, result.stderr)
        orchestrator = next(c for c in calls if c.startswith("newtab "))
        self.assertIn("AI_REVIEW_ORCHESTRATOR=codex", orchestrator)

    def test_reused_no_merge_adds_only_ai_tabs_without_changing_active_tab(self):
        result, calls, _, _, _ = self.run_launch(create_watcher=0, reused=True)
        self.assertIn("rc=0", result.stdout, result.stderr)
        self.assertEqual(len([c for c in calls if c.startswith("newtab ")]), 3, calls)
        self.assertFalse(any("_review_watch" in c for c in calls), calls)
        self.assertFalse(any(c.startswith("tab focus ") for c in calls), calls)
        self.assertIn("workspace focus ws1", calls)

    def test_reused_no_merge_reports_workspace_focus_failure(self):
        result, calls, _, _, _ = self.run_launch(
            create_watcher=0, reused=True, extra_env="FAIL_WORKSPACE_FOCUS=1",
        )
        self.assertIn("rc=1", result.stdout)
        self.assertIn("フォーカスに失敗", result.stderr)
        self.assertIn("workspace focus ws1", calls)

    def test_ai_review_cwd_overrides_pwd_for_workspace_and_tabs(self):
        # AI_REVIEW_CWDが設定されていれば、workspace cwd・3AIタブcwd・ラベル計算対象は
        # $PWDではなくそのパスを基準にする（worktreeピッカー経由のfreviewが使う）
        result, calls, _, _, _ = self.run_launch(
            create_watcher=1, extra_env="AI_REVIEW_CWD=/path/to/wt"
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("rc=0", result.stdout)
        creates = [c for c in calls if c.startswith("workspace create ")]
        self.assertEqual(len(creates), 1, calls)
        self.assertIn("--cwd /path/to/wt", creates[0])
        newtabs = [c for c in calls if c.startswith("newtab ")]
        self.assertEqual(len(newtabs), 3, calls)
        for newtab in newtabs:
            self.assertIn("/path/to/wt", newtab, calls)
        self.assertIn("git_name_arg /path/to/wt", calls)

    def test_ai_review_cwd_unset_falls_back_to_pwd(self):
        # 従来どおりreviewを直接叩く使い方は完全に不変であることの回帰確認
        result, calls, _, _, _ = self.run_launch(create_watcher=1)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("rc=0", result.stdout)
        self.assertFalse(any("/path/to/wt" in c for c in calls), calls)

    def test_watch_send_retried_until_marker_appears(self):
        # pane runの末尾欠落でコマンドが実行されないことがあるため、
        # _review_watchが書くマーカーの出現を確認し、出なければ再送する
        result, calls, _, _, _ = self.run_launch(create_watcher=1, marker_on_attempt=2)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("rc=0", result.stdout)
        watch_runs = [c for c in calls if c == "pane run p0 _review_watch"]
        self.assertEqual(len(watch_runs), 2, calls)
        # 再送前に行バッファをクリアする（前回送信の残骸との連結を避ける）
        self.assertIn("pane send-keys p0 ctrl+u", calls)

    def test_watch_send_fails_loudly_after_max_attempts(self):
        result, calls, _, run_dir, _ = self.run_launch(
            create_watcher=1, marker_on_attempt=0)
        self.assertIn("rc=1", result.stdout)
        watch_runs = [c for c in calls if c == "pane run p0 _review_watch"]
        self.assertEqual(len(watch_runs), 3, calls)
        self.assertIn("起動を確認できませんでした", result.stderr)
        # 手動復旧手順（run_dirつき）を案内する
        self.assertIn(f"_review_watch {run_dir}", result.stderr)

    def test_no_marker_polling_when_watcher_disabled(self):
        # --no-merge相当では_review_watchの投入自体しないので、その検証・再送も走らない
        # （3AI側は1回目で着地するので再送のsend-keysは出ない）
        _, calls, _, _, _ = self.run_launch(create_watcher=0, marker_on_attempt=0)
        self.assertFalse(any(c.startswith("pane send-keys ") for c in calls), calls)

    def test_launch_files_hold_each_ai_command(self):
        # 起動コマンドはキーストロークではなくファイルで渡す
        _, _, _, run_dir, launch_files = self.run_launch(create_watcher=1)
        self.assertEqual(
            set(launch_files), {"claude", "gemini", "codex"}, launch_files)
        for ai, fn in (("claude", "cl-fn"), ("gemini", "gm-fn"), ("codex", "cx-fn")):
            with self.subTest(ai=ai):
                self.assertEqual(
                    launch_files[ai],
                    f"AI_REVIEW_OUTPUT_FILE={run_dir}/{ai}.md {fn} 123",
                )

    def test_ai_tabs_get_launch_file_env_and_bare_token_keystroke(self):
        # 正確さが要るパスは--envで渡し、キーストロークは固定トークンのみにする
        # （pane runの末尾欠落で壊れた引数のまま実行された事故の再発防止）
        _, calls, _, run_dir, _ = self.run_launch(create_watcher=1)
        newtabs = [c for c in calls if c.startswith("newtab ")]
        self.assertEqual(len(newtabs), 3, calls)
        for newtab, ai in zip(newtabs, ("claude", "gemini", "codex")):
            with self.subTest(ai=ai):
                self.assertIn(f"AI_REVIEW_LAUNCH_FILE={run_dir}/launch_{ai}", newtab)
        ai_runs = [c for c in calls if " _review_run_ai" in c]
        self.assertEqual(
            ai_runs,
            ["pane run p1 _review_run_ai",
             "pane run p2 _review_run_ai",
             "pane run p3 _review_run_ai"],
            calls,
        )
        # run_dir・AI名・引数はキーストロークに一切載せない
        for call in ai_runs:
            self.assertNotIn(run_dir, call)

    def test_launch_files_written_before_first_tab_create(self):
        # タブ作成直後に投入するので、3ファイルとも最初のtab create前に揃っていること
        _, calls, _, _, _ = self.run_launch(create_watcher=1)
        snapshots = [c for c in calls if c.startswith("newtab_launchfiles ")]
        self.assertEqual(len(snapshots), 3, calls)
        for snapshot in snapshots:
            self.assertEqual(snapshot, "newtab_launchfiles claude,gemini,codex,", calls)

    def test_ai_launch_send_retried_until_marker_appears(self):
        result, calls, _, _, _ = self.run_launch(
            create_watcher=1, ai_marker_on_attempt=2)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("rc=0", result.stdout)
        for pane in ("p1", "p2", "p3"):
            with self.subTest(pane=pane):
                runs = [c for c in calls if c == f"pane run {pane} _review_run_ai"]
                self.assertEqual(len(runs), 2, calls)
                # 再送前に行バッファをクリアする
                self.assertIn(f"pane send-keys {pane} ctrl+u", calls)

    def test_ai_launch_fails_loudly_after_max_attempts(self):
        result, calls, _, run_dir, _ = self.run_launch(
            create_watcher=1, ai_marker_on_attempt=0)
        self.assertIn("rc=1", result.stdout)
        # 最初のAI(claude)で失敗した時点で打ち切る
        runs = [c for c in calls if c == "pane run p1 _review_run_ai"]
        self.assertEqual(len(runs), 3, calls)
        self.assertIn("claudeのレビュー起動を確認できませんでした", result.stderr)
        self.assertIn(
            f"AI_REVIEW_LAUNCH_FILE={run_dir}/launch_claude _review_run_ai",
            result.stderr,
        )
        # 失敗したら _review_watch の投入まで進まない
        self.assertFalse(any("_review_watch" in c for c in calls), calls)


class ReviewRunAiTest(unittest.TestCase):
    """_review_run_ai（3AIタブ側の受信）のenv検証・マーカー・二重起動ガード。"""

    def run_ai(self, ai="codex", write_launch_file=True, set_env=True,
               pre_marker=False, launch_body=None):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        run_dir = Path(self.tmp.name)
        launch_file = run_dir / f"launch_{ai}"
        if write_launch_file:
            body = launch_body if launch_body is not None else 'print -r -- "LAUNCHED"'
            # launch_bodyから run_dir を参照できるようにする
            launch_file.write_text(f"{body.replace('{RUN_DIR}', str(run_dir))}\n")
        if pre_marker:
            (run_dir / f"launched_{ai}").write_text("")
        env_line = (
            f'export AI_REVIEW_LAUNCH_FILE="{launch_file}"' if set_env else ""
        )
        result = run_zsh(f'{env_line}\n_review_run_ai\necho "rc=$?"')
        return result, run_dir, launch_file

    def test_missing_env_fails_loudly_without_marker(self):
        result, run_dir, _ = self.run_ai(set_env=False)
        self.assertIn("rc=1", result.stdout)
        self.assertIn("AI_REVIEW_LAUNCH_FILEが未設定です", result.stderr)
        self.assertNotIn("LAUNCHED", result.stdout)
        self.assertEqual(list(run_dir.glob("launched_*")), [])

    def test_missing_launch_file_reports_path(self):
        result, run_dir, launch_file = self.run_ai(write_launch_file=False)
        self.assertIn("rc=1", result.stdout)
        self.assertIn(str(launch_file), result.stderr)
        self.assertEqual(list(run_dir.glob("launched_*")), [])

    def test_marker_exists_before_launch_command_runs(self):
        # 遅延着弾+再送のキュー競合でも二重起動しないよう、マーカーtouchが先
        result, run_dir, _ = self.run_ai(
            launch_body='[[ -f "{RUN_DIR}/launched_codex" ]] && print -r -- "MARKER_FIRST"',
        )
        self.assertIn("rc=0", result.stdout)
        self.assertIn("MARKER_FIRST", result.stdout)
        self.assertTrue((run_dir / "launched_codex").exists())

    def test_existing_marker_skips_relaunch(self):
        result, _, _ = self.run_ai(pre_marker=True)
        self.assertIn("rc=0", result.stdout)
        self.assertNotIn("LAUNCHED", result.stdout)
        self.assertIn("既に起動済み", result.stdout)


class HerdrSendVerifiedTest(unittest.TestCase):
    """_herdr_send_verified の投入・検証・再送（herdrはstub）。"""

    def run_send(self, marker_on_attempt=1, pane_run_rc=0):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        run_dir = Path(self.tmp.name)
        log = run_dir / "calls.log"
        snippet = f'''
AI_REVIEW_POLL_COUNT=1
AI_REVIEW_POLL_INTERVAL=0
LOG="{log}"
herdr() {{
    printf '%s\\n' "$*" >> "$LOG"
    if [[ "$1 $2" == "pane run" ]]; then
        local n=$(grep -c "^pane run " "$LOG")
        (( {marker_on_attempt} > 0 && n >= {marker_on_attempt} )) && : > "{run_dir}/m"
        return {pane_run_rc}
    fi
    return 0
}}
_herdr_send_verified pX "{run_dir}/m" "tok"
echo "rc=$?"
'''
        result = run_zsh(snippet)
        calls = log.read_text().splitlines() if log.exists() else []
        return result, calls

    def test_first_attempt_success_sends_once_without_clear(self):
        result, calls = self.run_send()
        self.assertIn("rc=0", result.stdout)
        self.assertEqual(calls, ["pane run pX tok"])

    def test_pane_run_failure_returns_immediately(self):
        result, calls = self.run_send(marker_on_attempt=0, pane_run_rc=1)
        self.assertIn("rc=1", result.stdout)
        # 送信自体が失敗したらポーリング・再送はしない
        self.assertEqual(calls, ["pane run pX tok"])
        self.assertIn("herdr pane runに失敗しました", result.stderr)


class HerdrCreateTabTest(unittest.TestCase):
    """_herdr_create_tab の出力変数・focus・--env透過（pane runはしない）。"""

    JSON = '{"result":{"tab":{"tab_id":"w1:t3"},"root_pane":{"pane_id":"w1:p2"}}}'

    def run_create(self, args):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        log = Path(self.tmp.name) / "calls.log"
        snippet = f'''
LOG="{log}"
herdr() {{
    printf '%s\\n' "$*" >> "$LOG"
    [[ "$1 $2" == "tab create" ]] && printf '%s' '{self.JSON}'
    return 0
}}
_herdr_wait_shell_ready() {{ printf 'shell_ready %s\\n' "$1" >> "$LOG"; }}
caller() {{
    local out_pane="" out_tab=""
    _herdr_create_tab {args} || return 1
    print -r -- "pane=${{out_pane}} tab=${{out_tab}}"
}}
caller
echo "rc=$?"
'''
        result = run_zsh(snippet)
        calls = log.read_text().splitlines() if log.exists() else []
        return result, calls

    def test_assigns_pane_and_tab_and_waits_without_pane_run(self):
        result, calls = self.run_create('ws1 /tmp/work label out_pane out_tab 0')
        self.assertIn("rc=0", result.stdout)
        self.assertIn("pane=w1:p2 tab=w1:t3", result.stdout)
        self.assertIn("shell_ready w1:p2", calls)
        # コマンド投入は呼び出し元の責務なのでここではしない
        self.assertFalse(any(c.startswith("pane run ") for c in calls), calls)
        self.assertIn("--no-focus", calls[0])
        self.assertIn("--workspace ws1", calls[0])

    def test_focus_flag_and_env_pairs_are_passed_through(self):
        result, calls = self.run_create(
            '"" /tmp/work label out_pane "" 1 A=1 B=2')
        self.assertIn("rc=0", result.stdout)
        self.assertIn("--focus", calls[0])
        self.assertNotIn("--no-focus", calls[0])
        self.assertIn("--env A=1", calls[0])
        self.assertIn("--env B=2", calls[0])
        self.assertNotIn("--workspace", calls[0])


class ReviewWatchTest(unittest.TestCase):
    """_review_watch の完了待ち→マージ委譲（waitスクリプト呼び出しとcl-review-mergeはstub）。"""

    def run_watch(self, wait_rc, specs="claude.md=t1 gemini.md=t2 codex.md",
                  specs_file_lines=None, run_dir_override=None):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        run_dir = Path(self.tmp.name)
        if specs_file_lines is not None:
            (run_dir / "watch_specs").write_text(
                "".join(f"{line}\n" for line in specs_file_lines)
            )
        target = run_dir_override if run_dir_override is not None else run_dir
        snippet = f'''
bash() {{ print -r -- "WAIT:$*"; return {wait_rc}; }}
cl-review-merge() {{ print -r -- "MERGE:$1"; }}
_review_watch "{target}" {specs}
echo "rc=$?"
'''
        return run_zsh(snippet), str(run_dir)

    def test_selected_specs_drive_partial_confirmation_and_merge(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            run_dir = Path(temp_dir)
            (run_dir / "watch_specs").write_text("codex.md=t1\ngemini.md=t2\n")
            (run_dir / "codex.md").write_text("result")
            (run_dir / "claude.md").write_text("stale")
            result = run_zsh(f'''
bash() {{ return 3; }}
confirm() {{ print -r -- "CONFIRM:$1"; return 0; }}
cl-review-merge() {{ print -r -- "MERGED"; }}
_review_watch "{run_dir}"
''')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("1/2 件（codex）", result.stdout)
        self.assertIn("MERGED", result.stdout)

    def test_watch_with_self_fix_marker_hands_run_to_self_review(self):
        with tempfile.TemporaryDirectory() as run_dir:
            (Path(run_dir) / "self_fix").write_text("abc123\n")
            result = run_zsh(f'''
bash() {{ return 0; }}
_review_close_ai_tabs() {{ :; }}
cl-self-review() {{ print -r -- "SELF:$1"; }}
cl-review-merge() {{ print -r -- "WRONG_MERGE"; }}
_review_watch "{run_dir}" claude.md=t1
''')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("SELF:--from-run", result.stdout)
        self.assertNotIn("WRONG_MERGE", result.stdout)

    def test_selected_specs_complete_and_merge(self):
        for specs in ("codex.md=t1", "codex.md=t1 gemini.md=t2"):
            with self.subTest(specs=specs):
                result, _ = self.run_watch(0, specs=specs)
                self.assertIn("MERGE:", result.stdout)
                self.assertIn("rc=0", result.stdout)

    def test_codex_watch_preserves_partial_confirmation_and_exit_status(self):
        for wait_rc, confirm_rc, expected in ((0, 0, 7), (2, 0, 2), (3, 0, 7), (3, 1, 1)):
            with self.subTest(wait_rc=wait_rc, confirm_rc=confirm_rc):
                with tempfile.TemporaryDirectory(prefix="review run ") as temp_dir:
                    run_dir = Path(temp_dir)
                    (run_dir / "claude.md").write_text("done")
                    result = run_zsh(f"""
AI_REVIEW_ORCHESTRATOR=codex
bash() {{ return {wait_rc}; }}
confirm() {{ return {confirm_rc}; }}
_review_close_ai_tabs() {{ :; }}
cl-review-merge() {{ echo WRONG; }}
cx-review-merge() {{ printf 'CODEX:[%s]\\n' "$1"; return 7; }}
_review_watch '{run_dir}' claude.md=t1 gemini.md=t2
""")
                    self.assertEqual(result.returncode, expected, result.stderr)
                    self.assertNotIn("WRONG", result.stdout)
                    if expected == 7:
                        self.assertIn(f"CODEX:[{run_dir}]", result.stdout)
                    else:
                        self.assertNotIn("CODEX:", result.stdout)

    def test_wait_success_runs_merge_with_liveness_specs(self):
        result, run_dir = self.run_watch(wait_rc=0)
        self.assertIn("rc=0", result.stdout)
        self.assertIn(
            f"--liveness herdr {run_dir} claude.md=t1 gemini.md=t2 codex.md",
            result.stdout,
        )
        self.assertIn(f"MERGE:{run_dir}", result.stdout)

    def test_wait_failure_skips_merge(self):
        # rc 2(タイムアウト)は _review_handle_wait_status がそのまま伝播しマージしない
        result, _ = self.run_watch(wait_rc=2)
        self.assertIn("rc=2", result.stdout)
        self.assertNotIn("MERGE:", result.stdout)

    def test_specs_read_from_watch_specs_file_when_args_omitted(self):
        # 通常経路: 起動側が書いたwatch_specsから読み戻す（pane run送信の末尾欠落対策で
        # 引数渡しを廃止したため、これが_review_launch_herdrからの本経路）
        result, run_dir = self.run_watch(
            wait_rc=0, specs="",
            specs_file_lines=["claude.md=t1", "gemini.md=t2", "codex.md=t3"],
        )
        self.assertIn("rc=0", result.stdout)
        self.assertIn(
            f"--liveness herdr {run_dir} claude.md=t1 gemini.md=t2 codex.md=t3",
            result.stdout,
        )
        self.assertIn(f"MERGE:{run_dir}", result.stdout)

    def test_missing_watch_specs_file_fails_loudly(self):
        result, _ = self.run_watch(wait_rc=0, specs="")
        self.assertIn("rc=1", result.stdout)
        self.assertIn("watch specファイルがありません", result.stderr)
        self.assertNotIn("WAIT:", result.stdout)
        self.assertNotIn("MERGE:", result.stdout)

    def test_empty_watch_specs_file_fails_loudly(self):
        result, _ = self.run_watch(wait_rc=0, specs="", specs_file_lines=[])
        self.assertIn("rc=1", result.stdout)
        self.assertIn("watch specファイルが空です", result.stderr)
        self.assertNotIn("WAIT:", result.stdout)

    def test_nonexistent_run_dir_fails_loudly(self):
        # 送信欠落がrun_dirパス途中で起きたケース: 実在しないパスは即エラー
        result, _ = self.run_watch(
            wait_rc=0, specs="", run_dir_override="/nonexistent/run-dir",
        )
        self.assertIn("rc=1", result.stdout)
        self.assertIn("run_dirがありません", result.stderr)
        self.assertNotIn("WAIT:", result.stdout)

    def test_writes_start_marker_for_launch_side_verification(self):
        # 起動側(_herdr_send_watch_verified)は、このマーカーの出現で投入成功を判定する
        result, run_dir = self.run_watch(
            wait_rc=0, specs="",
            specs_file_lines=["claude.md=t1", "gemini.md=t2", "codex.md=t3"],
        )
        self.assertIn("rc=0", result.stdout)
        self.assertTrue((Path(run_dir) / "watch_started").exists())


class ReviewWatchRunDirSourceTest(unittest.TestCase):
    """_review_watch のrun_dir解決（引数 / AI_REVIEW_RUN_DIR環境変数）。"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.run_dir = Path(self.tmp.name)
        (self.run_dir / "watch_specs").write_text("claude.md=t1\n")

    def run_watch(self, arg_run_dir=None, env_run_dir=None):
        env_line = ""
        if env_run_dir is not None:
            env_line = f'export AI_REVIEW_RUN_DIR="{env_run_dir}"'
        arg = f'"{arg_run_dir}"' if arg_run_dir is not None else ""
        snippet = f'''
{env_line}
bash() {{ print -r -- "WAIT:$*"; return 0; }}
cl-review-merge() {{ print -r -- "MERGE:$1"; }}
_review_close_ai_tabs() {{ :; }}
_review_watch {arg}
echo "rc=$?"
'''
        return run_zsh(snippet)

    def test_env_run_dir_used_when_arg_omitted(self):
        # 通常経路: workspace create --env で渡ったrun_dirを使う
        result = self.run_watch(env_run_dir=self.run_dir)
        self.assertIn("rc=0", result.stdout)
        self.assertIn(f"--liveness herdr {self.run_dir} claude.md=t1", result.stdout)

    def test_explicit_arg_wins_over_env(self):
        # 手動再実行 `_review_watch <run_dir>` は環境変数より優先する
        result = self.run_watch(
            arg_run_dir=self.run_dir, env_run_dir="/nonexistent/env-run-dir")
        self.assertIn("rc=0", result.stdout)
        self.assertIn(f"--liveness herdr {self.run_dir}", result.stdout)
        self.assertNotIn("/nonexistent/env-run-dir", result.stdout)

    def test_missing_arg_and_env_fails_loudly(self):
        with patch.dict(os.environ, {"AI_REVIEW_RUN_DIR": str(self.run_dir)}):
            result = self.run_watch()
        self.assertIn("rc=1", result.stdout)
        self.assertIn("run_dirが未指定です", result.stderr)
        self.assertNotIn("WAIT:", result.stdout)


class ReviewWatchClosesTabsTest(unittest.TestCase):
    """_review_watch のタブクローズ委譲。成果物出揃い(wait rc 0)がgateで、マージの成否には依存しない。"""

    def run_watch(self, wait_rc=0, specs="claude.md=t1 gemini.md=t2 codex.md",
                  arrived_files=(), confirm_rc=None):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        run_dir = Path(self.tmp.name)
        for name in arrived_files:
            (run_dir / name).write_text("result")
        # クローズとマージを同一ログへ追記し、順序（クローズがマージより前）も検証できるようにする
        order_log = run_dir / "order.log"
        confirm_stub = ""
        if confirm_rc is not None:
            confirm_stub = f'confirm() {{ print -r -- "CONFIRM:$1"; return {confirm_rc}; }}\n'
        snippet = f'''
bash() {{ print -r -- "WAIT:$*"; return {wait_rc}; }}
cl-review-merge() {{ printf 'MERGE %s\\n' "$1" >> "{order_log}"; }}
_review_close_ai_tabs() {{ printf 'CLOSE %s\\n' "$*" >> "{order_log}"; }}
{confirm_stub}_review_watch "{run_dir}" {specs}
echo "rc=$?"
'''
        result = run_zsh(snippet)
        order = order_log.read_text().splitlines() if order_log.exists() else []
        return result, order

    def test_close_tabs_precedes_merge_when_files_arrived(self):
        result, order = self.run_watch(wait_rc=0)
        self.assertIn("rc=0", result.stdout)
        self.assertEqual(order[0], "CLOSE t1 t2")
        self.assertTrue(order[1].startswith("MERGE "), order)

    def test_close_tabs_independent_of_merge_artifacts(self):
        # report.html/merged.json をgateにしない契約: マージが成果物を作らなくてもクローズ済み。
        # 成果物ファイル(claude.md等)が残っていればマージは review-merge で再実行できる
        result, order = self.run_watch(wait_rc=0)
        self.assertIn("rc=0", result.stdout)
        self.assertIn("CLOSE t1 t2", order)

    def test_close_tabs_not_called_when_files_incomplete_and_merge_confirmed(self):
        # wait rc 3(不揃い)では部分マージを承諾してもクローズしない。未出力AIタブを
        # 手で確認できるよう残す設計のため、この不在は意図的
        result, order = self.run_watch(
            wait_rc=3, arrived_files=("claude.md",), confirm_rc=0,
        )
        self.assertIn("rc=0", result.stdout)
        self.assertFalse(any(line.startswith("CLOSE ") for line in order), order)
        self.assertTrue(any(line.startswith("MERGE ") for line in order), order)

    def test_close_tabs_and_merge_skipped_when_merge_declined(self):
        result, order = self.run_watch(
            wait_rc=3, arrived_files=("claude.md",), confirm_rc=1,
        )
        self.assertIn("rc=1", result.stdout)
        self.assertEqual(order, [])

    def test_close_tabs_not_called_on_timeout(self):
        result, order = self.run_watch(wait_rc=2)
        self.assertIn("rc=2", result.stdout)
        self.assertEqual(order, [])

    def test_specs_without_tab_ids_close_with_no_candidates(self):
        # tmux相当のspec（=なし）ではtab_idを抽出できないため空引数で委譲する
        result, order = self.run_watch(specs="claude.md gemini.md codex.md")
        self.assertIn("rc=0", result.stdout)
        self.assertEqual(order[0], "CLOSE ")


class ReviewCloseAiTabsTest(unittest.TestCase):
    """_review_close_ai_tabs のガード・クローズ処理（herdr/confirmはstub）。確認プロンプトは挟まない。"""

    def run_close(self, tab_ids, current_tab_id="", get_failures=(), close_failures=()):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        close_log = Path(self.tmp.name) / "close.log"
        args = " ".join(tab_ids)
        get_failures_zsh = " ".join(f'"{t}"' for t in get_failures)
        close_failures_zsh = " ".join(f'"{t}"' for t in close_failures)
        snippet = f'''
GET_FAILURES=({get_failures_zsh})
CLOSE_FAILURES=({close_failures_zsh})
_ai_multiplexer_kind() {{ echo "herdr"; }}
_ai_herdr_current_tab_id() {{ echo "{current_tab_id}"; }}
confirm() {{ print -r -- "CONFIRM:$1"; return 0; }}
herdr() {{
    if [[ "$1 $2" == "tab get" ]]; then
        for f in "${{GET_FAILURES[@]}}"; do [[ "$f" == "$3" ]] && return 1; done
        return 0
    fi
    if [[ "$1 $2" == "tab close" ]]; then
        printf 'CLOSE:%s\\n' "$3" >> "{close_log}"
        for f in "${{CLOSE_FAILURES[@]}}"; do [[ "$f" == "$3" ]] && return 1; done
        return 0
    fi
    return 0
}}
_review_close_ai_tabs {args}
echo "rc=$?"
'''
        result = run_zsh(snippet)
        closed = close_log.read_text().splitlines() if close_log.exists() else []
        return result, closed

    def test_all_candidates_closed_without_confirm(self):
        result, closed = self.run_close(["t1", "t2", "t3"])
        self.assertIn("rc=0", result.stdout)
        self.assertEqual(closed, ["CLOSE:t1", "CLOSE:t2", "CLOSE:t3"])

    def test_confirm_never_invoked(self):
        # 成果物ファイル(claude.md等)の出揃いを呼び出し元が確認済みのため、確認なしで閉じる設計。
        # confirmを復活させるとfreviewのたびに手動応答が必要になるため、不在をピンする
        result, closed = self.run_close(["t1", "t2"])
        self.assertNotIn("CONFIRM:", result.stdout)
        self.assertEqual(closed, ["CLOSE:t1", "CLOSE:t2"])

    def test_self_tab_excluded_from_candidates(self):
        result, closed = self.run_close(["t1", "t2"], current_tab_id="t1")
        self.assertIn("レビュー用のAIタブ（1件）を閉じます。", result.stdout)
        self.assertEqual(closed, ["CLOSE:t2"])

    def test_empty_tab_id_excluded_from_candidates(self):
        result, closed = self.run_close(["t1", ""])
        self.assertIn("レビュー用のAIタブ（1件）を閉じます。", result.stdout)
        self.assertEqual(closed, ["CLOSE:t1"])

    def test_already_closed_tab_skipped(self):
        result, closed = self.run_close(["t1", "t2"], get_failures=["t1"])
        self.assertIn("レビュー用のAIタブ（1件）を閉じます。", result.stdout)
        self.assertEqual(closed, ["CLOSE:t2"])

    def test_no_surviving_candidates_reports_and_skips_close(self):
        result, closed = self.run_close(["t1", "t2"], get_failures=["t1", "t2"])
        self.assertIn("rc=0", result.stdout)
        self.assertIn("レビュー用のAIタブは既にすべて閉じられています。", result.stdout)
        self.assertNotIn("を閉じます。", result.stdout)
        self.assertEqual(closed, [])

    def test_one_close_failure_does_not_stop_the_rest(self):
        result, closed = self.run_close(["t1", "t2"], close_failures=["t1"])
        self.assertIn("rc=0", result.stdout)
        self.assertEqual(closed, ["CLOSE:t1", "CLOSE:t2"])
        self.assertIn("herdr tab closeに失敗しました", result.stderr)

    def test_tmux_multiplexer_is_noop(self):
        snippet = '''
_ai_multiplexer_kind() { echo "tmux"; }
confirm() { print -r -- "CONFIRM:$1"; return 0; }
herdr() { print -r -- "HERDR:$*"; return 0; }
_review_close_ai_tabs t1 t2
echo "rc=$?"
'''
        result = run_zsh(snippet)
        self.assertIn("rc=0", result.stdout)
        self.assertNotIn("CONFIRM:", result.stdout)
        self.assertNotIn("HERDR:", result.stdout)


class ReviewReportTest(unittest.TestCase):
    """review-report のrun_dir解決とreport.html不在時のエラー処理。"""

    def test_port_forwarded_in_either_order(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            run_dir = Path(temp_dir)
            (run_dir / "report.html").write_text("report")
            log = run_dir / "log"
            snippet = f'''
_ai_pr_review_resolve_latest_run_dir() {{ _ai_pr_review_assign "$1" "{run_dir}"; }}
_review_report_open() {{ print -r -- "$*" >> "{log}"; }}
review-report --port 4321 123
review-report 123 --port 4321
wait
'''
            result = run_zsh(snippet)
            self.assertEqual(result.returncode, 0)
            self.assertEqual(log.read_text().count("4321"), 2)

    def test_review_report_opens_server_for_existing_report(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            run_dir = Path(temp_dir)
            (run_dir / "report.html").write_text("<h1>report</h1>")
            nohup_log = run_dir / "nohup.log"
            snippet = f'''
_ai_pr_review_resolve_latest_run_dir() {{ _ai_pr_review_assign "$1" "{run_dir}"; }}
_review_report_open() {{ printf '%s\\n' "$*" >> "{nohup_log}"; }}
review-report 123
echo "rc=$?"
'''
            result = run_zsh(snippet)
            logged = nohup_log.read_text() if nohup_log.exists() else ""
        self.assertIn("rc=0", result.stdout)
        self.assertIn(str(run_dir), logged)

    def test_new_tab_verified_before_open_and_port_forwarded(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            result = run_zsh(f'''
HERDR_ENV=1
python3() {{ [[ -f "{temp_dir}/started" ]] && print -r -- '{{"url":"http://127.0.0.1:4321/report.html","tab_id":"w1:t2"}}'; }}
_herdr_create_tab() {{ _ai_pr_review_assign "$4" w1:p2; _ai_pr_review_assign "$5" w1:t2; print -r -- "$*" > "{temp_dir}/args"; }}
herdr() {{ [[ "$1 $2" == "pane run" ]] && touch "{temp_dir}/started"; return 0; }}
curl() {{ return 0; }}
open() {{ print -r -- opened; }}
_review_report_open "{temp_dir}" 4321
''')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("AI_REVIEW_REPORT_PORT=4321", (Path(temp_dir) / "args").read_text())
            self.assertIn("opened", result.stdout)
            self.assertIn("w1:t2", result.stdout)

    def test_legacy_server_is_reused_with_cleanup_hint(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            result = run_zsh(f'''
HERDR_ENV=1
python3() {{ print -r -- '{{"url":"http://127.0.0.1:4321/report.html","tab_id":""}}'; }}
_herdr_create_tab() {{ print -r -- UNEXPECTED_TAB; }}
curl() {{ return 0; }}
open() {{ print -r -- opened; }}
_review_report_open "{temp_dir}" 4321
''')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("opened", result.stdout)
            self.assertIn("review-cleanup", result.stdout)
            self.assertNotIn("UNEXPECTED_TAB", result.stdout)

    def test_wrong_tab_never_opens_and_closes_new_tab(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            result = run_zsh(f'''
HERDR_ENV=1
python3() {{ [[ -f "{temp_dir}/started" ]] && print -r -- '{{"url":"http://127.0.0.1:4321/report.html","tab_id":"w1:t9"}}'; }}
_herdr_create_tab() {{ _ai_pr_review_assign "$4" w1:p2; _ai_pr_review_assign "$5" w1:t2; }}
herdr() {{ [[ "$1 $2" == "pane run" ]] && touch "{temp_dir}/started"; [[ "$1 $2" == "tab close" ]] && print -r -- "$3" > "{temp_dir}/closed"; return 0; }}
sleep() {{ :; }}
open() {{ print -r -- opened; }}
_review_report_open "{temp_dir}" 4321
''')
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn("opened", result.stdout)
            self.assertEqual((Path(temp_dir) / "closed").read_text().strip(), "w1:t2")

    def test_review_report_errors_when_report_html_missing(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            run_dir = Path(temp_dir)
            snippet = f'''
_ai_pr_review_resolve_latest_run_dir() {{ _ai_pr_review_assign "$1" "{run_dir}"; }}
review-report 123
echo "rc=$?"
'''
            result = run_zsh(snippet)
        self.assertIn("rc=1", result.stdout)
        self.assertIn("report.htmlが見つかりません", result.stderr)


class ResolveLatestRunDirTest(unittest.TestCase):
    """_ai_pr_review_resolve_latest_run_dir 本体の呼び出し元localへの値伝播。

    ReviewReportTest はこのresolverをスタブへ差し替えるため、実装側の
    変数スコープ問題を再現できない。ここでは本体をそのまま呼ぶ。
    """

    def run_resolver(self, caller_local):
        # ai_review_run_dir.sh はgit remote依存なのでスタブ化し、固定パスを返させる
        with tempfile.TemporaryDirectory() as temp_dir:
            run_dir = Path(temp_dir) / "run"
            run_dir.mkdir()
            snippet = f'''
bash() {{
    case "$*" in
        *ai_review_run_dir.sh*) printf '%s\\n' "{run_dir}" ;;
        *) command bash "$@" ;;
    esac
}}
caller() {{
    local {caller_local}
    _ai_pr_review_resolve_latest_run_dir {caller_local} 123 || return 1
    printf 'resolved=[%s]\\n' "${{{caller_local}}}"
}}
caller
echo "rc=$?"
'''
            result = run_zsh(snippet)
        return result, run_dir

    def test_resolver_assigns_to_caller_local_named_run_dir(self):
        # 呼び出し元のlocal名は実装(review-report/review-merge)と同じ run_dir を
        # 意図的に使う。resolver側が同名localを宣言すると動的スコープで呼び出し元が
        # 隠され、代入がresolver終了時に破棄される回帰をここで検知する
        result, run_dir = self.run_resolver("run_dir")
        self.assertIn("rc=0", result.stdout, result.stderr)
        self.assertIn(f"resolved=[{run_dir}]", result.stdout)

    def test_resolver_assigns_to_caller_local_with_unrelated_name(self):
        # 変数名が衝突しない場合は元々動いていた。上のテストとの差分が
        # スコープ衝突そのものであることを示すための対照
        result, run_dir = self.run_resolver("other_dir")
        self.assertIn("rc=0", result.stdout, result.stderr)
        self.assertIn(f"resolved=[{run_dir}]", result.stdout)


class ReviewHandleWaitStatusTest(unittest.TestCase):
    """_review_handle_wait_status のマージ可否分岐（confirmはstub）。"""

    def run_handle(self, status, files=(), confirm_rc=None):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        run_dir = Path(self.tmp.name)
        for name, content in files:
            (run_dir / name).write_text(content)
        confirm_stub = ""
        if confirm_rc is not None:
            confirm_stub = (
                f'confirm() {{ print -r -- "CONFIRM:$1"; return {confirm_rc}; }}; '
            )
        return run_zsh(
            f'{confirm_stub}_review_handle_wait_status {status} "{run_dir}"; echo "rc=$?"'
        )

    def test_status_zero_merges_without_prompt(self):
        result = self.run_handle(0)
        self.assertIn("rc=0", result.stdout)
        self.assertNotIn("CONFIRM:", result.stdout)

    def test_status_three_without_files_errors_without_prompt(self):
        result = self.run_handle(3, confirm_rc=0)
        self.assertIn("rc=1", result.stdout)
        self.assertNotIn("CONFIRM:", result.stdout)
        self.assertIn("1件もありません", result.stderr)

    def test_status_three_with_partial_files_confirm_yes_merges(self):
        result = self.run_handle(
            3,
            files=(("claude.md", "result"), ("codex.md", "result")),
            confirm_rc=0,
        )
        self.assertIn("rc=0", result.stdout)
        self.assertIn("CONFIRM:", result.stdout)
        self.assertIn("2/3", result.stdout)
        self.assertIn("claude, codex", result.stdout)

    def test_status_three_with_partial_files_confirm_no_defers(self):
        result = self.run_handle(
            3, files=(("claude.md", "result"),), confirm_rc=1,
        )
        self.assertIn("rc=1", result.stdout)
        self.assertIn("review-merge", result.stdout)
        self.assertIn(self.tmp.name, result.stdout)

    def test_status_three_ignores_empty_files_in_count(self):
        # 空ファイルは「揃った」に数えない（境界値）
        result = self.run_handle(
            3,
            files=(("claude.md", ""), ("codex.md", "result")),
            confirm_rc=0,
        )
        self.assertIn("rc=0", result.stdout)
        self.assertIn("1/3", result.stdout)
        self.assertIn("（codex）", result.stdout)

    def test_timeout_status_propagates(self):
        result = self.run_handle(2)
        self.assertIn("rc=2", result.stdout)
        self.assertNotIn("CONFIRM:", result.stdout)

    def run_self_variant(self, entry, run_dir, author="me", me="me", gh_fail=False,
                         confirm_answer="no", cwd=None):
        # ghは引数で出し分ける: 作者照会・ログイン照会・headRefOid取得。
        # 判定関数はgh/confirmの出力をstdout外へ逃がすため、呼び出しとcwdはrun_dir内のcalls.logへ記録する
        author_line = "return 1" if gh_fail else f"print -r -- {author}"
        return run_zsh(f"""
_ai_multiplexer_kind() {{ echo herdr; }}
_review_launch_herdr() {{ print -r -- "LAUNCH:$2"; }}
bash() {{ echo '{run_dir}'; }}
confirm() {{ print -r -- "CONFIRM:$1" >> '{run_dir}/calls.log'; [[ {confirm_answer} == yes ]]; }}
gh() {{
    print -r -- "GH:$*:$PWD" >> '{run_dir}/calls.log'
    case "$*" in
        *author*) {author_line} ;;
        "api user"*) print -r -- {me} ;;
        *headRefOid*) print -r -- abc123 ;;
    esac
}}
{f'AI_REVIEW_CWD="{cwd}"' if cwd else ''}
{entry}
""", real_self_variant=True)

    @staticmethod
    def calls_log(run_dir):
        log = Path(run_dir) / "calls.log"
        return log.read_text() if log.exists() else ""

    def test_own_pr_switches_review_variants_to_self_review(self):
        for entry, expected in (("review 123", "self-review"),
                                ("review-mx 123", "self-review-mx"),
                                ("review-subagents 123", "self-review-subagents")):
            with self.subTest(entry=entry), tempfile.TemporaryDirectory() as run_dir:
                result = self.run_self_variant(entry, run_dir)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"LAUNCH:{expected}\n", result.stdout)
                self.assertIn(f"自分のPRのため {expected} で起動します", result.stderr)
                self.assertEqual((Path(run_dir) / "self_fix").read_text().strip(), "abc123")
                self.assertNotIn("CONFIRM:", self.calls_log(run_dir))

    def test_others_pr_keeps_review_without_confirm_or_marker(self):
        with tempfile.TemporaryDirectory() as run_dir:
            result = self.run_self_variant("review 123", run_dir, author="someone-else")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("LAUNCH:review\n", result.stdout)
            self.assertNotIn("CONFIRM:", self.calls_log(run_dir))
            self.assertFalse((Path(run_dir) / "self_fix").exists())

    def test_author_lookup_failure_asks_and_follows_answer(self):
        for answer, expected in (("yes", "self-review"), ("no", "review")):
            with self.subTest(answer=answer), tempfile.TemporaryDirectory() as run_dir:
                result = self.run_self_variant("review 123", run_dir, gh_fail=True, confirm_answer=answer)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.calls_log(run_dir).count("CONFIRM:"), 1, self.calls_log(run_dir))
                self.assertIn(f"LAUNCH:{expected}\n", result.stdout)

    def test_self_review_skips_author_lookup(self):
        with tempfile.TemporaryDirectory() as run_dir:
            result = self.run_self_variant("self-review 123", run_dir, author="someone-else")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("LAUNCH:self-review\n", result.stdout)
            self.assertNotIn("author", self.calls_log(run_dir))
            self.assertNotIn("api user", self.calls_log(run_dir))

    def test_own_pr_no_merge_switches_variant_without_marker(self):
        with tempfile.TemporaryDirectory() as run_dir:
            result = self.run_self_variant("review --no-merge 123", run_dir)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("LAUNCH:self-review\n", result.stdout)
            self.assertFalse((Path(run_dir) / "self_fix").exists())

    def test_author_lookup_runs_in_ai_review_cwd(self):
        with tempfile.TemporaryDirectory() as run_dir, tempfile.TemporaryDirectory() as cwd:
            result = self.run_self_variant("review 123", run_dir, cwd=cwd)
            self.assertEqual(result.returncode, 0, result.stderr)
            author_calls = [l for l in self.calls_log(run_dir).splitlines() if "author" in l]
            self.assertEqual(len(author_calls), 1, self.calls_log(run_dir))
            self.assertTrue(author_calls[0].endswith(f":{cwd}"), author_calls)

    def run_repeat(self, entry, run_dir, record="abc123\tself-review\t2026-12-23 17:30",
                   answer="no", author="me", env=""):
        # run_dir作成と記録照会を区別し、停止時にrun_dirが作られないことも検証する
        return run_zsh(f"""
EXIT_CODE_SIGINT=130
_ai_multiplexer_kind() {{ echo herdr; }}
_review_launch_herdr() {{ print -r -- "LAUNCH:$2"; }}
bash() {{
    print -r -- "BASH:$*" >> '{run_dir}/calls.log'
    if [[ "$2" == --self-reviewed ]]; then print -r -- '{record}'; else echo '{run_dir}'; fi
}}
confirm() {{ print -r -- "CONFIRM:$1" >> '{run_dir}/calls.log'; [[ {answer} == yes ]]; }}
gh() {{
    case "$*" in
        *author*) print -r -- {author} ;;
        "api user"*) print -r -- me ;;
        *headRefOid*) print -r -- abc123 ;;
    esac
}}
{env} {entry}
""", real_self_variant=True)

    def test_repeat_self_review_declined_stops_before_creating_run(self):
        # 前回と同じ種類・違う種類のどちらでも確認する
        for entry in ("review 123", "review-subagents 123", "self-review-mx 123"):
            with self.subTest(entry=entry), tempfile.TemporaryDirectory() as run_dir:
                result = self.run_repeat(entry, run_dir)
                self.assertEqual(result.returncode, 130, result.stderr)
                self.assertIn("self-review (2026-12-23 17:30)", result.stderr)
                self.assertNotIn("LAUNCH:", result.stdout)
                calls = self.calls_log(run_dir).splitlines()
                self.assertEqual(sum(c.startswith("CONFIRM:") for c in calls), 1, calls)
                bash_calls = [c for c in calls if c.startswith("BASH:")]
                self.assertEqual(len(bash_calls), 1, calls)
                self.assertIn("--self-reviewed 123 abc123", bash_calls[0])

    def test_repeat_self_review_accepted_launches(self):
        with tempfile.TemporaryDirectory() as run_dir:
            result = self.run_repeat("review-subagents 123", run_dir, answer="yes")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("LAUNCH:self-review-subagents\n", result.stdout)
            self.assertEqual((Path(run_dir) / "self_variant").read_text(), "self-review-subagents\n")

    def test_repeat_check_does_not_ask_when_not_applicable(self):
        for name, entry, options in (
            ("no record", "review 123", {"record": ""}),
            ("others PR", "review 123", {"author": "someone-else"}),
            ("no merge", "review --no-merge 123", {}),
            ("already confirmed", "review 123", {"env": "AI_REVIEW_REPEAT_CONFIRMED=1"}),
        ):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as run_dir:
                result = self.run_repeat(entry, run_dir, **options)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("LAUNCH:", result.stdout)
                self.assertNotIn("CONFIRM:", self.calls_log(run_dir))


if __name__ == "__main__":
    unittest.main()
