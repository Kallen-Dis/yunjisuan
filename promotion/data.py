from contextlib import contextmanager, suppress
from tempfile import TemporaryDirectory
from copy import deepcopy
from dataclasses import dataclass, replace
from hashlib import sha256
import json
import re
from pathlib import Path


FIXTURES = Path(__file__).with_name("fixtures")


@contextmanager
def staging_directory(parent):
    """A cleanup error after replacement cannot undo a committed write."""
    stage = TemporaryDirectory(dir=parent)
    try:
        yield stage.name
    finally:
        # Only cleanup is best effort. The write and replacement must propagate errors.
        with suppress(OSError):
            stage.cleanup()


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON 字段重复：{key}")
        result[key] = value
    return result


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique_fields)


def same_value(actual, expected):
    """JSON equality that does not equate true, 1 and 1.0."""
    if type(actual) is not type(expected):
        return False
    if isinstance(expected, dict):
        return actual.keys() == expected.keys() and all(same_value(actual[k], v) for k, v in expected.items())
    if isinstance(expected, list):
        return len(actual) == len(expected) and all(same_value(a, b) for a, b in zip(actual, expected))
    return actual == expected


def money(value):
    text = str(value).strip()
    if not re.fullmatch(r"\+?(?:[0-9]+(?:\.[0-9]{0,2})?|\.[0-9]{1,2})", text):
        raise ValueError("金额须为非负数，最多两位小数。")
    whole, _, fraction = text.lstrip("+").partition(".")
    whole = whole.lstrip("0") or "0"
    # At 2**46 yuan adjacent binary64 values are more than one cent apart.
    if len(whole) > 14 or int(whole) >= 2**46:
        raise ValueError("金额过大，无法精确显示到分。")
    return int(whole) * 100 + int(fraction.ljust(2, "0"))


def require_integer(name, value, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(f"{name} 须为不小于 {minimum} 的整数。")


@dataclass(frozen=True)
class Constraints:
    region: str
    quantity: int
    coupon: int
    min_margin: int

    def validate(self, regions):
        if self.region not in regions:
            raise ValueError(f"区域须为 {'、'.join(regions)}。")
        require_integer("活动件数", self.quantity, 1)
        require_integer("优惠券金额（分）", self.coupon)
        require_integer("最低利润（分）", self.min_margin)
        return self

    def update(self, changes, regions):
        unknown = changes.keys() - self.__dataclass_fields__.keys()
        if unknown:
            raise ValueError(f"未知条件字段：{', '.join(sorted(unknown))}")
        return replace(self, **changes).validate(regions)


class Catalog:
    def __init__(self, path=FIXTURES / "catalog.json"):
        self.path = Path(path)
        raw = self.path.read_bytes()
        self._digest = sha256(raw).digest()
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_fields)
        self.dataset = data["dataset"]
        self.rules = data["rules"]
        self.regions = self.rules["regions"]
        self.priority = self.rules["priority"]
        self.defaults = Constraints(**self.rules["defaults"]).validate(self.regions)
        self.products = {}
        self.stock = {}
        self.pointers = {"rules": "/rules"}
        for index, row in enumerate(data["products"]):
            sku = row["sku"]
            if sku in self.products:
                raise ValueError(f"商品重复：{sku}")
            for field in ("price", "cost", "fee"):
                require_integer(field, row[field], minimum=int(field == "price"))
            self.products[sku] = row
            self.pointers[f"product:{sku}"] = f"/products/{index}"
        if len(set(self.priority)) != len(self.priority) or set(self.priority) != set(self.products):
            raise ValueError("活动优先级须恰好覆盖所有商品。")
        for index, row in enumerate(data["stock"]):
            key = row["sku"], row["region"]
            if key in self.stock or key[0] not in self.products or key[1] not in self.regions:
                raise ValueError(f"库存记录重复或商品、区域无效：{key}")
            for field in ("on_hand", "reserved", "safety"):
                require_integer(field, row[field])
            self.stock[key] = row
            self.pointers[f"stock:{key[0]}:{key[1]}"] = f"/stock/{index}"

    def check_source(self):
        """A workspace may outlive the files from which it read its inventory."""
        try:
            current = sha256(self.path.read_bytes()).digest()
        except OSError as exc:
            raise ValueError("无法读取商品快照，已停止操作。请恢复原文件或重新加载工作台。") from exc
        if current != self._digest:
            raise ValueError("商品快照已变化，未采用旧库存或价格。请重新启动工作台并新建会话。")

    def validate_skus(self, skus):
        for sku in skus:
            if sku not in self.products:
                raise ValueError(f"未知商品：{sku}")
        return list(dict.fromkeys(skus))

    def source(self, trace, record_id, value):
        return trace.add(
            "evidence",
            {"source": self.path.name, "locator": record_id, "json_pointer": self.pointers.get(record_id),
             "snapshot": self.dataset, "value": deepcopy(value)},
            record_id=record_id,
        )
