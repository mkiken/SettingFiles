import json
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO_ROOT, sanitized_env

AI_ZSH = REPO_ROOT / "shell/zsh/alias/ai/ai.zsh"

GEMINI_LISTING = """Available sessions for this project (2):
  1. Old [bracket] title (1 day ago) [aaaa-old]
  2. Recent session (1 hour ago) [bbbb-new]
"""


class AisResumeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = Path(self.tmp.name).resolve()
        # PATH 外に置いた罠。スタブ(cl/cx/gm)を迂回して本物の CLI を呼んだら痕跡が残る
        self.trap_dir = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.trap_dir, ignore_errors=True))
        self.trace = self.trap_dir / "trace"
        for name in ("claude", "codex", "gemini"):
            exe = self.trap_dir / name
            exe.write_text(f"#!/bin/sh\necho {name} >> {shlex.quote(str(self.trace))}\n")
            exe.chmod(0o755)

    def run_zsh(self, body, *, fzf_output=None):
        fzf_stub = "fzf() { return 130 }"
        if fzf_output is not None:
            fzf_stub = f"fzf() {{ cat >/dev/null; printf '%s\\n' {shlex.quote(fzf_output)} }}"
        script = f"""
cl() {{ print -r -- "cl pwd=$PWD args=$*" }}
cx() {{ print -r -- "cx pwd=$PWD args=$*" }}
gm() {{
    if [[ "$*" == *--list-sessions* ]]; then
        print -r -- {shlex.quote(GEMINI_LISTING)}
    else
        print -r -- "gm pwd=$PWD args=$*"
    fi
}}
python3() {{ print -r -- "" }}
{fzf_stub}
source {shlex.quote(str(AI_ZSH))}
{body}
"""
        return subprocess.run(
            ["zsh", "-fc", script],
            cwd=REPO_ROOT,
            env=sanitized_env({"SET": str(REPO_ROOT)}),
            capture_output=True,
            text=True,
            check=False,
        )

    def assert_trap_untouched(self):
        self.assertFalse(self.trace.exists())

    def test_claude_resumes_in_project_directory(self):
        result = self.run_zsh(f"_ais_resume claude sid-1 {shlex.quote(str(self.project))}")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), f"cl pwd={self.project} args=--resume sid-1")

    def test_codex_resumes_in_project_directory(self):
        result = self.run_zsh(f"_ais_resume codex sid-2 {shlex.quote(str(self.project))}")
        self.assertEqual(result.stdout.strip(), f"cx pwd={self.project} args=resume sid-2")

    def test_gemini_resolves_uuid_to_index_even_when_title_contains_brackets(self):
        old = self.run_zsh(f"_ais_resume gemini aaaa-old {shlex.quote(str(self.project))}")
        new = self.run_zsh(f"_ais_resume gemini bbbb-new {shlex.quote(str(self.project))}")
        self.assertEqual(old.stdout.strip(), f"gm pwd={self.project} args=--resume 1")
        self.assertEqual(new.stdout.strip(), f"gm pwd={self.project} args=--resume 2")

    def test_gemini_unknown_uuid_fails_without_launching(self):
        result = self.run_zsh(f"_ais_resume gemini nope {shlex.quote(str(self.project))}")
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("args=--resume", result.stdout)
        self.assertIn("resume できません", result.stderr)

    def test_missing_or_empty_cwd_fails_without_launching(self):
        for cwd in ("/nonexistent/dir/for/ais", ""):
            with self.subTest(cwd=cwd):
                result = self.run_zsh(f"_ais_resume claude sid {shlex.quote(cwd)}")
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stdout, "")
                self.assertIn("作業ディレクトリが見つかりません", result.stderr)

    def test_unknown_agent_fails(self):
        result = self.run_zsh(f"_ais_resume bogus sid {shlex.quote(str(self.project))}")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")

    def test_resume_does_not_change_callers_directory(self):
        result = self.run_zsh(f"_ais_resume claude sid {shlex.quote(str(self.project))} >/dev/null; print -r -- \"after=$PWD\"")
        self.assertEqual(result.stdout.strip(), f"after={REPO_ROOT}")

    def test_ais_cancelled_fzf_launches_nothing_and_succeeds(self):
        result = self.run_zsh("ais; print -r -- \"rc=$?\"")
        self.assertEqual(result.stdout.strip(), "rc=0")

    def test_ais_resumes_selected_row_with_empty_middle_field_preserved(self):
        row = "\t".join(["claude", "sid-9", str(self.project), "/some/file", "display text"])
        result = self.run_zsh("ais", fzf_output=row)
        self.assertEqual(result.stdout.strip(), f"cl pwd={self.project} args=--resume sid-9")

    def test_ais_with_empty_cwd_field_does_not_shift_columns(self):
        row = "\t".join(["gemini", "bbbb-new", "", "/some/file", "display text"])
        result = self.run_zsh("ais", fzf_output=row)
        self.assertEqual(result.returncode, 1)
        self.assertIn("作業ディレクトリが見つかりません", result.stderr)
        self.assertNotIn("未知のエージェント", result.stderr)

    def run_herdr_resume(self, panes, *, mode="", agent="claude", session_id="sid with spaces", cwd=None):
        history_dir = self.project / "target repo" / "nested dir"
        history_dir.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "init", "-q", str(history_dir.parent)], env=sanitized_env(), check=True)
        row = "\t".join([agent, session_id, str(cwd if cwd is not None else history_dir), "/history", "title"])
        result = self.run_zsh(f"""
export HERDR_ENV=1 TMPDIR={shlex.quote(str(self.project))}
export AI_REVIEW_POLL_COUNT=1 AI_REVIEW_POLL_INTERVAL=0
resume_fixture={shlex.quote(str(self.project))}
resume_mode={shlex.quote(mode)}
herdr() {{
    case "$1 $2" in
        'pane list')
            [[ "$resume_mode" == list_error ]] && return 1
            print -r -- {shlex.quote(json.dumps(panes) if isinstance(panes, dict) else panes)}
            ;;
        'workspace create'|'tab create')
            print -rl -- "$@" > "$resume_fixture/created"
            : > "$resume_fixture/resume-env"
            while (( $# )); do
                if [[ "$1" == --env ]]; then
                    print -r -- "$2" >> "$resume_fixture/resume-env"
                    shift
                fi
                shift
            done
            print -r -- '{{"result":{{"root_pane":{{"pane_id":"new-pane"}}}}}}'
            ;;
        'pane run')
            [[ "$3" == new-pane ]] || return 1
            [[ "$4" == _ais_resume_from_tab ]] || return 0
            print run >> "$resume_fixture/send-log"
            [[ "$resume_mode" == never_received ]] && return 0
            if [[ "$resume_mode" == retry && ! -e "$resume_fixture/retry" ]]; then
                : > "$resume_fixture/retry"
                return 0
            fi
            (
                local kv
                while IFS= read -r kv; do export "$kv"; done < "$resume_fixture/resume-env"
                _ais_resume_from_tab || return 1
                _ais_resume_from_tab
                return 0
            )
            ;;
        'pane wait-output'|'pane send-keys') return 0 ;;
        *) return 1 ;;
    esac
}}
ais
""", fzf_output=row)
        created = self.project / "created"
        args = created.read_text().splitlines() if created.exists() else []
        self.assertEqual(list(self.project.glob("ais-resume.*")), [])
        return result, args

    def pane(self, workspace, cwd=None, focused=False):
        return {"workspace_id": workspace, "cwd": str(cwd or self.project / "target repo"), "focused": focused}

    def test_herdr_existing_space_resumes_exact_session_in_new_tab_once_after_retry(self):
        root = self.project / "target repo"
        other = self.project / "other" / root.name
        env = sanitized_env()
        subprocess.run(["git", "init", "-q", str(root)], env=env, check=True)
        subprocess.run(
            ["git", "-C", str(root), "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
             "commit", "-qm", "fixture", "--allow-empty"],
            env=env, check=True,
        )
        subprocess.run(["git", "-C", str(root), "worktree", "add", "-q", "--detach", str(other)],
                       env=env, check=True)
        panes = [self.pane("unrelated", other), self.pane("target", root / "nested dir"), self.pane("target")]
        result, args = self.run_herdr_resume({"result": {"panes": panes}}, mode="retry")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(args[:2], ["tab", "create"])
        self.assertIn("--focus", args)
        self.assertEqual(args[args.index("--workspace") + 1], "target")
        self.assertEqual(args[args.index("--cwd") + 1], str(root / "nested dir"))
        self.assertEqual((self.project / "send-log").read_text().splitlines(), ["run", "run"])
        self.assertEqual(result.stdout.strip(), f"cl pwd={root / 'nested dir'} args=--resume sid with spaces")

    def test_herdr_missing_space_uses_new_spaces_initial_tab(self):
        result, args = self.run_herdr_resume({"result": {"panes": []}}, agent="gemini", session_id="bbbb-new")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(args[:2], ["workspace", "create"])
        self.assertEqual(args[args.index("--label") + 1], "target repo")
        self.assertIn("--focus", args)
        self.assertIn("args=--resume 2", result.stdout)

    def test_herdr_prefers_focused_workspace_among_matches(self):
        panes = [self.pane("first"), self.pane("second"), self.pane("second", self.project, focused=True)]
        result, args = self.run_herdr_resume({"result": {"panes": panes}})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(args[args.index("--workspace") + 1], "second")

    def test_herdr_ambiguity_list_failure_or_bad_json_creates_nothing(self):
        for panes, mode in (({"result": {"panes": [self.pane("first"), self.pane("second")]}}, ""),
                            ({"result": {"panes": []}}, "list_error"), ("", ""), ("invalid", "")):
            with self.subTest(panes=panes, mode=mode):
                result, args = self.run_herdr_resume(panes, mode=mode)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertEqual(args, [])
                self.assertIn("Herdr space を特定できません", result.stderr)

    def test_herdr_failed_send_prints_manual_resume(self):
        result, args = self.run_herdr_resume({"result": {"panes": [self.pane("target")]}}, mode="never_received")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(args[:2], ["tab", "create"])
        self.assertEqual(result.stdout, "")
        self.assertIn("新しいタブで実行してください: _ais_resume claude", result.stderr)

    def test_herdr_falls_back_outside_git_and_errors_when_history_directory_is_missing(self):
        result, args = self.run_herdr_resume("invalid", cwd=self.project, agent="codex")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(args, [])
        self.assertEqual(result.stdout.strip(), f"cx pwd={self.project} args=resume sid with spaces")
        result, args = self.run_herdr_resume("invalid", cwd=self.project / "deleted")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(args, [])
        self.assertIn("作業ディレクトリが見つかりません", result.stderr)

    def test_invalid_period_does_not_launch_fzf(self):
        for args in ("--days", "--days 0", "--days abc", "--all --days 2", "--days 2 --days 3"):
            with self.subTest(args=args):
                result = self.run_zsh(f"fzf() {{ print LAUNCHED }}; ais {args}; print rc=$?")
                self.assertIn("rc=2", result.stdout)
                self.assertNotIn("LAUNCHED", result.stdout)  # invalid options must not open the picker

    def test_period_and_query_are_passed_to_both_reload_bindings(self):
        for args, period, query in (("", "--days 7", ""), ("--days 30 hello", "--days 30", "hello"),
                                    ("--all hello", "--all", "hello"), ("-- --all", "--days 7", "--all")):
            with self.subTest(args=args):
                result = self.run_zsh(f"fzf() {{ print -rl -- \"$@\" >&2; return 130 }}; ais {args}")
                self.assertIn(f"--query={query}", result.stderr)
                self.assertIn(f"start:reload:python3", result.stderr)
                self.assertIn(f"change:reload:python3", result.stderr)
                self.assertEqual(result.stderr.count(f"search {period} -- {{q}}"), 2)

    def test_stubs_never_bypassed_to_real_cli(self):
        self.run_zsh(f"_ais_resume claude s {shlex.quote(str(self.project))}; _ais_resume codex s {shlex.quote(str(self.project))}")
        self.assert_trap_untouched()


if __name__ == "__main__":
    unittest.main()
