"""Frozen five-product inventory inputs, outside R03. No tuning during this run."""
import argparse
import json
from pathlib import Path
from promotion.data import same_value, unique_fields
from promotion.grounding import assess_explanations
from promotion.agents import Agents
from promotion.trace import Trace
from promotion.data import Catalog
from .factor import Replay, check
from .mixed import capture
from .inventory_variant import EXPERIMENT

# Availability is after existing reservations and safety stock, in A,B,C,D,E order.
INPUTS = (
    ("华东", (198, 200, 201, 0, None)),
    ("华南", (None, 15, 216, None, 10)),
    ("华东", (203, 202, 201, 200, 199)),
    ("华南", (0, 0, None, None, None)),
    ("华东", (None, None, None, None, None)),
    ("华南", (1, 9, 99, 999, 9999)),
)


def trial(model, region, availability):
    cat = Catalog()
    for sku, qty in zip("ABCDE", availability, strict=True):
        if qty is None:
            cat.stock.pop((sku, region), None)
        else:
            cat.stock[sku, region] = dict(sku=sku, region=region, warehouse="TEST",
                                          on_hand=qty + 10, reserved=5, safety=5)
    # Isolated role test on synthetic rows, never a published session.
    cat.dataset = "FIVE-CHECK"
    cat.pointers = {k: v for k, v in cat.pointers.items() if not k.startswith("stock:")}
    for i, (k, area) in enumerate(cat.stock):
        cat.pointers[f"stock:{k}:{area}"] = f"/stock/{i}"
    t = Trace()
    a = Agents(cat, t, model)
    region_id = t.add("constraint", dict(field="region", value=region))
    dispatch = t.add("dispatch", dict(role="inventory", action="produce"), [region_id])
    art = a.inventory(cat.defaults.update(dict(region=region), cat.regions),
                      dict(region=region_id), list("ABCDE"), dispatch)
    rows = art.output["rows"]
    check(list(rows) == list("ABCDE") and
          same_value([r["available"] for r in rows.values()], list(availability)), "库存不符")
    metrics = assess_explanations(t.records, model.mode)
    call = next(r["data"] for r in t.records if r["kind"] == "model_call")
    return dict(output=art.output, message=t.records[-1]["data"], call=call,
                tokens=call["input_tokens"] + call["output_tokens"], **metrics)


def design():
    for i, (area, qty) in enumerate(INPUTS):
        for flag in ((False, True) if i % 2 == 0 else (True, False)):
            yield dict(id=i + 1, region=area, availability=list(qty), separate=flag)


def collect(model, path):
    with path.open("x", encoding="utf8") as f:
        for spec in design():
            model.separate_area = spec["separate"]
            model.samples.clear()
            result = trial(model, spec["region"], spec["availability"])
            (item,) = model.samples
            print(json.dumps(dict(input=spec, sample=item, result=result), ensure_ascii=False),
                  file=f, flush=True)
            print(spec["id"], spec["separate"], result["model_verified"], result["tokens"], flush=True)


def review(path=EXPERIMENT / "holdout.jsonl"):
    samples = [json.loads(x, object_pairs_hook=unique_fields)
               for x in path.read_text(encoding="utf8").splitlines()]
    scores = {False: [], True: []}
    outputs = {}
    for spec, row in zip(design(), samples, strict=True):
        check(same_value(row["input"], spec), "试验条件不符")
        model = Replay(name="qwen2.5-0.5b-instruct")
        model.separate_area = spec["separate"]
        model.calls = [row["sample"]]
        result = trial(model, spec["region"], spec["availability"])
        check(not model.calls and same_value(result, row["result"]), "回放不一致")
        check(same_value(outputs.setdefault(spec["id"], result["output"]), result["output"]), "业务产物不一致")
        scores[model.separate_area].append(result)
    for flag, rows in scores.items():
        print("地区独立" if flag else "原提示", sum(r["model_verified"] for r in rows),
              "/", len(rows), sum(r["tokens"] for r in rows), "Token")
    return scores


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--local-model", type=Path)
    parser.add_argument("--out", type=Path)
    a = parser.parse_args()
    if a.local_model:
        if not a.out:
            parser.error("实测请指定新文件")
        collect(capture(a.local_model), a.out)
    review(a.out or EXPERIMENT / "holdout.jsonl")
