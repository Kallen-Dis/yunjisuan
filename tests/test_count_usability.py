import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from promotion.count_language import partial_counts
from promotion.data import Catalog
from promotion.joint import process
from promotion.model import Model
from promotion.web import Workspace


class UsableRecount(unittest.TestCase):
    def test_count_is_not_a_verified_saleable_quantity(self):
        for text in ("华东仓商品B复点后可用80件。", "华东仓盘点后，B可用库存80件。",
                     "华东仓B复点后仅可用80件。", "复点后，B可用80件，还能提交吗？",
                     "B复点后，只有80件可用。", "商品Ｂ复点后实际可用八十件。"):
            self.assertEqual(partial_counts(text, "华东", details=31)[1], {"B"}, text)
            self.assertFalse(partial_counts(text, "华东", details=30)[1], text)
        for text in ("B可用80件", "B复点后可用80件吗？", "B复点后可用80件，是真的吗？",
                     "假如B复点后可用80件，能提交吗？", "如果，B复点后可用80件。",
                     "B复点后可用80件，已撤回。", "华南仓B复点后可用80件。",
                     "B复点后库存210件，其中80件可用。", "B复点后确认可售205件。"):
            self.assertFalse(partial_counts(text, "华东", details=31)[1], text)

    def test_recount_in_either_chat_blocks_both_then_recovers(self):
        for strategy in ("dynamic", "round-robin"):
            for origin in ("single", "joint"):
                with self.subTest(strategy=strategy, origin=origin), TemporaryDirectory() as folder:
                    w = Workspace(Catalog(), Model(), Path(folder))
                    key = w.create_chat(dict(strategy=strategy, max_turns=100))["id"]

                    def act(revision, kind, value=None):
                        event = dict(kind=kind)
                        if value is not None:
                            event["value"] = value
                        return process(w, dict(session=key, strategy=strategy, budget=120,
                                               anchor=w.views[key]["records"][-1]["id"],
                                               revision=revision, event=event))

                    j = act(0, "conditions", dict(quantity=400, held_sku="B", hold=32))
                    self.assertEqual(j["selected"]["units"]["B"], 100)
                    w.apply(key, dict(action="coupon", coupon=35))
                    msg = "华东仓商品B复点后可用80件。"
                    if origin == "single":
                        w.apply(key, dict(action="message", text=msg))
                        j = process(w, dict(session=key))
                    else:
                        j = act(j["revision"], "message", msg)
                    self.assertTrue(w.view(key)["output"]["stock_conflict"]["pending"])
                    self.assertIn("B", j["stock_disputes"])
                    self.assertTrue(all("B" not in plan["units"] for plan in j["options"].values()))
                    with self.assertRaises(ValueError):
                        act(j["revision"], "finish")
                    w.apply(key, dict(action="message", text="华东仓B复点后确认可售205件。"))
                    self.assertEqual(w.view(key)["output"]["status"], "ready")
                    j = act(j["revision"], "choose", "profit")
                    self.assertEqual(j["stock_limits"]["B"]["free"], 173)
                    self.assertNotIn("B", j.get("stock_disputes", {}))
                    act(j["revision"], "finish")
                    w.apply(key, dict(action="finish"))
                    restored = Workspace(Catalog(), Model(), Path(folder))
                    self.assertFalse(restored.archive_errors)
                    self.assertEqual(restored.view(key)["output"]["sku"], "B")
