"""Named web scenarios and read-only questions about an audited final plan."""

import json
import re
import unicodedata
from pathlib import Path
from tempfile import TemporaryDirectory

from promotion.brief import yuan
from promotion.data import Catalog, same_value, unique_fields
from promotion.impact import latest_change
from promotion.model import Model

from .followup import answer, classify, when_unavailable
from .mixed import numbered_catalog
from .review import Review
from .scale import expanded
from .semantic import Router

SIZES = {"standard": 5, "numbered": 5, "ex50": 50, "ex500": 500, "ex2000": 2000}


def explain_change(review, sku, result):
    """Link the most recent material update to the affected business facts."""
    records = review.records
    change = latest_change(records.values())
    if not change:
        return
    previous, current = (records[change[k]] for k in ("previous", "current"))
    old, new = (plan["data"]["output"] for plan in (previous, current))
    if (
        new["sku"] != review.result["sku"]
        or new["constraints"] != review.result["constraints"]
    ):
        raise ValueError("归档中的最近一次条件变化与终稿不一致。")
    updates = [
        r
        for r in records.values()
        if previous["seq"] < r["seq"] < current["seq"]
        and r["kind"] == "event"
        and r["data"]["type"] == "update"
        and r["data"]["changes"]
    ]
    if not updates:
        raise ValueError("缺少条件调整记录。")
    fields = {
        "coupon": ("券额", yuan),
        "min_margin": ("利润底线", yuan),
        "region": ("地区", str),
        "quantity": ("限量", lambda n: f"{n}件"),
    }
    delta = []
    for name in change["changed"]:
        label, fmt = fields[name]
        delta.append(
            f"{label}从{fmt(change['before'][name])}改为{fmt(change['after'][name])}"
        )
    refs = [r["id"] for r in updates] + [previous["id"], current["id"]]
    sources = []
    for plan in (old, new):
        selection = plan["judgments"]["selection"]
        refs.append(selection)
        sources.append(records[selection]["refs"][:2])
    note = "最近一次调整将" + "、".join(delta) + "。"
    from promotion.stock_alerts import held_candidates
    holds = held_candidates(records.values())
    if previous["id"] in holds or current["id"] in holds:
        for when, plan, out in (("调整前", previous, old), ("调整后", current, new)):
            hold = holds.get(plan["id"])
            if hold:
                cap = min(hold["reports"], key=lambda r: r["count"])
                refs.append(cap["event"])
                if hold.get("pending"):
                    note += f"{when}商品 {hold['sku']} 的库存待核实，暂停发布。"
                    continue
                note += (f"{when}商品 {hold['sku']} 的盘点上限为 {cap['count']} 件，"
                         f"低于限量 {hold['requested']} 件，暂停发布。")
            else:
                note += when + ("选择" + out["sku"] if out["sku"] else "无法发布") + "。"
    elif old["sku"] != new["sku"]:
        before = "选择" + old["sku"] if old["sku"] else "无法发布"
        after = "选择" + new["sku"] if new["sku"] else "无法发布"
        note += f"调整前{before}，调整后{after}。"
    elif new["sku"]:
        note += f"调整前后均选择{new['sku']}。"
    else:
        note += "调整前后均无法发布。"
    # Compare the same product on both sides, never the two winners' margins.
    focus = old["sku"] if sku == new["sku"] and old["sku"] else sku
    states = []
    for role, prior, active in zip(("库存", "定价"), *sources):
        refs.extend((prior, active))
        if prior == active:
            states.append(f"{role}沿用")
            continue
        origin = records[records[active]["refs"][0]]
        refs.append(origin["id"])
        if origin["kind"] == "reuse":
            refs.append(origin["data"]["from"])
            states.append(
                f"{role}按新底线重筛"
                if origin["data"].get("operation") == "rescreen"
                else f"{role}复用历史结果"
            )
        else:
            states.append(f"{role}重新核算")
        left, right = (
            records[k]["data"]["output"]["rows"][focus] for k in (prior, active)
        )
        refs.extend((left["fact_id"], right["fact_id"]))
        if role == "库存":

            def show(row):
                return "未知" if row["available"] is None else f"{row['available']}件"

            note += (
                f"{focus}账面可售量由{show(left)}变为{show(right)}。"
                if show(left) != show(right)
                else f"{focus}账面可售量仍为{show(right)}。"
            )
        elif left["margin"] != right["margin"]:
            note += (
                f"{focus}单件利润由{yuan(left['margin'])}变为{yuan(right['margin'])}。"
            )
        else:
            note += f"{focus}单件利润仍为{yuan(right['margin'])}。"
    if focus != sku:
        item = review.candidates[focus]
        if "pricing_ineligible" in item["reasons"]:
            short = review.c.min_margin - item["margin"]
            note += (
                f"{focus}比利润底线少{yuan(short)}。"
                if short > 0
                else f"{focus}的券后价不大于零。"
            )
        cap = review.limits.get(focus)
        short_stock = cap and cap["count"] < review.c.quantity
        waiting = review.waiting.get(focus)
        same_limit = (previous["id"] in holds and
                      old["constraints"]["region"] == review.c.region and
                      old["constraints"]["quantity"] == review.c.quantity)
        if waiting:
            refs.append(waiting)
            note += f"{focus}的库存仍待核实。"
        elif short_stock and not same_limit:
            refs.append(cap["event"])
            note += f"{focus}盘点上限为 {cap['count']} 件，低于新方案要求的 {review.c.quantity} 件。"
        elif not short_stock and "insufficient_stock" in item["reasons"]:
            note += f"{focus}可售{item['available']}件，低于新方案要求的{review.c.quantity}件。"
        if "stock_pending" in item["reasons"]:
            note += f"{focus}在当前地区缺少库存记录。"
        if not item["reasons"] and not short_stock and not waiting:
            note += f"{focus}仍符合条件，但{sku}优先级更高。"
        for active in sources[1]:
            refs.append(records[active]["data"]["output"]["rows"][focus]["fact_id"])
    note += "，".join(states) + "。"
    # A later recount can unblock the same candidate without changing any conditions.
    if current["id"] in holds and review.result["status"] == "ready":
        from promotion.stock_alerts import replaces_prior
        winner = review.result["sku"]
        available = review.result["available"]
        for row in reversed(list(records.values())):
            if row["seq"] <= current["seq"]:
                break
            data = row["data"]
            if row["kind"] == "event" and any(
                r["sku"] == winner and r["region"] == review.c.region
                and replaces_prior(r, data["claims"], available)
                for r in data.get("stock_reports", [])
            ):
                refs.append(row["id"])
                break
        cap = review.limits.get(winner)
        if cap:
            refs.append(cap["event"])
            available = cap["count"]
        note += (f"随后复点确认商品 {winner} 可售 {available} 件，"
                 f"满足限量 {review.c.quantity} 件，已解除暂停，最终方案已提交。")
    result["text"] += "\n" + note
    result["refs"] = list(dict.fromkeys([*refs, *result["refs"]]))


class Scenarios:
    def __init__(self, default, model, root):
        self.catalogs = {"standard": default}
        self.model = model
        self.root = root
        self.router = None
        self._snapshots = {"standard": default.path.read_bytes()}
        self._last_review = None

    def catalog(self, key):
        if not isinstance(key, str) or key not in SIZES:
            raise ValueError("请选择已有商品场景。")
        if key not in self.catalogs:
            data = (
                numbered_catalog() if key == "numbered" else expanded(SIZES[key], 811)
            )
            path = self.root / "catalogs" / key / "catalog.json"
            if not path.is_file():
                path.parent.mkdir(exist_ok=True, parents=True)
                with TemporaryDirectory(dir=path.parent) as tmp:
                    snapshot = Path(tmp) / path.name
                    snapshot.write_text(
                        json.dumps(data, ensure_ascii=False), encoding="utf8"
                    )
                    snapshot.replace(path)
            raw = path.read_bytes()
            if not same_value(
                json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_fields),
                data,
            ):
                raise ValueError("商品快照与场景不符，已停止载入。")
            loaded = Catalog(path)
            if path.read_bytes() != raw:
                raise ValueError("载入期间商品快照发生变化，请重新载入。")
            self._snapshots[key] = raw
            self.catalogs[key] = loaded
        return self.catalogs[key]

    def model_for(self, key):
        # A whole stress-test catalog is not a language-model prompt.
        return Model() if SIZES[key] > 5 else self.model

    def key(self, catalog):
        return next(k for k, v in self.catalogs.items() if v is catalog)

    def _review(self, view, key, catalog):
        # Only one audited conversation is retained. Compare the source bytes
        # on each request; a length or timestamp match cannot establish identity.
        path = self.root / (view["id"] + ".json")
        raw = path.read_bytes()
        if catalog.path.read_bytes() != self._snapshots[key]:
            raise ValueError("商品快照已变化")
        prior = self._last_review
        if (
            prior
            and prior[0] is view
            and prior[1] == raw
            and prior[2].catalog is catalog
        ):
            return prior[2]
        review = Review(catalog, path, archive_bytes=raw)
        if review.run != view["id"] or not same_value(
            list(review.records.values()), view["records"]
        ):
            raise ValueError("归档已变化")
        self._last_review = (view, raw, review)
        return review

    def question(self, view, payload):
        sku, text = payload.get("sku"), payload.get("text")
        if (
            not isinstance(sku, str)
            or not isinstance(text, str)
            or not 1 <= len(text.strip()) <= 90
        ):
            raise ValueError("请选择商品并输入 1–90 字的问题。")
        sku = unicodedata.normalize("NFKC", sku).strip().upper()
        text = unicodedata.normalize("NFKC", text.strip())
        key = view.get("scenario", "standard")
        catalog = self.catalog(key)
        if sku not in catalog.products:
            raise ValueError("当前会话没有该商品，请核对编号。")
        # Resolve a matching prefix or a single explicit selection question.
        # A second identifier must never silently switch the selected product.
        text = re.sub(r"^请问[，,：:\s]*", "", text)
        name = unicodedata.normalize("NFKC", catalog.products[sku]["name"])
        if re.fullmatch(
            rf"(?:这次)?(?:为什么|为何|为啥)(?:没|没有|又|改|重新)?选(?:择|中)?了?\s*"
            rf"(?:商品)?(?:{re.escape(sku)}|{re.escape(name)})[?。]?",
            text,
            re.IGNORECASE,
        ):
            text = "选品理由是什么？"
        text = re.sub(
            rf"^(?:商品)?{re.escape(sku)}(?![A-Za-z0-9_])[:，,\s]*",
            "",
            text,
            flags=re.IGNORECASE,
        )
        text = re.sub(
            rf"^{re.escape(name)}(?![A-Za-z0-9_])[:，,\s]*",
            "",
            text,
            flags=re.IGNORECASE,
        )
        other = any(
            k != sku and row["name"] in text for k, row in catalog.products.items()
        )
        if re.search(r"[A-Za-z]", text) or other:
            return {
                "run": view["id"],
                "sku": sku,
                "text": "请从商品列表中选择要查询的商品，一次只问一款。",
                "role": "clarify",
                "via": "scope",
                "refs": [],
            }
        if re.fullmatch(
            r"(?:(?:为什么|为何|为啥)(?:没|没有|又|改|重新)?选(?:择)?了?(?:这款(?:商品)?|这个商品|这件商品|该商品|它)?|为什么(?:换了商品|要改选|没选上)|选品(?:发生了什么变化|为什么变了))[?。]?",
            text,
        ):
            text = "选品理由是什么？"
        try:
            review = self._review(view, key, catalog)
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            IndexError,
            RecursionError,
        ) as exc:
            raise ValueError(
                "无法核对已保存的方案。请检查归档和商品快照是否完整。"
            ) from exc
        local = view["mode"] == self.model.mode == "local-llm"
        # A typed quick-action label should run the very same query as the button.
        topic = re.sub(r"\s+", "", text).rstrip("。?!！？")
        text = {"可售库存": "现有库存有多少？", "单件利润": "单件利润是多少？",
                "选品理由": "选品理由是什么？", "可售量": "现有库存有多少？",
                "库存": "现有库存有多少？", "利润": "单件利润是多少？",
                "入选理由": "选品理由是什么？", "入选原因": "选品理由是什么？",
                "选品原因": "选品理由是什么？"}.get(topic, text)
        if re.fullmatch(r"(?:如果|假如|假设)?(?:订单量?|销量|活动数量|(?:活动)?限量|需求量?)翻倍(?:后)?[,，]?(?:库存|现货)?还?够(?:用)?吗?", topic):
            text = "订单翻倍库存够吗？" if "订单" in topic else "库存够用吗，数量翻倍后够吗？"
        decision = classify(text, self.router if local else None)
        if local and self.router is None and decision["via"] == "unavailable":
            try:
                self.router = Router(self.model)
                decision = classify(text, self.router)
            except (
                RuntimeError,
                ValueError,
                OSError,
                ImportError,
                IndexError,
                TypeError,
                AttributeError,
            ):
                self.router = None
        decision = when_unavailable(text, decision)
        result = answer(review, sku, text, decision)
        if decision["role"] == "clarify" and decision["via"] in (
            "unavailable",
            "error",
        ):
            result["text"] = "请一次只问一项，例如可售库存、单件利润或入选原因。"
        if decision["role"] == "plan":
            explain_change(review, sku, result)
        if decision["role"] == "clarify":
            result["text"] = result["text"].replace("请回到原会话", "请新建会话")
        return dict(
            result, run=review.run, sku=sku, role=decision["role"], via=decision["via"]
        )
