import importlib.util
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from support import REPO_ROOT, sanitized_env
SCRIPT = REPO_ROOT / "shell" / "common" / "pr" / "generate_review_report.py"

spec = importlib.util.spec_from_file_location("generate_review_report", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def merged(items):
    return {
        "schema_version": 2,
        "pr_number": 123,
        "head_ref_oid": "abc123",
        "head_ref_name": "feature/report-ui",
        "repository": {
            "name": "octo/example",
            "url": "https://github.com/octo/example",
        },
        "pr_url": "https://github.com/octo/example/pull/123",
        "pr_title": "レビュー画面を改善する",
        "pr_author": "octocat",
        "run_dir": "/tmp/run",
        "sources": ["claude", "codex"],
        "items": items,
    }


def item(id_, **overrides):
    base = {
        "id": id_,
        "file": "src/app.py",
        "line_spec": "42",
        "area": "バグ検出",
        "priority": "high",
        "summary": "サンプル指摘",
        "carryover": None,
        "sources": [
            {"ai": "claude", "original_number": 1, "priority": "high",
             "impact": "High", "confidence": 85, "text": "詳細説明"},
        ],
    }
    base.update(overrides)
    return base


class RenderTest(unittest.TestCase):
    def test_render_embeds_data_and_placeholder_removed(self):
        html = mod.render(merged([item(1)]))
        self.assertIn('"pr_number": 123'.replace(" ", ""),
                      html.replace(" ", ""))
        self.assertNotIn("__REVIEW_DATA__", html)

    def test_ownership_classification(self):
        for author, viewer, expected in [("octocat", "OCTOCAT", "self"), ("octocat", "other", "other"), ("octocat", None, "unknown"), (None, "octocat", "unknown")]:
            with self.subTest(author=author, viewer=viewer), patch.object(mod, "github_viewer", return_value=viewer):
                data = merged([])
                data["pr_author"] = author
                self.assertEqual(mod.prepare_report_data(data, Path("."))["ownership"], expected)

    def test_render_priorities_table_driven(self):
        cases = ["high", "medium", "low"]
        for prio in cases:
            with self.subTest(prio=prio):
                html = mod.render(merged([item(1, priority=prio)]))
                self.assertIn("サンプル指摘", html)

    def test_render_zero_items(self):
        html = mod.render(merged([]))
        self.assertIn("<html", html)
        self.assertNotIn("__REVIEW_DATA__", html)

    def test_script_close_tag_escaped(self):
        html = mod.render(merged([item(1, summary="悪意ある</script>タグ")]))
        # 埋め込みJSON内で </ が <\/ にエスケープされ、scriptが早期閉鎖されない
        self.assertNotIn("悪意ある</script>", html)
        self.assertIn("悪意ある<\\/script>", html)

    def test_multi_source_and_carryover(self):
        it = item(
            1,
            carryover="skipped_before",
            sources=[
                {"ai": "claude", "original_number": 1, "priority": "high",
                 "impact": "High", "confidence": 85, "text": "claude詳細"},
                {"ai": "codex", "original_number": 3, "priority": "medium",
                 "impact": "Medium", "confidence": 70, "text": "codex詳細"},
            ],
        )
        html = mod.render(merged([it]))
        self.assertIn("claude詳細", html)
        self.assertIn("codex詳細", html)
        self.assertIn("skipped_before", html)

    def test_carryover_labels_table_driven(self):
        labels = {
            "skipped_before": "前回スキップ",
            "should_be_fixed": "前回対応済のはず",
            "fixed_before": "前回修正済み（再指摘）",
            "fix_skipped_before": "前回修正スキップ",
            "fix_rejected_before": "前回修正却下",
            "posted_before": "前回コメント投稿済み",
            "should_be_posted": "前回投稿済のはず",
            "post_skipped_before": "前回投稿スキップ",
        }
        for value, label in labels.items():
            with self.subTest(carryover=value):
                html = mod.render(merged([item(1, carryover=value)]))
                self.assertIn(label, html)

    def test_carryover_unknown_value_falls_back_to_raw_string(self):
        html = mod.render(merged([item(1, carryover="some_future_value")]))
        self.assertIn("some_future_value", html)

    def test_carryover_fixed_before_has_dedicated_style(self):
        html = mod.render(merged([item(1, carryover="fixed_before")]))
        self.assertIn(".badge.carry.carry-fixed{--c:var(--carry-fixed)}", html)
        self.assertIn("CARRY_STYLE", html)

    def test_carryover_badge_class_keeps_empty_string_fallback(self):
        # CARRY_STYLE[item.carryover] が未定義でも "undefined" がクラス名に混入しないことを保証する。
        # ||"" が失われると、未知のcarryover値でclass="badge carry undefined"になってしまう。
        html = mod.render(merged([item(1)]))
        self.assertIn('"badge carry "+(CARRY_STYLE[item.carryover]||"")', html)

    def test_carryover_null_omits_badge(self):
        html = mod.render(merged([item(1, carryover=None)]))
        self.assertIn("if(item.carryover)toggle.appendChild", html)

    def test_render_contains_report_ui_features(self):
        html = mod.render(merged([item(1)]))
        self.assertIn("状態ファイルを保存", html)
        self.assertIn("最大信頼度", html)
        self.assertIn("ai-review-report-theme", html)
        self.assertIn("markdown-code", html)
        self.assertIn("aria-expanded", html)
        self.assertIn('input.type="checkbox"', html)
        self.assertNotIn('input.type="radio"', html)
        self.assertIn("🔧 修正する", html)
        self.assertIn("💬 コメント投稿", html)
        self.assertIn("🚫 対応しない", html)
        for value in ("fix", "post", "dismiss"):
            self.assertIn("decision-" + value, html)
        self.assertIn("#expand-all", html)
        self.assertIn("#save-state", html)
        self.assertIn('data-copy="fix"', html)
        self.assertIn('data-copy="post"', html)
        self.assertIn('data-copy="consider"', html)
        self.assertIn('id="copy-provider"', html)
        self.assertIn(".card-toggle:hover{background:transparent;text-decoration:none;color:var(--link)}", html)
        for mode in ("pending", "fix", "post", "dismiss", "all"):
            self.assertIn(f'data-filter="{mode}"', html)
        self.assertIn("修正リスト", html)
        self.assertIn("投稿リスト", html)
        self.assertIn("対応しないリスト", html)
        # v1の2択語彙はUIから消えていること（review-fix/postの選択はdecisionに一本化された）
        self.assertNotIn("対応するリスト", html)
        self.assertNotIn("toggle-completed", html)

    def test_provider_toggle_updates_copy_commands(self):
        html = mod.render(merged([item(1)]))
        from html.parser import HTMLParser

        class Buttons(HTMLParser):
            provider = None

            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                if tag == "button" and attrs.get("id") == "copy-provider":
                    self.provider = attrs

        parser = Buttons()
        parser.feed(html)
        self.assertEqual(parser.provider["value"], "cx")
        self.assertIn("Codex", parser.provider["aria-label"])
        self.assertIn('addEventListener("click",toggleCopyProvider)', html)
        toggle = "function toggleCopyProvider()" + html.split("function toggleCopyProvider()", 1)[1].split("\n", 1)[0]
        copy = "async function copyCommand(kind)" + html.split("async function copyCommand(kind)", 1)[1].split("\n", 1)[0]
        copy_text = "async function copyText(text)" + html.split("async function copyText(text)", 1)[1].split("\n", 1)[0]
        script = r"""
const assert = require("assert");
const label = {textContent:"Codex"};
const button = {value:"cx", attrs:{}, querySelector:()=>label,
  setAttribute(k,v){this.attrs[k]=v;}};
const document = {getElementById:()=>button};
const DATA = {run_dir:"/tmp/review's run"}, state = {}, savedSnapshot = "{}";
let copied;
const navigator = {clipboard:{writeText:async value=>{copied=value;}}};
const window = {isSecureContext:true};
let toast;
const showToast = (message,kind)=>{toast=[message,kind];};
FUNCTIONS
(async()=>{
  for(const [provider,name,next] of [["cx","Codex","Claude"],["cl","Claude","Codex"],["cx","Codex","Claude"]]){
    assert.strictEqual(button.value,provider);
    assert.strictEqual(label.textContent,name);
    for(const [kind, target] of [["fix","修正"],["post","投稿"],["consider","検討"]]){
      await copyCommand(kind);
      assert.strictEqual(copied,provider+"-review-"+kind+" '/tmp/review'\\''s run'");
      assert.deepStrictEqual(toast,["✅ "+target+"コマンドをコピーしました",undefined]);
    }
    toggleCopyProvider();
    assert.ok(button.attrs["aria-label"].includes(next));
    assert.strictEqual(button.title,name+"に切り替え");
  }
  navigator.clipboard.writeText=async()=>{throw Error("failed");};
  await copyCommand("post");
  assert.deepStrictEqual(toast,["投稿コマンドをコピーできませんでした","error"]);
})().catch(e=>{console.error(e);process.exit(1);});
""".replace("FUNCTIONS", toggle + "\n" + copy_text + "\n" + copy)
        subprocess.run(["node", "-e", script], check=True, env=sanitized_env(),
                       capture_output=True, text=True)

    def test_syntax_highlight_script_is_pinned_with_sri(self):
        html = mod.render(merged([item(1)]))
        self.assertIn("cdnjs.cloudflare.com/ajax/libs/highlight.js/", html)
        self.assertIn('integrity="sha512-', html)
        self.assertIn('crossorigin="anonymous"', html)
        self.assertIn("defer", html.split("highlight.min.js", 1)[0].rsplit("<script", 1)[1])

    def test_highlight_falls_back_to_plain_text_when_hljs_missing(self):
        html = mod.render(merged([item(1)]))
        self.assertIn('typeof hljs==="undefined")return null', html)
        self.assertIn("else text.textContent=line.text", html)
        # hljs は defer 読込のため、本体は DOMContentLoaded 後に build する
        self.assertIn('document.addEventListener("DOMContentLoaded",initialize)', html)

    def test_highlight_token_colors_defined_for_light_and_dark(self):
        html = mod.render(merged([item(1)]))
        self.assertIn(".hljs-keyword", html)
        self.assertEqual(html.count("--hl-keyword:"), 3)  # light / dark / auto-dark

    def test_card_header_groups_meta_and_keeps_full_path_in_title(self):
        html = mod.render(merged([item(1)]))
        self.assertIn('el("div","card-meta")', html)
        self.assertIn("node.title=text", html)
        self.assertIn('el("bdi","",text)', html)

    def test_source_boxes_and_inline_code_use_semantic_colors(self):
        html = mod.render(merged([item(1)]))
        # AIバッジと同じクラス規則（未知AIでundefinedを混入させない）
        self.assertIn('"source ai-"+(AI[s.ai]?s.ai:"unknown")', html)
        self.assertIn(".source.ai-claude{--c:var(--claude)}", html)
        self.assertIn("color:var(--inline-code)", html)
        self.assertEqual(html.count("--inline-code:"), 3)  # light / dark / auto-dark

    def test_every_button_group_has_semantic_tone(self):
        html = mod.render(merged([item(1)]))
        for mode in ("pending", "fix", "post", "dismiss", "all"):
            self.assertIn(f'.filter-picker button[data-filter="{mode}"]{{--c:', html)
        for theme in ("auto", "light", "dark"):
            self.assertIn(f'.theme-picker button[data-theme="{theme}"]{{--c:', html)
        self.assertIn("#expand-all{--c:", html)
        self.assertIn("[data-copy]{--c:", html)

    def test_decision_controls_are_mutually_exclusive_and_clearable(self):
        html = mod.render(merged([item(1)]))
        self.assertIn("s.decision=input.checked?value:null", html)
        self.assertIn("input.checked=input.value===s.decision", html)
        self.assertIn("const counts={pending:DATA.items.length-done", html)

    def test_other_pr_fix_confirmation_and_order(self):
        html = mod.render(merged([item(1)]))
        decisions = html.split("const DECISIONS = ", 1)[1].split("const DECISION_LABEL", 1)[0]
        decision_fn = "function decision(id)" + html.split("function decision(id)", 1)[1].split("const HL_ALIAS", 1)[0]
        script = r"""
const assert = require('assert');
for (const owner of ['other', 'self', 'unknown']) {
  const DATA = {ownership: owner};
  const DECISIONS = DECISION_SOURCE
  let current = {decision: 'post'}, accepted = false, calls = 0;
  const window = {confirm: () => { calls++; return accepted; }};
  const el = () => ({children: [], setAttribute(){}, prepend(x){this.input=x;}, appendChild(x){this.children.push(x);}});
  const document = {createElement: () => ({addEventListener(_, fn){this.change=fn;}, closest(){return {};}})};
  const itemState = () => current;
  const refresh = () => { for (const label of group.children) label.input.checked = label.input.value === current.decision; };
  const setOpen = () => {}, maybeOfferAutoSave = () => {};
  DECISION_FUNCTION
  const group = decision(1), inputs = group.children.map(x => x.input);
  assert.deepStrictEqual(inputs.map(x => x.value), owner === 'other' ? ['post','consider','dismiss','fix'] : ['fix','post','consider','dismiss']);
  const fix = inputs.find(x => x.value === 'fix');
  fix.checked = true; fix.change();
  assert.strictEqual(current.decision, owner === 'other' ? 'post' : 'fix');
  assert.strictEqual(calls, owner === 'other' ? 1 : 0);
  if (owner === 'other') { accepted = true; fix.checked = true; fix.change(); assert.strictEqual(current.decision, 'fix'); }
  fix.checked = false; fix.change(); assert.strictEqual(current.decision, null);
  assert.strictEqual(calls, owner === 'other' ? 2 : 0);
}
""".replace("DECISION_SOURCE", decisions).replace("DECISION_FUNCTION", decision_fn)
        subprocess.run(["node", "-e", script], check=True, env=sanitized_env(), capture_output=True, text=True)

    def test_reconnect_hint_uses_current_port_and_quotes_run_directory(self):
        data = merged([item(1)])
        data["run_dir"] = "/tmp/review's run"
        html = mod.render(data)
        command = html.split("function reconnectCommand()", 1)[1].split("\n", 1)[0]
        hint = html.split("function reconnectHint(reload)", 1)[1].split("\n", 1)[0]
        script = (
            "const DATA = " + json.dumps(data) + "; const location={port:'4567'};"
            " function reconnectCommand()" + command + "\n function reconnectHint(reload)" + hint + "\n"
            "console.log(reconnectCommand()); console.log(reconnectHint(false)); console.log(reconnectHint(true));"
        )
        result = subprocess.run(["node", "-e", script], check=True, env=sanitized_env(), capture_output=True, text=True)
        self.assertIn("--port 4567 '/tmp/review'\\''s run'", result.stdout)
        self.assertIn("再読み込みせず", result.stdout)
        self.assertIn("再読み込みしてください", result.stdout)
        # コピー対象は説明文を含まないコマンド単体であること
        self.assertEqual(
            result.stdout.splitlines()[0],
            "nohup python3 ~/.config/ai-pr/bin/serve_review_report.py --port 4567 '/tmp/review'\\''s run' >/dev/null 2>&1 &",
        )

    def test_reconnect_copy_button_shows_only_on_connection_failure(self):
        html = mod.render(merged([item(1)]))
        self.assertIn('<button id="copy-reconnect" type="button" hidden>', html)
        save_body = html.split("async function saveState()", 1)[1].split("function maybeOfferAutoSave", 1)[0]
        init_body = html.split("async function initialize()", 1)[1].split("\n", 1)[0]
        # 接続失敗(offline印)のときだけ表示し、HTTPエラーでは出さない。保存成功で隠す
        self.assertIn("offline.offline=true", save_body)
        self.assertIn("showReconnect(!!e?.offline)", save_body)
        self.assertIn("showReconnect(false)", save_body)
        self.assertIn("offline.offline=true", init_body)
        self.assertIn("showReconnect(!!e.offline)", init_body)
        self.assertIn('getElementById("copy-reconnect").addEventListener("click",copyReconnect)', html)

    def test_finish_review_button_is_server_only_and_confirms_before_shutdown(self):
        html = mod.render(merged([item(1)]))
        self.assertIn('<button id="finish-review" type="button" hidden>', html)
        # file://直開きでは終了先のサーバーが無いので、サーバー経由のときだけ表示する
        self.assertIn('if(CAN_SERVER_SAVE)document.getElementById("finish-review").hidden=false', html)
        func = "async function finishReview()" + html.split("async function finishReview()", 1)[1].split("\nfunction heartbeat", 1)[0]
        script = f"""
const calls = {{fetch: [], toasts: []}};
let confirmAnswer = false;
let confirmMessage = "";
const status = {{textContent: ""}};
const button = {{disabled: false}};
const window = {{confirm: (m) => {{ confirmMessage = m; return confirmAnswer; }}}};
const document = {{getElementById: (id) => id === "finish-review" ? button : status}};
let savedSnapshot = "a";
const state = {{}};
function showToast(m, k) {{ calls.toasts.push([m, k]); }}
globalThis.fetch = async (url, opts) => {{ calls.fetch.push([url, opts]); return {{ok: true, text: async () => "削除しました"}}; }};
{func}
(async () => {{
  await finishReview();
  const cancelled = {{fetchCalls: calls.fetch.length, buttonDisabled: button.disabled, unsavedWarned: confirmMessage.includes("保存されていない")}};
  confirmAnswer = true;
  await finishReview();
  console.log(JSON.stringify({{cancelled, fetch: calls.fetch[0], status: status.textContent}}));
}})();
"""
        result = subprocess.run(["node", "-e", script], check=True, env=sanitized_env(), capture_output=True, text=True)
        out = json.loads(result.stdout)
        # キャンセル時はサーバーへ何も送らない。未保存の判断があれば確認文で警告する
        self.assertEqual(out["cancelled"], {"fetchCalls": 0, "buttonDisabled": False, "unsavedWarned": True})
        url, opts = out["fetch"]
        self.assertEqual(url, "/api/shutdown")
        self.assertEqual(opts["method"], "POST")
        self.assertEqual(opts["headers"], {"Content-Type": "application/json"})
        self.assertIn("削除しました", out["status"])

    def test_embedded_state_is_schema_v2(self):
        html = mod.render(merged([item(1)]))
        self.assertIn("const state = {schema_version: 2, items: {}}", html)
        self.assertIn("state.items[key]={decision:null}", html)

    def test_save_payload_fills_every_item_key(self):
        html = mod.render(merged([item(1)]))
        # 保存前に全idのエントリを埋め、サーバー側のキー一致検証を満たす
        self.assertIn("function syncStateItems()", html)
        save_state_body = html.split("async function saveState()", 1)[1].split(
            "function maybeOfferAutoSave", 1
        )[0]
        self.assertIn("syncStateItems()", save_state_body)

    def test_save_button_requires_every_decision_non_null(self):
        html = mod.render(merged([item(1)]))
        self.assertIn(
            "function allItemsCompleted(){return DATA.items.every("
            "item=>itemState(item.id).decision!==null);}",
            html,
        )

    def test_footer_groups_controls_into_two_rows_with_status_before_save(self):
        html = mod.render(merged([item(1)]))
        footer = html.split("<footer>", 1)[1].split("</footer>", 1)[0]
        self.assertEqual(footer.count('<div class="footer-row">'), 2)
        first, second = footer.split('<div class="footer-row">')[1:]
        self.assertIn('class="filter-picker"', first)
        self.assertNotIn('id="save-state"', first)
        self.assertIn('id="save-state"', second)
        self.assertLess(second.index('id="save-status"'), second.index('id="save-state"'))

    def test_body_bottom_padding_follows_measured_footer_height(self):
        html = mod.render(merged([item(1)]))
        self.assertIn("new ResizeObserver(", html)
        self.assertIn("document.body.style.paddingBottom=(footerEl.offsetHeight+24)", html)

    def test_state_save_is_in_footer_and_requires_all_items_completed(self):
        html = mod.render(merged([item(1)]))
        markup = html.split("<script>", 1)[0]
        self.assertLess(markup.index('<div id="report"'), markup.index("<footer>"))
        self.assertLess(markup.index("<footer>"), markup.index('id="save-state"'))
        self.assertIn('<button id="save-state" disabled>', markup)
        self.assertIn(
            'document.getElementById("save-state").disabled='
            "!CAN_SAVE_STATE||!stateReady||done!==DATA.items.length",
            html,
        )
        self.assertIn("function allItemsCompleted()", html)
        self.assertIn('fetch("/api/state"', html)
        self.assertIn("window.confirm", html)
        self.assertIn("すべての指摘を判断しました。state.json に保存しますか？", html)
        self.assertIn("showSaveFilePicker", html)

    def test_auto_save_prompt_skipped_when_every_item_dismissed(self):
        html = mod.render(merged([item(1)]))
        # 全件「対応しない」は後続処理に渡す対象が無いため保存確認を出さない
        offer_body = html.split("function maybeOfferAutoSave", 1)[1].split("\n", 1)[0]
        self.assertIn('const allDismissed=DATA.items.every(item=>itemState(item.id).decision==="dismiss")', offer_body)
        self.assertLess(offer_body.index("!allDismissed"), offer_body.index("window.confirm"))

    def test_file_save_requires_explicit_confirmation_when_not_server_backed(self):
        html = mod.render(merged([item(1)]))
        # showSaveFilePicker はCAN_SERVER_SAVEがfalseのときの明示確認の後段でのみ呼ばれる
        # （保存ボタン押下で即Finderへ落ちない）
        save_state_body = html.split("async function saveState()", 1)[1].split(
            "function maybeOfferAutoSave", 1
        )[0]
        self.assertIn("window.confirm", save_state_body)
        self.assertIn("saveToFilePicker(snapshot)", save_state_body)
        confirm_index = save_state_body.index("window.confirm")
        file_picker_index = save_state_body.index("saveToFilePicker(snapshot)")
        self.assertLess(confirm_index, file_picker_index)
        self.assertIn("review-report", save_state_body)

    def test_persistent_warning_shown_when_not_server_backed_even_if_file_save_available(self):
        html = mod.render(merged([item(1)]))
        # CAN_SAVE_STATE(=サーバーorファイル保存いずれか可)がtrueでも、
        # サーバー経由でなければ常時警告を出す（CAN_SAVE_STATE単独の判定では出ない）
        self.assertIn(
            'else if(!CAN_SERVER_SAVE){document.getElementById("save-status").textContent=',
            html,
        )
        self.assertIn("サーバー経由ではありません", html)
        self.assertIn("review-report", html)

    def test_filters_replace_completed_toggle(self):
        html = mod.render(merged([item(1)]))
        self.assertIn('let fileHandle = null, filterMode = "pending"', html)
        self.assertIn("function matchesFilter(s)", html)
        self.assertIn('c.hidden=!matchesFilter(s)', html)
        self.assertIn("group.hidden=![...group.querySelectorAll", html)
        self.assertNotIn("showCompleted", html)

    def test_run_dir_copy_control_and_save_feedback_are_rendered(self):
        html = mod.render(merged([item(1)]))
        self.assertNotIn("番号をコピー", html)
        self.assertNotIn("copy-params", html)
        self.assertIn('id="toast"', html)
        self.assertIn('role="status" aria-live="polite"', html)
        self.assertIn("state.json を保存しました", html)
        self.assertIn("修正コマンドをコピー", html)
        self.assertIn("navigator.clipboard.writeText(text)", html)
        self.assertIn("await copyText(command)", html)
        self.assertIn('document.execCommand("copy")', html)
        self.assertIn("savedSnapshot!==JSON.stringify(state)", html)

    def test_schema_v1_remains_renderable(self):
        legacy = merged([item(1)])
        legacy["schema_version"] = 1
        for key in ("head_ref_name", "repository", "pr_url", "pr_title", "pr_author"):
            legacy.pop(key, None)
        html = mod.render(legacy)
        self.assertIn("AI Review Report", html)
        self.assertIn('"schema_version": 1', html)


class ContextTest(unittest.TestCase):
    def test_parse_line_spec(self):
        self.assertEqual(mod.parse_line_spec("42"), (42, 42))
        self.assertEqual(mod.parse_line_spec("42-50"), (42, 50))
        self.assertEqual(mod.parse_line_spec("~42"), (42, 42))
        self.assertIsNone(mod.parse_line_spec("line 42"))

    def test_extract_context_marks_target_and_padding(self):
        content = "\n".join(f"line {number}" for number in range(1, 12))
        context = mod.extract_context(content, "5-6")
        self.assertEqual([line["number"] for line in context["lines"]], list(range(2, 10)))
        self.assertEqual([line["number"] for line in context["lines"] if line["target"]], [5, 6])

    def test_extract_context_includes_hidden_lead_lines_for_highlighting(self):
        content = "\n".join(f"line {number}" for number in range(1, 101))
        context = mod.extract_context(content, "60")
        self.assertEqual(len(context["lead"]), mod.LEAD_LINES)
        self.assertEqual(context["lead"][-1], "line 56")
        self.assertEqual(context["lines"][0]["number"], 57)
        self.assertEqual(mod.extract_context("a\nb\nc", "2")["lead"], [])

    def test_prepare_report_data_adds_links_and_context(self):
        source = merged([item(1, line_spec="4-5")])
        with patch.object(mod, "read_git_file", return_value=b"1\n2\n3\n4\n5\n6\n7\n8\n"):
            prepared = mod.prepare_report_data(source, Path("/repo"))
        report_item = prepared["items"][0]
        self.assertIn("/files#diff-", report_item["links"]["pr_diff"])
        self.assertTrue(report_item["links"]["pr_diff"].endswith("R4"))
        self.assertTrue(report_item["links"]["snapshot"].endswith("#L4-L5"))
        self.assertEqual([line["number"] for line in report_item["code_context"]["lines"]], list(range(1, 9)))

    def test_prepare_report_data_handles_unavailable_code(self):
        with patch.object(mod, "read_git_file", return_value=None), \
             patch.object(mod, "read_github_file", return_value=None):
            prepared = mod.prepare_report_data(merged([item(1)]), Path("/repo"))
        self.assertIn("取得できません", prepared["items"][0]["code_context"]["error"])


class MainTest(unittest.TestCase):
    def test_main_writes_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "merged.json"
            dst = Path(tmp) / "report.html"
            src.write_text(json.dumps(merged([item(1)])), encoding="utf-8")
            with patch.object(mod, "prepare_report_data", side_effect=lambda data, _: data):
                rc = mod.main(["prog", str(src), str(dst)])
            self.assertEqual(rc, 0)
            self.assertIn("サンプル指摘", dst.read_text(encoding="utf-8"))

    def test_main_usage_error(self):
        self.assertEqual(mod.main(["prog"]), 1)


if __name__ == "__main__":
    unittest.main()
