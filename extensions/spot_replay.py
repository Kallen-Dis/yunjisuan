"""Replay real local-model responses with unchanged inputs through the web spot-check path."""

import argparse
import json
import tempfile
from copy import deepcopy
from pathlib import Path

from promotion.brief import yuan
from promotion.data import Catalog, same_value
from promotion.independent import run_independent
from promotion.model import Model
from promotion.web import Workspace, read_archive

from .scale import expanded

CASES = ((50, ("P00043", "P00032", "P00013")), (2000, ("P01126", "P00687", "P00601")))


def require(ok, key):
    if not ok:
        raise ValueError(str(key))


def catalog_at(path, size):
    f = path / "catalog.json"
    f.write_text(json.dumps(expanded(size, 811)), encoding="utf8")
    return Catalog(f)


def record(weights, path):
    from promotion.local_model import LocalModel

    class Capture(LocalModel):
        def request(self, payload):
            self.saved = super().request(payload)
            self.payload = payload
            return self.saved

    path.parent.mkdir(parents=True, exist_ok=True)
    m = Capture(weights)
    with tempfile.TemporaryDirectory() as name, path.open("x", encoding="utf8") as log:
        for size, skus in CASES:
            cat = catalog_at(Path(name), size)
            c = cat.defaults.update({"coupon": 3500}, cat.regions)
            for sku in skus:
                for role in ("inventory", "pricing"):
                    a, t = run_independent(cat, m, role, c, [sku])
                    entry = {
                        "size": size,
                        "sku": sku,
                        "role": role,
                        "output": a.output,
                        "model": m.name,
                        "payload": m.payload,
                        "reply": m.saved,
                        "note": t.records[-1]["data"],
                        "call": next(
                            x["data"] for x in t.records if x["kind"] == "model_call"
                        ),
                    }
                    log.write(json.dumps(entry, ensure_ascii=False) + "\n")
                    log.flush()


class Replay(Model):
    @property
    def mode(self):
        return "local-llm"

    def request(self, payload):
        require(same_value(payload, self.entry["payload"]), "模型输入发生变化")
        return deepcopy(self.entry["reply"])


def mutations(row):
    """Change one assertion per replay. Only a safe rejection is acceptable."""
    raw = row["reply"]["choices"][0]["message"]["content"]
    checked = json.loads(
        raw.partition("\n")[2].rsplit(chr(96) * 3, 1)[0]
        if raw.startswith(chr(96) * 3)
        else raw
    )
    sku = row["sku"]
    fact = row["output"]["rows"][sku]
    stock = row["role"] == "inventory"
    keyed = fact["fact_id"] in checked
    key = fact["fact_id"] if keyed else "summary"
    original = checked[key]

    def change(label, part, new):
        require(part in original, (label, original))
        return label, {**checked, key: original.replace(part, new, 1)}

    if sku not in original:
        # An old incomplete sentence has no per-product assertion to mutate.
        return
    yield change("商品", sku, "P99999")
    yield change("编号截断", sku, sku[:-1])
    if stock:
        yield change("地区", "华东", "华南")
        n = fact["available"]
        if n is None:
            yield change("缺失当零", "库存待核实", "可售0件")
        else:
            yield change("可售数", f"{n}件", f"{n + 1}件")
            yield change("编号数量粘连", "可售", "")
        yield "依据", {"r9999": original}
    else:
        margin = fact["margin"]
        if keyed:
            yield change("利润偏差一分", yuan(margin), yuan(margin + 1))
        else:
            yield change(
                "利润偏差一分", f"{margin / 100:.2f}", f"{(margin + 1) / 100:.2f}"
            )
        yield change(
            "结论颠倒",
            "达标" if fact["eligible"] else "不达标",
            "不达标" if fact["eligible"] else "达标",
        )
        if keyed:
            yield change("遗漏结论", "，达标" if fact["eligible"] else "，不达标", "")
            yield "依据", {"r9999": original}
        else:
            yield change("底线", "15.00", "14.99")
            yield "依据", {**checked, "evidence_ids": ["r9999"]}


def check(path, baseline=False, validation_only=False):
    records = list(map(json.loads, path.read_text(encoding="utf8").splitlines()))
    keys = [
        (size, sku, role)
        for size, skus in CASES
        for sku in skus
        for role in ("inventory", "pricing")
    ]
    result = []
    with tempfile.TemporaryDirectory() as name:
        directory = Path(name)
        for row, case in zip(records, keys, strict=True):
            size, sku, role = case
            require((row["size"], row["sku"], row["role"]) == case, case)
            cat = catalog_at(directory, size)
            m = Replay(name=row["model"])
            object.__setattr__(m, "entry", row)
            w = Workspace(cat, m, directory / str(len(result)))
            args = {
                "sku": sku,
                "role": role,
                "coupon": "35",
                "min_margin": "15",
                "region": "华东",
            }
            v = w.spot(args)
            saved = read_archive(w.directory / (v["id"] + ".json"), cat)
            call = next(
                x["data"] for x in saved["records"] if x["kind"] == "model_call"
            )
            note = saved["records"][-1]["data"]
            require(same_value(saved["output"], row["output"]), case)
            if baseline:
                require(
                    same_value(note, row["note"]) and same_value(call, row["call"]),
                    case,
                )
            elif not validation_only:
                require(
                    call["status"] == "ok" and saved["assessment"]["model_verified"],
                    (case, call),
                )
                require(
                    same_value(note, row["note"]) and same_value(call, row["call"]),
                    case,
                )
            rejected = []
            for label, bad in mutations(row):
                reply = deepcopy(row["reply"])
                reply["choices"][0]["message"]["content"] = json.dumps(
                    bad, ensure_ascii=False
                )
                object.__setattr__(m, "entry", {**row, "reply": reply})
                changed = w.spot(args)
                require(
                    changed["records"][-1]["data"]["origin"] == "fallback"
                    and not changed["assessment"]["model_verified"]
                    and same_value(changed["output"], row["output"]),
                    (case, label),
                )
                rejected.append(label)
            result.append(
                {
                    "size": size,
                    "sku": sku,
                    "role": role,
                    "verified": saved["assessment"]["model_verified"],
                    "note": note,
                    "rejected": rejected,
                }
            )
    return result


def main():
    p = argparse.ArgumentParser()
    p.add_argument("replies", type=Path)
    flags = p.add_mutually_exclusive_group()
    flags.add_argument("--baseline", action="store_true")
    flags.add_argument("--validation-only", action="store_true")
    p.add_argument("--record", type=Path)
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    if args.record:
        record(args.record, args.replies)
    result = check(args.replies, args.baseline, args.validation_only)
    if args.out:
        args.out.write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8"
        )
    print(
        "完整说明",
        sum(bool(r["verified"]) for r in result),
        "/",
        len(result),
        "错误回复被拒",
        sum(len(r["rejected"]) for r in result),
    )


if __name__ == "__main__":
    main()
