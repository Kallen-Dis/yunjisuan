"""Regression tests for report scope, source changes and durable evidence."""
import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from promotion.audit import AuditError, replay_chat
from promotion.claims import parse_message
from promotion.data import Catalog
from promotion.engine import Session
from promotion.model import Model
from promotion.web import Workspace, read_archive


class ConsistencyTests(unittest.TestCase):
    def test_paragraph_and_warehouse_boundaries(self):
        cat = Catalog()
        for head in ("华南仓", "外地仓", "华东仓"):
            for sep in ("\r\n", "。", "；"):
                msg = sep.join((head+"：A有500件", "以上数据未核实", "B有210件"))
                facts, unclear = parse_message(msg, cat, "华东")
                self.assertEqual([x["sku"] for x in facts], ["B"] if head=="华东仓" else [])
                self.assertTrue(unclear)
        claims, _ = parse_message("假设A有500件，B有210件。\n\n已核实：B有101件", cat, "华东")
        self.assertEqual([x["claimed"] for x in claims], [101])

    def test_interruption_before_commit(self):
        for name in ("catalog", "record", "missing"):
            with self.subTest(target=name), TemporaryDirectory() as tmp:
                src = Path(tmp)/"catalog.json"
                src.write_bytes(Catalog().path.read_bytes())
                folder = Path(tmp)/"out"
                w = Workspace(Catalog(src), Model(), folder)
                view = w.create_chat(dict(strategy="reuse"))
                snap = deepcopy(view)
                key = view["id"]
                action = dict(action="coupon", coupon="35", last=view["records"][-1]["id"])
                archive = folder/(key+".json")
                target = src if name == "catalog" else archive
                saved = target.read_bytes()
                actual_save = w.save

                def interrupt(candidate):
                    if name == "missing":
                        target.unlink()
                    else:
                        target.write_bytes(b'{"changed":true}')
                    return actual_save(candidate)

                with patch.object(w, "save", side_effect=interrupt):
                    with self.assertRaises((ValueError, OSError)):
                        w.apply(key, action)
                self.assertEqual(w.views[key], snap)
                self.assertEqual(w.sessions[key].trace.records, snap["records"])
                if name == "missing":
                    self.assertFalse(target.exists())
                else:
                    self.assertEqual(target.read_bytes(), b'{"changed":true}')
                target.write_bytes(saved)
                self.assertEqual(w.apply(key, action)["output"]["sku"], "B")
                self.assertEqual(list(folder.iterdir()), [archive])

    def test_cache_recovery_is_lossless(self):
        with TemporaryDirectory() as tmp:
            w = Workspace(Catalog(), Model(), tmp)
            v = w.create_chat(dict(strategy="reuse"))
            path = Path(tmp)/(v["id"]+".json")
            cache = json.loads(path.read_bytes())
            cache["output"]["sku"] = "wrong"
            tampered = json.dumps(cache).encode()
            path.write_bytes(tampered)
            out = w.apply(v["id"], dict(action="finish"))
            self.assertEqual(out["output"]["sku"], "A")
            self.assertEqual([f.read_bytes() for f in (Path(tmp)/"recovered").glob("*.json")], [tampered])
            self.assertEqual(read_archive(path, w.catalog)["output"], out["output"])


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
                        file.write_text(json.dumps(corrupted(v, case)), encoding="utf8")
                        read_archive(file, w.catalog)

    def test_extra_judgment_cannot_pass_in_open_chat(self):
        cat = Catalog()
        chat = Session(cat, cat.defaults, Model())
        chat.start()
        for case in ("orphan", "wrong-kind"):
            rows = corrupted({"records": chat.trace.records}, case)["records"]
            with self.assertRaises(AuditError):
                replay_chat(rows, cat, finished=False)
