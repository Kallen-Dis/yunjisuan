"""Paired paraphrases with the same session and verified evidence."""
from itertools import permutations
import json
from pathlib import Path
import unittest

if __package__:
    from .test_grounding import probe
else:
    from test_grounding import probe
from promotion.grounding import check_summary
from promotion.data import Catalog
from promotion.engine import Session
from promotion.model import Model

PAIRS = [
    ("华南", "inventory", "华南地区可售商品总量为：A 120件，B 150件，C 110件，D 130件，E 库存待核实。", "华南地区可售商品总量为：A 150件，B 120件，C 110件，D 130件，E 库存待核实。"),
    ("华东", "inventory", "在华东，商品A的可售库存为300件。", "在华南，商品A的可售库存为300件。"),
    ("华东", "inventory", "A、B和C的可售量分别为300、210和110件。", "A、B和C的可售量分别为300、110和210件。"),
    ("华南", "inventory", "A和B分别可售120件、150件。", "A和B分别可售120件。"),
    ("华东", "inventory", "E的库存尚未核实，A可售300件", "A的库存尚未核实，A可售300件"),
    ("华东", "pricing", "A和B的单件利润分别是21元和36元", "A和B的单件利润分别是36元和21元"),
    ("华东", "pricing", "商品D每件利润为15元，刚好达到利润底线。", "商品A每件利润为21元，刚好达到利润底线。"),
    ("华东", "pricing", "A的单件利润为21元，高于15元的利润底线。", "D的单件利润为15元，高于15元的利润底线。"),
    ("华东", "pricing", "使用20元优惠券后，B每件可赚36元。", "使用15元优惠券后，B每件可赚36元。"),
    ("华东", "planner", "本次活动建议选用商品A，限量为200件，每件利润为21元。", "本次活动建议选用商品B，限量为200件，每件利润为21元。"),
    ("华东", "planner", "单件利润21元，活动限量200件，推荐A。", "单件利润21元，活动限量200件，推荐A，建议选择B。"),
    ("华东", "planner", "建议选择A（限量200件，单件利润21元），可以发布。", "建议选择A（限量200件，单件利润21元），不可以发布。"),
    ("华南", "planner", "目前没有符合条件的商品，因此暂时无法发布活动。", "目前没有符合条件的商品，因此可以发布活动。"),
    ("华南", "planner", "活动暂不具备发布条件。", "活动已具备发布条件。"),
]


def results():
    for region, role, good, bad in PAIRS:
        for text, valid in ((good, True), (bad, False)):
            yield dict(probe(region, role, text)[1], valid=valid)


class ParaphraseTests(unittest.TestCase):
    def test_paired_paraphrases(self):
        for row in results():
            with self.subTest(reply=row["reply"]):
                self.assertEqual(row["origin"], "llm" if row["valid"] else "fallback")

    def test_archived_inventory_summaries(self):
        root = Path(__file__).resolve().parents[1] / "evidence" / "scheduling"
        for folder, expected in [("limits/example/a4cc0214d69c", True), ("model-before/7f859a364b72", False)]:
            trace = (root / folder / "trace.jsonl").read_text(encoding="utf-8")
            rows = {r["id"]: r for r in map(json.loads, trace.splitlines())}
            target = "可售商品总量为" if expected else "D 250 件，库存待核实"
            note = next(r for r in rows.values() if r["kind"] == "message" and target in r["data"]["text"])
            output = rows[note["refs"][0]]["data"]["output"]
            self.assertEqual(check_summary(note["data"]["text"], output), expected)

    def test_scoped_lists(self):
        s, _ = probe("华东", "inventory", "A库存300件")
        for role, good, bad in [
            ("inventory", "A、B分别可售300件和210件，E尚待核实", "A、B分别可售300件和210件，C尚待核实"),
            ("inventory", "华东A、B可售量分别为300、210件；库存待核实的是E", "华东A、B可售量分别为300、210件；库存待核实的是A"),
            ("pricing", "使用20元优惠券后，A和B的利润分别为21和36元，均达标",
             "使用15元优惠券后，A和B的利润分别为21和36元，均达标"),
            ("pricing", "A、B的利润分别为21、36元，均达标", "A、B的利润分别为21、36元，均不达标"),
            ("planner", "限量200件的A单件利润21元。", "限量200件的B单件利润21元。"),
        ]:
            output = s.artifacts[role].output
            self.assertTrue(check_summary(good, output), good)
            self.assertFalse(check_summary(bad, output), bad)

    def test_malformed_lists_do_not_throw(self):
        for text in ["A和B分别可售300和210件件", "A和B分别可售300件和210元",
                     "A和A分别可售300和300件", "A和B分别可售300件和210件，",
                     "A、B可售量分别为300、210件，活动可发布", "A可售3 00件"]:
            _, result = probe("华东", "inventory", text)
            self.assertEqual(result["origin"], "fallback", text)

    def test_list_permutations_and_boundaries(self):
        catalog = Catalog()
        for region in catalog.regions:
            for coupon in (2000, 3500, 4100, 4101):
                params = catalog.defaults.update(dict(region=region, coupon=coupon), catalog.regions)
                session = Session(catalog, params, Model(), "reuse")
                session.start()
                inventory = session.artifacts["inventory"].output
                prices = session.artifacts["pricing"].output
                known = [k for k, v in inventory["rows"].items() if v["available"] is not None]
                for a, b, c in permutations(known, 3):
                    x, y, z = [inventory["rows"][k]["available"] for k in (a, b, c)]
                    prefix = f"{region}，{a}、{b}及{c}的库存分别为"
                    self.assertTrue(check_summary(prefix + f"{x}、{y}及{z}件", inventory))
                    self.assertEqual(check_summary(prefix + f"{z}、{y}及{x}件", inventory), x == z)
                for a, b in permutations(prices["rows"], 2):
                    x, y = [prices["rows"][k] for k in (a, b)]
                    pair = f"{a}和{b}单件利润分别为{x['margin']/100:.2f}元和{y['margin']/100:.2f}元"
                    self.assertTrue(check_summary(pair, prices), pair)
                    self.assertEqual(check_summary(pair + "，均达标", prices), x["eligible"] and y["eligible"])
                    self.assertEqual(check_summary(pair + "，均不达标", prices), not (x["eligible"] or y["eligible"]))
                    for relation, expected in [("高于", x["margin"] > params.min_margin),
                                               ("恰好达到", x["margin"] == params.min_margin),
                                               ("低于", x["margin"] < params.min_margin)]:
                        text = f"{a}每件利润{x['margin']/100:.2f}元，{relation}利润底线"
                        self.assertEqual(check_summary(text, prices), expected, text)

    def test_claim_and_verified_value(self):
        row = dict(metric="stock", sku="C", claimed=500, verified=110, status="rejected", proof="r0048")
        output = {"resolutions": [row]}
        text = "C声称可售500件，实际可售110件，主张不成立。"
        self.assertTrue(check_summary(text, output))
        for bad in (text.replace("500", "110"), text.replace("110", "500"),
                    text.replace("不成立", "成立"), text.replace("C", "A")):
            self.assertFalse(check_summary(bad, output))


if __name__ == "__main__":
    for item in results():
        print(json.dumps(item, ensure_ascii=False))
