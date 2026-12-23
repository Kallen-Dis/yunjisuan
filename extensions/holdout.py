"""Fixed second sample: new seed, region, IDs and alternating coupons."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from promotion.data import Catalog, same_value
from promotion.grounding import assess_explanations
from promotion.independent import run_independent

from .scale import expanded
from .spot_replay import Replay, require


def sample(model, observations=None):
    with TemporaryDirectory() as name:
        path = Path(name) / "catalog.json"
        path.write_text(json.dumps(expanded(500, 20261220)), encoding="utf8")
        cat = Catalog(path)
        for i in range(5, 11):
            sku = f"P{i:05d}"
            coupon = 2001 if i % 2 else 3500
            c = cat.defaults.update({"region": "华南", "coupon": coupon}, cat.regions)
            for role in ("inventory", "pricing"):
                if observations is not None:
                    object.__setattr__(model, "entry", next(observations))
                artifact, trace = run_independent(cat, model, role, c, [sku])
                response = model.entry if observations is not None else model.saved
                yield {
                    "sku": sku,
                    "region": c.region,
                    "coupon": coupon,
                    "role": role,
                    "output": artifact.output,
                    "model": model.name,
                    "payload": response["payload"],
                    "reply": response["reply"],
                    "note": trace.records[-1]["data"],
                    "assessment": assess_explanations(trace.records, model.mode),
                }


def record(weights, path):
    from promotion.local_model import LocalModel

    class Capture(LocalModel):
        def request(self, payload):
            reply = super().request(payload)
            self.saved = {"payload": payload, "reply": reply}
            return reply

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf8") as out:
        for row in sample(Capture(weights)):
            print(json.dumps(row, ensure_ascii=False), file=out, flush=True)
            print(
                row["sku"], row["role"], row["assessment"]["model_verified"], flush=True
            )


def verify(path):
    data = [json.loads(line) for line in path.read_text(encoding="utf8").splitlines()]
    require(len(data) == 12, path)
    replay = Replay(name=data[0]["model"])
    for row, actual in zip(data, sample(replay, iter(data)), strict=True):
        require(same_value(row, actual), row["sku"])
    print(
        path.name,
        "完整说明",
        sum(x["assessment"]["model_verified"] for x in data),
        "/",
        len(data),
    )
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--record", type=Path)
    args = parser.parse_args()
    if args.record:
        record(args.record, args.path)
    verify(args.path)
