"""Exercise the actual web API on isolated generated catalogs over loopback."""

import argparse
import json
import tempfile
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from threading import Thread

from promotion.data import Catalog
from promotion.model import Model
from promotion.web import Workspace, handler_for, read_archive

from .scale import expanded, verify


def require(ok, desc):
    if not ok:
        raise ValueError(desc)


def trial(directory, size, seed, strategy):
    data = expanded(size, seed)
    catalog_path = directory / "catalog.json"
    catalog_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")
    cat = Catalog(catalog_path)
    workspace = Workspace(cat, Model(), directory / "archives")

    class LocalTrialHandler(handler_for(workspace)):
        def log_request(self, code="-", size="-"):
            if code not in (200, 201, 409):
                super().log_request(code, size)

    api = ThreadingHTTPServer(("127.0.0.1", 0), LocalTrialHandler)
    worker = Thread(
        target=api.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True
    )
    worker.start()

    def call(url="", payload=None, status=200):
        conn = HTTPConnection(*api.server_address, timeout=90)
        try:
            conn.request(
                "GET" if payload is None else "POST",
                "/api/sessions" + url,
                None if payload is None else json.dumps(payload),
                {"Content-Type": "application/json"},
            )
            res = conn.getresponse()
            ans = json.loads(res.read())
            require(res.status == status, (url, res.status, str(ans)[:200]))
            return ans
        finally:
            conn.close()

    try:
        v = call("", {"strategy": strategy}, 201)
        expected = dict(data["rules"]["defaults"])
        verify(v["output"], data, expected)
        uid = "/" + v["id"]
        first = v["output"]["sku"]
        rev = v["records"][-1]["id"]
        payload = {"action": "coupon", "coupon": "35", "last": rev}
        require(call(uid + "/preview", payload)["fits"], "preview")
        require(call(uid)["records"][-1]["id"] == rev, "preview mutated state")
        v = call(uid + "/events", payload)
        expected.update(coupon=3500)
        verify(v["output"], data, expected)
        call(uid + "/events", payload, 409)
        v = call(
            uid + "/events", {"action": "stock-demo", "last": v["records"][-1]["id"]}
        )
        verify(v["output"], data, expected)
        sku = v["output"]["sku"]
        n = v["output"]["available"]
        rows = [
            row
            for r in v["records"]
            if r["kind"] == "artifact"
            for row in r["data"]["output"].get("resolutions", [])
        ]
        actual = [
            (r["metric"], r["claimed"], r["verified"], r["status"], r["sku"])
            for r in rows
        ]
        target = [
            ("stock", 500, n, "verified" if n == 500 else "rejected", sku),
            ("quantity", 400, n, "verified" if n >= 400 else "rejected", sku),
        ]
        passed = actual == target and len(v["active_checks"]) == 2
        final = call(
            uid + "/events", {"action": "finish", "last": v["records"][-1]["id"]}
        )
        verify(final["output"], data, expected)
        call(uid + "/events", {"action": "stock-demo"}, 409)
        path = workspace.directory / (v["id"] + ".json")
        saved = read_archive(path, cat)
        require(
            saved["output"] == final["output"]
            and saved["status"] == "finished"
            and not saved["editable"],
            "archive",
        )
        return {
            "size": size,
            "seed": seed,
            "strategy": strategy,
            "initial": first,
            "after_coupon": sku,
            "expected": target,
            "observed": actual,
            "passed": passed,
            "archive": path.name,
            "archive_bytes": path.stat().st_size,
        }
    finally:
        api.shutdown()
        worker.join()
        api.server_close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--sizes", nargs="+", type=int, default=[5, 50, 500, 2000])
    ap.add_argument("--baseline", action="store_true")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    results = []
    with (args.out / "sessions.jsonl").open("x", encoding="utf8") as log:
        for size in args.sizes:
            for strategy in ("dynamic", "reuse"):
                with tempfile.TemporaryDirectory() as tmp:
                    keep = size == 50 and strategy == "reuse"
                    path = args.out / "example" if keep else Path(tmp)
                    path.mkdir(exist_ok=True)
                    row = trial(path, size, 811, strategy)
                    observed = row["observed"]
                    label = "一致" if row["passed"] else "不符"
                    print(
                        f"{size:>4} 款  {strategy:<7}  {row['after_coupon']:<6}  "
                        f"核验 {len(observed)}/2  {label}  可售 {row['expected'][0][2]} 件",
                        flush=True,
                    )
                    results.append(row)
                    log.write(json.dumps(row, ensure_ascii=False) + "\n")
                    log.flush()
    print(
        f"共 {len(results)} 组，符合预期 {sum(x['passed'] for x in results)} 组。明细见 {args.out / 'sessions.jsonl'}"
    )
    if not args.baseline and not all(x["passed"] for x in results):
        raise SystemExit("库存纠偏与独立复算不符")


if __name__ == "__main__":
    main()
