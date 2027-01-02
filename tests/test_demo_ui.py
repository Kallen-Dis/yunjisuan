import re
from pathlib import Path
import unittest


STATIC = Path(__file__).resolve().parents[1] / "promotion" / "web_static"


class DemoUiContractTests(unittest.TestCase):
    def setUp(self):
        self.html = (STATIC / "index.html").read_text(encoding="utf-8")
        self.script = (STATIC / "app.js").read_text(encoding="utf-8")
        self.styles = (STATIC / "styles.css").read_text(encoding="utf-8")

    def test_script_only_binds_declared_workspace_ids(self):
        declared = set(re.findall(r'\bid="([^"]+)"', self.html))
        referenced = set(re.findall(r'byId\("([^"]+)"\)', self.script))
        self.assertEqual(referenced - declared, set())

    def test_defense_guide_stays_outside_the_scrolling_transcript(self):
        self.assertIn('id="demo-guide-slot"', self.html)
        self.assertLess(self.html.index('id="demo-guide-slot"'), self.html.index('id="chat-scroll"'))
        self.assertIn('function renderDemoGuide(view)', self.script)
        self.assertIn('renderDemoGuide(view);', self.script)
        self.assertIn(".demo-guide-slot { flex: none;", self.styles)

    def test_demo_copy_explains_changes_and_separates_comparison_versions(self):
        for marker in ("function sessionHighlights(view, output)", "function demoHint(view, progress, next)",
                       "function renderCompare(container)"):
            self.assertIn(marker, self.script)
        for text in ("答辩主线", "本轮看点", "只比较同一版本", "不是模型调用或 Token", "跨版本差异",
                     "主实验 · 报告第 4 节", "查看早期记录", "查看主实验"):
            self.assertIn(text, self.script)

    def test_finished_records_collapse_the_unused_composer_into_a_status_bar(self):
        self.assertIn('id="composer-area"', self.html)
        self.assertIn('id="composer-caption"', self.html)
        for marker in ('byId("composer").hidden = readonly',
                       'byId("composer-caption").hidden = readonly',
                       'classList.toggle("readonly", readonly)',
                       '方案已提交。右侧可继续回查证据',
                       '独立抽测已完成。右侧可直接查看产物与证据。'):
            self.assertIn(marker, self.script)
        for style in (".composer-area.readonly {", ".composer-area.readonly.ready .composer-note::before"):
            self.assertIn(style, self.styles)

    def test_long_transcripts_soften_scrolled_content_and_dialogs_focus_their_first_control(self):
        self.assertIn("function updateChatFade()", self.script)
        self.assertIn('addEventListener("scroll", updateChatFade', self.script)
        self.assertIn(".chat-scroll.is-scrolled {", self.styles)
        for marker in ('byId("spot-role").focus()', 'byId("coupon-amount").select()', 'byId("strategy").focus()'):
            self.assertIn(marker, self.script)


if __name__ == "__main__":
    unittest.main()
