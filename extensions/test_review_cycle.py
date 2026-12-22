"""Combined status/area headings, old replay and evidence ownership."""
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from promotion.audit import AuditError, replay_chat
from promotion.claims import parse_message
from promotion.data import Catalog
from promotion.engine import Session
from promotion.model import Model
from promotion.scenarios import message, update
from promotion.web import Workspace, read_archive
from .factor import MODES, TrialSession


PENDING = (
    "待核实：\n华东仓：\nA有500件，活动可以卖400件。",
    "华东仓：待核实：\nA有500件",
    "据说，A有500件",
    "尚未得到核实，A有500件",
    "A有500件，数据待定",
    "A有500件，活动限量400件，上述数据存疑",
)


def corrupted(archive, case):
    v = deepcopy(archive)
    rows = v["records"]
    if case == "orphan":
        rows.append(dict(id="extra", kind="judgment", seq=len(rows)+1, refs=[],
                         data=dict(judgment="available_stock", value=999, status="verified")))
    elif case == "wrong-kind":
        next(r for r in rows if r["id"].startswith(("stock:", "product:")))["kind"] = "judgment"
    elif case == "source":
        next(r for r in rows if r["data"].get("source_kind"))["data"]["source"] = "bad.json"
    elif case == "boolean-as-number":
        v["output"]["min_margin"] = False
        next(r for r in rows if r["id"] == v["artifact_id"])["data"]["output"]["min_margin"] = False
    else:
        raise AssertionError(case)
    return v


class EvidenceTests(unittest.TestCase):
    def test_independent_originals_and_altered_archives(self):
        with TemporaryDirectory() as folder:
            w = Workspace(Catalog(), Model(), folder)
            for role in ("inventory", "pricing", "planner"):
                v = w.spot(dict(role=role, sku="A", quantity=210, region="华东", coupon="20", min_margin="0"))
                file = Path(folder) / (v["id"] + ".json")
                self.assertEqual(read_archive(file, w.catalog)["output"], v["output"])
                attempts = ["orphan", "wrong-kind"]
                if role == "pricing":
                    attempts.append("boolean-as-number")
                if role == "planner":
                    attempts.append("source")
                for case in attempts:
                    with self.subTest(role=role, case=case), self.assertRaises(AuditError):
                        read_archive(file, w.catalog, view=corrupted(v, case))

    def test_extra_judgment_cannot_pass_in_open_chat(self):
        cat = Catalog()
        chat = Session(cat, cat.defaults, Model())
        chat.start()
        for case in ("orphan", "wrong-kind"):
            rows = corrupted({"records": chat.trace.records}, case)["records"]
            with self.assertRaises(AuditError):
                replay_chat(rows, cat, finished=False)

    def test_archived_policy_reproduces_older_scope(self):
        cat = Catalog()
        for version in (1, 2, 3):
            class Historical(Session):
                def parse_event(self, event):
                    return parse_message(event["message"], self.catalog, self.constraints.region, policy=version)
            chat = Historical(cat, cat.defaults, Model())
            chat.start()
            chat.apply_event(message(PENDING[0]))
            chat.finish()
            replay_chat(chat.trace.records, cat, finished=True)
            self.assertEqual(chat.turn == 3, version == 3)


class HeadingTests(unittest.TestCase):
    def test_budget_preserved_across_policies(self):
        cat = Catalog()
        for text in PENDING:
            for mode in MODES:
                with self.subTest(text=text, strategy=mode):
                    s = TrialSession(cat, cat.defaults, Model(), mode, 6)
                    s.start()
                    note = message(text)
                    self.assertEqual(s.preview_message(note)["turns"], 0)
                    s.apply_event(note)
                    self.assertEqual(s.current_ids(), s.draft_artifacts)
                    self.assertTrue(s.trace.records[-1]["data"]["clauses"])
                    s.apply_event(update(coupon=3500))
                    self.assertEqual(s.finish()["sku"], "B")
                    replay_chat(s.trace.records, cat, finished=True)

    def test_heading_combinations(self):
        cat = Catalog()
        for area in ["华东", "华南", "华北"]:
            for state in ["待核实", "以下数据待确认", "已确认", "已核实"]:
                for sep in ["", "\n", "\r\n", " "]:
                    for labels in [(area+"仓", state), (state, area+"仓")]:
                        for style in ["{}：", "{}:", "【{}】"]:
                            prefix = sep.join(style.format(t) for t in labels)
                            text = prefix + sep + "Ａ有３００件\nB有210件。"
                            produced, unresolved = parse_message(text, cat, "华东")
                            allowed = state.startswith("已") and area == "华东"
                            self.assertEqual([r["sku"] for r in produced], ["A", "B"] if allowed else [], text)
                            self.assertEqual(len(unresolved), 0 if allowed else 2, text)

    def test_confirmation_only_ends_pending_state(self):
        for text, expected in (
            ("待核实：华南仓：\n已确认：A有300件", []),
            ("待核实：华南仓：\n已确认：华东仓：B有210件", ["B"]),
            ("待核实：\n华东仓：A有500件。已核实：B有210件。", ["B"]),
            ("待核实：华东仓：A有500件。\n\nB有210件。", ["B"]),
            ("待核实：华东仓：A有500件。华南仓：已确认：B有210件。", []),
            ("已核实：华东仓：A库存：300件，活动限量：200件。", ["A", "A"]),
        ):
            found, _ = parse_message(text, Catalog(), "华东")
            self.assertEqual([r["sku"] for r in found], expected, text)


class ModelEvidenceTests(unittest.TestCase):
    def test_altered_pricing_replies_cannot_change_the_selection(self):
        import json
        from .factor import Replay
        from .paired import ROOT, run
        from promotion.data import read_json
        samples = read_json(ROOT.with_name("paired-prices") / "N04/dynamic-history/requests.json")
        for error in ("omit", "extra", "swap", "minus", "duplicate", "type", "wrong-result"):
            model = Replay(name="qwen2.5-0.5b-instruct")
            model.device = "cpu"
            model.separate_area = model.keyed_prices = True
            model.calls = deepcopy(samples)
            message = model.calls[5]["reply"]["choices"][0]["message"]
            rows = json.loads(model.calls[5]["payload"]["messages"][-1]["content"])
            a, b = list(rows)[:2]
            if error == "omit":
                rows.pop(a)
            elif error == "extra":
                rows["extra"] = rows[a]
            elif error == "swap":
                rows[a], rows[b] = rows[b], rows[a]
            elif error == "minus":
                self.assertIn("-", rows[a])
                rows[a] = rows[a].replace("-", "")
            elif error == "type":
                rows[a] = 1
            elif error == "wrong-result":
                rows[a] = rows[a].replace("不达标", "达标")
            content = json.dumps(rows, ensure_ascii=False)
            if error == "duplicate":
                content = '{"' + a + '":"无效",' + content[1:]
            message["content"] = content
            with self.subTest(error=error):
                trace, metrics = run("N04", "dynamic-history", model)
                self.assertEqual(metrics["failed_model_calls"], 1)
                self.assertEqual(metrics["complete_model_calls"], 7)
                self.assertEqual(metrics["sequence"], "AB-B")
                self.assertFalse(model.calls)
                self.assertEqual(trace.index["r0084"]["data"]["value"]["status"], "blocked")
                self.assertEqual(trace.index["r0102"]["data"]["value"]["margin"], 3600)

    def test_manifest_checks_rejected_responses_and_line_endings(self):
        import shutil
        from .paired import ROOT, review
        with TemporaryDirectory() as tmp:
            archive = Path(tmp) / "logs"
            shutil.copytree(ROOT, archive)
            sample = archive / "N04/dynamic-history/requests.json"
            raw = sample.read_bytes().replace(b"\r\n", b"\n")
            sample.write_bytes(raw.replace(b"\n", b"\r\n"))
            import contextlib
            import io
            with contextlib.redirect_stdout(io.StringIO()):
                review(archive)
            sample.write_bytes(raw + b" ")
            with self.assertRaisesRegex(ValueError, "清单"):
                review(archive)

    def test_standard_web_prompt_profile_does_not_leak_to_shared_model(self):
        from .factor import Replay
        from .paired import ROOT
        from promotion.data import read_json
        from promotion.engine import SESSION_STRATEGIES
        samples = ROOT.with_name("paired-prices") / "N01/dynamic-history/requests.json"
        with TemporaryDirectory() as folder:
            model = Replay(name="qwen2.5-0.5b-instruct")
            model.device = "cpu"
            w = Workspace(Catalog(), model, folder)
            for mode in SESSION_STRATEGIES:
                model.calls = read_json(samples)
                v = w.create_chat({"strategy": mode})
                self.assertFalse(model.calls)
                self.assertEqual(v["assessment"]["complete_model_calls"], 3)
                self.assertEqual(v["remaining"], 21)
                self.assertEqual(v["output"]["sku"], "A")
                self.assertFalse(model.keyed_prices or model.separate_area)
                self.assertIsNot(model, w.sessions[v["id"]].model)
                w.apply(v["id"], {"action": "finish"})
            self.assertFalse(Workspace(Catalog(), Model(), folder).archive_errors)
