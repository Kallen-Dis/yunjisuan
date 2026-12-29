"""Read the same business evidence in the terminal and the workbench."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from promotion.__main__ import main
from promotion.audit import audit
from promotion.trace import read_trace


class TerminalReview(unittest.TestCase):
    def run_cli(self, *args, lines=()):
        out, err = StringIO(), StringIO()
        with patch("builtins.input", side_effect=lines), redirect_stdout(out), redirect_stderr(err):
            code = main(list(args))
        return code, out.getvalue(), err.getvalue()

    def chat(self, lines, strategy="dynamic", *, interrupted=False):
        with TemporaryDirectory() as d:
            code, text, err = self.run_cli("chat", "--interactive", "--offline", "--strategy", strategy,
                                           "--max-turns", "30", "--out", d, lines=lines)
            files = list(Path(d).glob("*/trace.jsonl"))
            if interrupted:
                self.assertNotEqual(code, 0)
                self.assertIn("未提交", err)
                self.assertFalse(files)
                return
            self.assertEqual((code, err), (0, ""))
            path, = files
            rows = list(read_trace(path).values())
            audit(rows)
            return rows, text

    def test_interruption_is_not_confirmation(self):
        for reason in (KeyboardInterrupt, EOFError):
            for prefix in ([], ["华东仓：", "A库存100件"]):
                self.chat([*prefix, reason], interrupted=True)

    def test_grouped_rows_and_command_boundary(self):
        for strategy in ("dynamic", "round-robin"):
            for heading in ("华南仓：", "华南仓：B库存150件", "【华南仓】"):
                line = "仓库刚盘点完，商品 A 只剩 100 件。"
                rows, _ = self.chat([heading, line, "/finish"], strategy)
                self.assertEqual(rows[-1]["data"]["sku"], "A")
                messages = [r["data"]["text"] for r in rows if r["kind"] == "event"
                            and r["data"]["type"] == "message"]
                self.assertEqual(messages, [heading + "\n" + line])
            for boundary in ([""], ["华东仓："]):
                rows, _ = self.chat(["华南仓：", "A库存120件", *boundary, "A盘点后只剩100件", "/finish"], strategy)
                self.assertEqual(rows[-1]["data"]["reason"], "stock_conflict")
            rows, _ = self.chat(["华南仓：", "A库存120件", "/set coupon 35", "/finish"], strategy)
            self.assertEqual(rows[-1]["data"]["sku"], "B")

    def test_recount_changes_effective_cap_not_ledger(self):
        for strategy in ("dynamic", "round-robin"):
            events = ["/set coupon 35", "华东仓刚盘点完，商品 B 只剩 100 件。",
                      "华东仓重新盘点后，商品 B 可售 205 件。"]
            rows, text = self.chat(events + ["/finish"], strategy)
            final = rows[-1]["data"]
            self.assertEqual((final["sku"], final["available"]), ("B", 210))
            self.assertGreaterEqual(text.count("最多可售 205 件，比活动限量多 5 件"), 2)
            self.assertNotIn("各说法均不采纳", text)
            self.assertIn("盘点反馈限制为 205 件", text)
            self.assertNotIn("拒绝该主张", text)
            rows, text = self.chat(events + ["/set quantity 206", "/finish"], strategy)
            self.assertEqual(rows[-1]["data"]["reason"], "stock_conflict")
            self.assertIn("最低为 205 件", text)
            rows, text = self.chat(["A库存待核实", "/finish"], strategy)
            self.assertTrue(rows[-1]["data"]["stock_conflict"]["pending"])
            self.assertNotIn("None 件", text)
            self.assertIn("盘点结果待核实", text)

    def test_trace_workbench_records_and_reject_broken_links(self):
        root = Path(__file__).resolve().parents[1] / "evidence"
        solo = root / "scheduling/independent"
        group = root / "linked/confirmation/sessions"
        path = group / "8361eb597fdc.json"
        for file, record in ((solo / "e6baa0d75d3e.json", "r0011"), (solo / "419cb759e091.json", "r0011"),
                             (solo / "90f0ca075a03.json", "r0044"), (path, "r0067"),
                             (group / "joint" / path.name, "r0055")):
            status, text, err = self.run_cli("trace", str(file))
            self.assertEqual((status, err), (0, ""))
            self.assertEqual(json.loads(text)[0]["id"], record)
        status, text, _ = self.run_cli("trace", str(solo / "e6baa0d75d3e.json"), "r0011")
        self.assertEqual(status, 0)
        self.assertIn("stock:B:华南", {r["id"] for r in json.loads(text)})
        with TemporaryDirectory() as d:
            # Do not accept the parent decision with the cross-check missing.
            copy = Path(d) / path.name
            copy.write_bytes(path.read_bytes())
            self.assertEqual(self.run_cli("trace", str(copy))[0], 1)
            file = solo / "e6baa0d75d3e.json"
            copy = Path(d) / file.name
            altered = json.loads(file.read_text("utf8"))
            altered["records"][10]["data"]["output"]["rows"]["B"]["available"] = 500
            copy.write_text(json.dumps(altered), "utf8")
            self.assertEqual(self.run_cli("trace", str(copy))[0], 1)
