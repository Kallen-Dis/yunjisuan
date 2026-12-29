import json
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from promotion.data import Catalog, same_value
from promotion.joint import process
from promotion.model import Model
from promotion.web import Workspace, handler_for


class JointExportTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.w = Workspace(Catalog(), Model(), self.root)
        view = self.w.create_chat({})
        self.key = view["id"]
        self.parent = self.root / (self.key + ".json")
        self.path = self.root / "joint" / self.parent.name
        self.anchor = view["records"][-1]["id"]
        self.initial = process(self.w, dict(session=self.key, anchor=self.anchor,
            strategy="dynamic", budget=48, revision=0,
            event=dict(kind="conditions", value=dict(quantity=400))))
        self.recount = self.w.apply(self.key, dict(action="message", text="华东仓B复点后确认可售80件"))
        self.query = dict(session=self.key, anchor=self.recount["records"][-1]["id"], revision=1)

    def reopen(self, content):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / self.parent.name).write_bytes(self.parent.read_bytes())
            (root / "joint").mkdir()
            (root / "joint" / self.path.name).write_text(content, encoding="utf8")
            other = Workspace(Catalog(), Model(), root)
            self.assertEqual(other.archive_errors, {})
            return process(other, {"session": self.key})

    def test_download_replays_preview_once_without_adding_a_turn(self):
        before = self.path.read_bytes()
        preview = process(self.w, self.query)
        self.assertTrue(preview["preview_sources"])
        self.assertGreater(len(preview["records"]), preview["history"][-1]["upto"])
        handler = handler_for(self.w)
        with patch.object(handler, "log_message"), ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
            thread = Thread(target=server.serve_forever, args=(0.02,), daemon=True)
            thread.start()
            client = HTTPConnection(*server.server_address, timeout=10)
            try:
                client.request("POST", "/api/joint/export", json.dumps(self.query),
                               {"Content-Type": "application/json"})
                response = client.getresponse()
                self.assertEqual(response.status, 200)
                content = json.loads(response.read())["archive"]
            finally:
                client.close()
                server.shutdown()
                thread.join()
        self.assertTrue(same_value(json.loads(content), self.initial))
        self.assertEqual(self.reopen(content), preview)
        self.assertEqual(self.path.read_bytes(), before)

    def test_parent_archived_before_accepting_recount(self):
        view = self.w.apply(self.key, dict(action="finish", last=self.query["anchor"],
                                           archive_joint_revision=1))
        self.query["anchor"] = view["records"][-1]["id"]
        for workspace in (self.w, Workspace(Catalog(), Model(), self.root)):
            record = process(workspace, self.query, export=True)
            self.assertFalse(record["closed"])
            preview = self.reopen(json.dumps(record))
            self.assertTrue(preview["preview_sources"])
            self.assertEqual(preview, process(workspace, self.query))
        altered = json.loads(self.parent.read_bytes())
        altered["records"].pop()
        self.parent.write_text(json.dumps(altered), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "单品会话的原始记录已变化"):
            process(self.w, self.query, export=True)

    def test_confirmed_turn_keeps_its_recount_and_rejects_stale_requests(self):
        chosen = process(self.w, dict(self.query, event=dict(kind="choose", value="profit")))
        self.assertTrue(chosen["history"][-1]["incoming"])
        with self.assertRaises(ValueError):
            process(self.w, self.query, export=True)
        final = process(self.w, dict(self.query, revision=2, event=dict(kind="finish")))
        record = process(self.w, dict(self.query, revision=3), export=True)
        self.assertTrue(record["records"][-1]["data"]["approved"])
        self.assertEqual(self.reopen(json.dumps(record)), final)

    def test_export_cannot_hide_bad_evidence_or_trigger_an_event(self):
        before = self.path.read_bytes()
        for changes in (dict(anchor=self.anchor), dict(revision=True), dict(event=dict(kind="stop"))):
            with self.assertRaises(ValueError):
                process(self.w, dict(self.query, **changes), export=True)
        self.assertEqual(self.path.read_bytes(), before)
        corrupt = json.loads(before)
        corrupt["closed"] = True
        self.path.write_text(json.dumps(corrupt), encoding="utf8")
        with self.assertRaisesRegex(ValueError, "组合会话复核失败"):
            process(self.w, self.query, export=True)
