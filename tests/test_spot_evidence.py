"""Catalog snapshots and imported rows have distinct roles in a saved spot check."""
from pathlib import Path
import unittest

from promotion.audit import AuditError
from promotion.data import Catalog, read_json
from promotion.web import read_archive


ARCHIVES = Path(__file__).resolve().parents[1] / "evidence" / "scheduling" / "independent"
INVENTORY = ARCHIVES / "e6baa0d75d3e.json"
PRICING = ARCHIVES / "419cb759e091.json"
PLANNER = ARCHIVES / "90f0ca075a03.json"


class SpotEvidenceTests(unittest.TestCase):
    def test_supplied_label_cannot_exempt_catalog_sources(self):
        catalog = Catalog()
        for path, source, changes in (
            (INVENTORY, "stock:B:华南", {"on_hand": 0}),
            (PRICING, "product:D", {"price": 1}),
            (PLANNER, "rules", {"priority": ["A"]}),
            (PLANNER, "stock:B:华东", {"reserved": 500}),
            (PLANNER, "product:B", {"cost": 0}),
            (PLANNER, "missing:E:华东", {"found": True}),
        ):
            with self.subTest(archive=path.name, source=source):
                view = read_json(path)
                row = next(r for r in view["records"] if r["id"] == source)
                row["data"]["source_kind"] = "supplied_artifact"
                row["data"]["value"].update(changes)
                with self.assertRaisesRegex(AuditError, "原始资料不一致"):
                    read_archive(path, catalog, view=view)

    def test_planner_accepts_only_the_supplied_row_for_each_sku(self):
        catalog = Catalog()
        original = read_archive(PLANNER, catalog)
        self.assertTrue(original["assessment"]["model_verified"])
        for role in ("inventory", "pricing"):
            for change in ("wrong_row", "missing_kind"):
                with self.subTest(role=role, change=change):
                    view = read_json(PLANNER)
                    supplied = next(r["data"] for r in view["records"]
                                    if r["data"].get("locator") == "output.rows.B"
                                    and r["data"]["source"].endswith(role + ".json"))
                    if change == "wrong_row":
                        supplied["locator"] = "output.rows.E"
                    else:
                        del supplied["source_kind"]
                    with self.assertRaisesRegex(AuditError, "抽测输入与证据不符"):
                        read_archive(PLANNER, catalog, view=view)
