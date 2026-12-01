import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from support import REPO_ROOT, sanitized_env

SCRIPT = REPO_ROOT / "shell" / "common" / "pr" / "generate_audit_report.py"

spec = importlib.util.spec_from_file_location("generate_audit_report", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

CATEGORIES = ["default", "overlap", "patch", "ambiguity", "concise", "conflict"]


def audit(items, **overrides):
    data = {
        "schema_version": 1,
        "platform": "Claude Code",
        "platform_key": "claude",
        "scope": "all",
        "source_file_mode": True,
        "run_dir": "/tmp/run",
        "generated_at": "2026-09-01T11:30:00+09:00",
        "manifest": [{"file": "~/.claude/CLAUDE.md", "type": "entry", "note": ""}],
        "summary": {},
        "items": items,
    }
    data.update(overrides)
    return data


def item(id_, **overrides):
    base = {
        "id": id_,
        "category": "default",
        "file": "ai/common/prompt_base.md",
        "section": "## Output Rules",
        "targets": [{"file": "ai/common/prompt_base.md", "section": "## Output Rules"}],
        "summary": "ルール要約",
        "quote": "対象ルールの原文",
        "details": [{"label": "理由", "text": "既定挙動と重複するため"}],
        "depends_on": [],
        "diff": None,
        "estimated_reduction": None,
    }
    base.update(overrides)
    return base


class RenderCategoriesTest(unittest.TestCase):
    def test_every_category_label_is_defined_in_the_renderer(self):
        # カテゴリがレンダラの表に無いと生の文字列で描画されるため、6値すべてを固定する
        for category in CATEGORIES:
            with self.subTest(category=category):
                self.assertIn(f'"{category}"', mod.HTML_TEMPLATE)

    def test_consider_decision_filter_and_note_box_are_wired(self):
        # 3値目の判断・フィルター・メモ欄が揃っていないと保存した note が UI から入力できない
        for token in ('["consider","🤖 AIに検討させる"]', 'data-filter="consider"', 'noteBox(item.id)', 'wrap.hidden=true', 'note-confirm'):
            with self.subTest(token=token):
                self.assertIn(token, mod.HTML_TEMPLATE)

    def test_consider_is_allowed_as_a_dependency_closure_member(self):
        # apply の閉包メンバーが consider でも保存を妨げない。dismiss / 未判断だけが違反
        self.assertIn('["apply","consider"].includes(itemState(d).decision)', mod.HTML_TEMPLATE)

    def test_consider_card_stays_visible_in_the_pending_filter_for_note_entry(self):
        # 未処理フィルターのままだと選択直後にカードが消え、メモを書けない
        self.assertIn('drafting.has(item.id)', mod.HTML_TEMPLATE)
        self.assertIn('.querySelector(".note").focus()', mod.HTML_TEMPLATE)

    def test_consider_is_committed_only_by_the_confirm_button_or_shortcut(self):
        # 選択だけで decision を確定しない。確定前に保存確認ダイアログが出るのを防ぐ
        self.assertIn('drafting.add(id);refresh();', mod.HTML_TEMPLATE)
        self.assertIn('s.decision="consider"', mod.HTML_TEMPLATE)
        self.assertIn('e.key==="Enter"', mod.HTML_TEMPLATE)

    def test_leaving_consider_drops_the_note(self):
        self.assertIn('if(value!=="consider")delete s.note;', mod.HTML_TEMPLATE)

    def test_render_embeds_each_item_category(self):
        data = audit([item(i + 1, category=c) for i, c in enumerate(CATEGORIES)])
        html = mod.render(data)
        payload = json.loads(html.split("const DATA = ")[1].split(";\nconst state")[0].replace("<\\/", "</"))
        self.assertEqual([i["category"] for i in payload["items"]], CATEGORIES)

    def test_render_escapes_closing_script_tag(self):
        data = audit([item(1, summary="</script> を含む要約")])
        html = mod.render(data)
        self.assertNotIn("</script> を含む要約", html)
        self.assertIn("<\\/script>", html)


class ReconnectAndCopyTest(unittest.TestCase):
    def test_reconnect_command_is_copyable_and_quotes_run_directory(self):
        html = mod.render(audit([item(1)], run_dir="/tmp/audit's run"))
        command = html.split("function reconnectCommand()", 1)[1].split("\n", 1)[0]
        hint = html.split("function reconnectHint(reload)", 1)[1].split("\n", 1)[0]
        script = (
            "const DATA = " + json.dumps({"run_dir": "/tmp/audit's run"}) + "; const location={port:'4567'};"
            " function reconnectCommand()" + command + "\n function reconnectHint(reload)" + hint + "\n"
            "console.log(reconnectCommand()); console.log(reconnectHint(false)); console.log(reconnectHint(true));"
        )
        out = subprocess.run(["node", "-e", script], check=True, env=sanitized_env(), capture_output=True, text=True).stdout
        self.assertEqual(
            out.splitlines()[0],
            "nohup python3 ~/.config/ai-pr/bin/serve_review_report.py --port 4567 '/tmp/audit'\\''s run' >/dev/null 2>&1 &",
        )
        self.assertIn("再読み込みせず", out)
        self.assertIn("再読み込みしてください", out)

    def test_footer_groups_controls_into_two_rows_with_status_before_save(self):
        html = mod.render(audit([item(1)]))
        footer = html.split("<footer>", 1)[1].split("</footer>", 1)[0]
        self.assertEqual(footer.count('<div class="footer-row">'), 2)
        first, second = footer.split('<div class="footer-row">')[1:]
        self.assertIn('class="filter-picker"', first)
        self.assertNotIn('id="save-state"', first)
        self.assertIn('id="save-state"', second)
        self.assertLess(second.index('id="save-status"'), second.index('id="save-state"'))

    def test_body_bottom_padding_follows_measured_footer_height(self):
        html = mod.render(audit([item(1)]))
        self.assertIn("new ResizeObserver(", html)
        self.assertIn("document.body.style.paddingBottom=(footerEl.offsetHeight+24)", html)

    def test_reconnect_button_shows_only_on_connection_failure(self):
        html = mod.render(audit([item(1)]))
        self.assertIn('<button id="copy-reconnect" type="button" hidden>', html)
        save_body = html.split("async function saveState()", 1)[1].split("function maybeOfferAutoSave", 1)[0]
        init_body = html.split("async function initialize()", 1)[1].split("\n", 1)[0]
        self.assertIn("offline.offline=true", save_body)
        self.assertIn("showReconnect(!!e?.offline)", save_body)
        self.assertIn("showReconnect(false)", save_body)
        self.assertIn('"HTTP "+response.status', save_body)
        self.assertIn("offline.offline=true", init_body)
        self.assertIn("showReconnect(!!e.offline)", init_body)

    def test_saved_state_is_loaded_before_first_render(self):
        html = mod.render(audit([item(1)]))
        init_body = html.split("async function initialize()", 1)[1].split("\n", 1)[0]
        self.assertIn('fetch("/api/state")', init_body)
        self.assertIn("Object.assign(state,saved)", init_body)
        self.assertLess(init_body.index("Object.assign(state,saved)"), init_body.index("build()"))
        self.assertIn('addEventListener("DOMContentLoaded",initialize)', html)
        self.assertNotIn('addEventListener("DOMContentLoaded",build)', html)

    def test_post_save_command_copy_is_wired_with_provider_toggle(self):
        html = mod.render(audit([item(1)]))
        self.assertIn('id="copy-provider"', html)
        self.assertIn('<button data-copy="fix" hidden>', html)
        copy_body = html.split("async function copyCommand(kind)", 1)[1].split("\n", 1)[0]
        self.assertIn('+"-audit-"+kind+', copy_body)
        # 保存済みスナップショットと一致しない間はコピーさせない
        self.assertIn("savedSnapshot!==JSON.stringify(state)", copy_body)
        refresh_body = html.split("function refresh()", 1)[1].split("async function saveToFilePicker", 1)[0]
        self.assertIn("picked.apply.length+picked.consider.length", refresh_body)


class RiskRenderingTest(unittest.TestCase):
    def test_risky_item_survives_rendering_with_reason_and_evidence(self):
        risk = {"reason": "確認手順を弱める", "evidence": ["ai/common/prompt_base.md > confirmation"]}
        payload = json.loads(
            mod.render(audit([item(1, risk=risk)])).split("const DATA = ")[1].split(";\nconst state")[0].replace("<\\/", "</")
        )
        self.assertEqual(payload["items"][0]["risk"], risk)
        self.assertNotIn("risk-panel", mod.HTML_TEMPLATE)
        self.assertIn("risk-box", mod.HTML_TEMPLATE)

    def test_missing_risk_is_distinct_from_explicit_null(self):
        data = audit([item(1, risk=None), item(2)])
        html = mod.render(data)
        self.assertIn('hasOwnProperty.call(item,"risk")', html)
        self.assertIn("risk未評価", html)


class ReportSimplificationTest(unittest.TestCase):
    def test_run_dir_copy_button_is_removed(self):
        self.assertNotIn("copy-run-dir", mod.HTML_TEMPLATE)
        self.assertNotIn("copyRunDir", mod.HTML_TEMPLATE)

    def test_location_shows_file_path_only(self):
        body = mod.HTML_TEMPLATE.split("function locationText(item)", 1)[1].split("\n", 1)[0]
        self.assertNotIn("t.section", body)

    def test_diff_ja_is_kept_and_rendered_as_separate_box(self):
        ja = "--- a/x.md\n+++ b/x.md\n-削除される行\n"
        payload = json.loads(
            mod.render(audit([item(1, diff="-removed", diff_ja=ja)])).split("const DATA = ")[1].split(";\nconst state")[0].replace("<\\/", "</")
        )
        self.assertEqual(payload["items"][0]["diff_ja"], ja)
        self.assertIn("差分の和訳", mod.HTML_TEMPLATE)
        self.assertIn("appendDiff(body,item.diff_ja", mod.HTML_TEMPLATE)


class DetailsAndReductionTest(unittest.TestCase):
    def test_details_survive_rendering_in_declared_order(self):
        details = [
            {"label": "現状", "text": "冗長な表現"},
            {"label": "短縮案", "text": "簡潔な表現"},
            {"label": "削減見込み", "text": "約12語"},
        ]
        data = audit([item(1, category="concise", details=details, estimated_reduction=12)])
        payload = json.loads(
            mod.render(data).split("const DATA = ")[1].split(";\nconst state")[0].replace("<\\/", "</")
        )
        self.assertEqual([d["label"] for d in payload["items"][0]["details"]], ["現状", "短縮案", "削減見込み"])
        self.assertEqual(payload["items"][0]["estimated_reduction"], 12)

    def test_reduction_total_skips_null(self):
        # フッタ合計はNumber()で0に落ちる。nullが合計を壊さないことをデータ側で保証する
        data = audit([
            item(1, category="concise", estimated_reduction=10),
            item(2, category="concise", estimated_reduction=None),
        ])
        payload = json.loads(
            mod.render(data).split("const DATA = ")[1].split(";\nconst state")[0].replace("<\\/", "</")
        )
        total = sum(int(i["estimated_reduction"] or 0) for i in payload["items"])
        self.assertEqual(total, 10)


class ContextExtractionTest(unittest.TestCase):
    def test_quote_present_marks_target_line(self):
        content = "\n".join(f"line {n}" for n in range(1, 21))
        context = mod.extract_context(content, "line 10")
        self.assertNotIn("error", context)
        targets = [line["number"] for line in context["lines"] if line["target"]]
        self.assertEqual(targets, [10])
        self.assertEqual(context["lines"][0]["number"], 7)
        self.assertEqual(context["lines"][-1]["number"], 13)

    def test_multiline_quote_marks_the_whole_span(self):
        content = "\n".join(f"line {n}" for n in range(1, 21))
        context = mod.extract_context(content, "line 10\nline 11")
        targets = [line["number"] for line in context["lines"] if line["target"]]
        self.assertEqual(targets, [10, 11])

    def test_quote_absent_reports_error_without_raising(self):
        context = mod.extract_context("alpha\nbravo", "存在しない引用")
        self.assertIn("見つかりません", context["error"])

    def test_empty_quote_reports_error(self):
        self.assertIn("error", mod.extract_context("alpha", ""))

    def test_missing_file_reports_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIn("error", mod.read_config_file(Path(tmp) / "absent.md"))

    def test_binary_file_reports_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "binary.bin"
            target.write_bytes(b"alpha\0bravo")
            self.assertIn("バイナリ", mod.read_config_file(target)["error"])

    def test_non_utf8_file_reports_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "sjis.md"
            target.write_bytes("日本語".encode("shift_jis"))
            self.assertIn("UTF-8", mod.read_config_file(target)["error"])


    def test_lead_lines_precede_the_excerpt_for_highlight_state(self):
        content = "\n".join(f"line {n}" for n in range(1, 61))
        context = mod.extract_context(content, "line 40")
        self.assertEqual(context["lines"][0]["number"], 37)
        self.assertEqual(context["lead"], [f"line {n}" for n in range(7, 37)])

    def test_lead_is_empty_near_the_file_start(self):
        context = mod.extract_context("alpha\nbravo\ncharlie\ndelta", "charlie")
        self.assertEqual(context["lead"], [])


class ModernLayoutTest(unittest.TestCase):
    def test_syntax_highlighter_is_loaded_with_sri_and_wired_to_context(self):
        html = mod.HTML_TEMPLATE
        self.assertIn("cdnjs.cloudflare.com/ajax/libs/highlight.js/", html)
        self.assertIn('integrity="sha512-', html)
        self.assertIn("appendContext(body,item.code_context,item.file)", html)

    def test_build_waits_for_deferred_highlighter(self):
        # build は DOMContentLoaded 後の initialize 内（保存済み state 読込の後）で呼ぶ
        self.assertIn('document.addEventListener("DOMContentLoaded",initialize)', mod.HTML_TEMPLATE)
        self.assertIn("build();wasComplete=allItemsCompleted();}", mod.HTML_TEMPLATE)

    def test_card_header_uses_meta_column_and_category_labels_have_no_emoji(self):
        html = mod.HTML_TEMPLATE
        self.assertIn("card-meta", html)
        for emoji in ["🔵", "🟡", "🟠", "⚪", "🟢"]:
            self.assertNotIn(emoji, html)


class PathHandlingTest(unittest.TestCase):
    def test_home_relative_path_is_expanded_for_reading(self):
        resolved = mod.resolve_path("~/example.md")
        self.assertTrue(resolved.is_absolute())
        self.assertNotIn("~", str(resolved))

    def test_display_path_is_not_expanded_in_the_report(self):
        # 個人絶対パスをHTMLへ漏らさない: 表示は入力のまま
        data = audit([item(1, file="~/.claude/CLAUDE.md")])
        html = mod.render(mod.prepare_report_data(data))
        self.assertIn("~/.claude/CLAUDE.md", html)
        self.assertNotIn(str(Path.home()), html)


class PrepareReportDataTest(unittest.TestCase):
    def test_context_is_attached_per_item(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "config.md"
            target.write_text("alpha\nbravo\ncharlie\n", encoding="utf-8")
            data = audit([item(1, file=str(target), quote="bravo")])
            report = mod.prepare_report_data(data)
            self.assertIn("lines", report["items"][0]["code_context"])

    def test_source_audit_json_is_not_mutated(self):
        data = audit([item(1)])
        mod.prepare_report_data(data)
        self.assertNotIn("code_context", data["items"][0])


class MainTest(unittest.TestCase):
    def test_wrong_argument_count_returns_nonzero(self):
        self.assertEqual(mod.main(["generate_audit_report.py"]), 1)

    def test_writes_report_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            audit_path = Path(tmp) / "audit.json"
            report_path = Path(tmp) / "report.html"
            audit_path.write_text(json.dumps(audit([item(1)])), encoding="utf-8")
            self.assertEqual(mod.main(["x", str(audit_path), str(report_path)]), 0)
            self.assertIn("設定監査レポート", report_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
