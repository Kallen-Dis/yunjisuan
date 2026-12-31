"""Explicit limits on the actual allocation. Money is counted in cents."""

from dataclasses import dataclass
from decimal import Decimal
import re
import unicodedata

from .speech import cn


_NUMBER = r"(?:[一二两三四五六七八九十]|[0-9]{1,5})"
_PRODUCT = r"(?:商品|产品|款式|SKU)?([A-E])(?:款|商品|产品)?"
_FEWER = re.compile(
    rf"(?:供货|发货|销量|订单|货源|分配|本次供货|这批货|这批订单)?(?:不能|不许|不可|不得|不允许|不要|别|禁止)"
    rf"(?:再)?(?:只|仅仅?|光)(?:靠|依赖|依靠|指望|让|由|用|使用)({_NUMBER})个?(?:款|种)"
    r"(?:商品|产品)?(?:来|负责|来负责)?(?:供货|发货|供给|承担|分担|完成|参与|销售|出货)?"
    r"(?:全部|所有)?(?:订单|销量|供货|货量|任务)?")
_MONEY = r"([0-9]{1,10}(?:\.[0-9]{1,2})?|[一二两三四五六七八九十百千零]{1,9})(?:元|块钱|块)"
_LEFT = r"(?:至少|最少|不少于|不能少于|不低于|不得少于|不得低于)"
_SAVE = r"(?:剩下|剩余|剩|留出|保留|预留|留有|留|结余)"
_BUDGET = r"(?:券费|用券|发券|补贴)?预算"
_RESERVE = re.compile(
    rf"(?:{_BUDGET}(?:必须|需要|要)?(?:{_LEFT}{_SAVE}|{_SAVE}(?:金额)?{_LEFT}|(?:余额|余量){_LEFT}|(?:预留|保留|留出)){_MONEY}"
    rf"|(?:{_LEFT}{_SAVE}|{_SAVE}{_LEFT}|预留|保留|留出){_MONEY}(?:的)?{_BUDGET})")
_EXCLUDE = re.compile(
    rf"(?:不(?:再)?(?:使用|动用|选用|选|用|上架|安排)|不要(?:用|选|上架)|不得(?:用|选|使用)|排除|剔除|去掉)"
    rf"{_PRODUCT}|{_PRODUCT}(?:不参与|不参加|不上架|不入选|不供货|不得参与|禁止上架|不能参与|不能参加|不能上架|不要上架|不许上架|不得上架)(?:本次活动|活动)?", re.I)
_INCLUDE = re.compile(
    rf"{_PRODUCT}(?:不能缺席|不可缺席|必须(?:参加|上架|入选|参与|供货))|"
    rf"(?:必须|务必)(?:选用|选择|上架|包含|安排|选){_PRODUCT}", re.I)
_CAP = re.compile(
    rf"{_PRODUCT}(?:最多(?:只能)?(?:分配|分到|分|供货|供应|卖|销售)?|"
    rf"(?:分配量|分配|供货量|数量|供应量|件数)?(?:不超过|不能超过|至多|上限为?))([0-9]{{1,6}})件", re.I)
_EQUAL = re.compile(rf"({_NUMBER})(?:款|种)(?:商品|产品)?(?:必须|严格|要)?(?:平均分配|均分|平分|等分)")
_EXTRA = re.compile(r"(?:不要|别|禁止|不能|不许|不准|不)(?:使用|用|给|发放?|动用)(?:商品)?B的?(?:额外|追加)(?:优惠)?券", re.I)


def number(text):
    return int(text) if text.isdecimal() else "零一二三四五六七八九十".index(text.replace("两", "二"))


# Match a whole clause so that questions, lower bounds and approximations
# cannot be mistaken for a binding upper bound.
_ARRANGE = re.compile(
    rf"{_PRODUCT}(?:最多(?:只能)?(?:安排|分派|排)|(?:分配量|数量)?控制在)"
    r"([0-9]{1,6})件(以内|之内)?", re.I)
_SET_ASIDE = re.compile(rf"(?:券费|券费预算|预算){_LEFT}{_SAVE}{_MONEY}(?:备用|作为备用金)?")
_FULL_COUNT = re.compile(rf"(?:必须|务必|需要)(?:选满|上满)({_NUMBER})(?:款|种)(?:商品|产品)?")
_TAKE_PART = re.compile(rf"{_PRODUCT}(?:也得|也必须|一定要)(?:参加|参与|上架|供货)(?:本次活动|活动)?", re.I)


def _equivalent_limit(part):
    if m := _ARRANGE.fullmatch(part):
        if m[3] or "控制在" not in part:
            return f"{m[1]}最多{m[2]}件"
    if m := _SET_ASIDE.fullmatch(part):
        return f"预算至少剩{m[1]}元"
    if m := _FULL_COUNT.fullmatch(part):
        return f"只选{m[1]}款"
    if m := _TAKE_PART.fullmatch(part):
        return f"{m[1]}必须参加"
    return None


_UPPER = re.compile(
    rf"{_PRODUCT}(?:的)?(?:分配量|分配|供货量|数量|供应量|件数)?"
    r"(?:不得|不可|不许|不要|不准|不能|不应)超(?:过|出)?([0-9]{1,6})件", re.I)


def normalize(text, *, extended=False, bounds=False):
    """Translate complete directives before the legacy ranking parser runs."""
    text = re.sub(r"只?在不(?:使用|动用)(?:商品)?([A-E])的?前提下(?=争取|尽量|优先|追求|选择)",
                  r"排除商品\1,", text, flags=re.I)
    parts = re.split(r"([,。;!]|并且|而且|且|但是|但)", text)
    for i in range(0, len(parts), 2):
        part = re.sub(r"^(?:请|本次活动|这次活动|本次|这次|务必)+", "", parts[i])
        if bounds and (cap := _UPPER.fullmatch(part)):
            parts[i] = f"{cap[1]}最多{cap[2]}件"
        elif extended and (limit := _equivalent_limit(part)):
            parts[i] = limit
        elif m := _FEWER.fullmatch(part):
            parts[i] = f"至少选{number(m[1])+1}款"
        elif _EXTRA.fullmatch(part):
            parts[i] = "不发追加券"
        elif m := _EQUAL.fullmatch(part):
            parts[i] = f"{number(m[1])}款等量供货"
    return "".join(parts)


@dataclass(frozen=True)
class Limits:
    remaining: str
    reserve: int = 0
    caps: tuple = ()
    required: frozenset = frozenset()
    equal: int = 0

    def restrict(self, rows):
        if not self.caps:
            return rows
        result = dict(rows)
        for sku, cap in self.caps:
            if sku in result and result[sku]["free"] is not None:
                result[sku] = dict(result[sku], free=min(result[sku]["free"], cap))
        return result

    def warning(self, units, spend, budget):
        if self.reserve and budget is not None and spend is not None and budget - spend < self.reserve:
            return (f"要求至少保留 {self.reserve/100:.2f} 元预算，"
                    f"当前方案只剩 {(budget-spend)/100:.2f} 元。")
        if self.equal and len(units) != self.equal:
            return f"要求 {self.equal} 款等量供货，当前方案有 {len(units)} 款。"
        # Capacity probes check just cardinality and spend before enumerating SKUs.
        if not isinstance(units, dict):
            return None
        for sku, cap in self.caps:
            if units.get(sku, 0) > cap:
                return (f"要求排除商品 {sku}，该方案仍分配了 {units[sku]} 件。请改选其他方案或调整组合条件。" if not cap else
                        f"商品 {sku} 最多分配 {cap} 件，该方案分配了 {units[sku]} 件。")
        for sku in sorted(self.required):
            if not units.get(sku):
                return f"商品 {sku} 必须参与，该方案未给它分配件数。"
        if self.equal and len(set(units.values())) != 1:
            return f"要求 {self.equal} 款等量供货，该方案各款件数不同。"
        return None


def parse(text):
    """Only consume whole, executable clauses. Leave unknown terms for clarification."""
    text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text))
    clauses = re.split(r"([,。;!]|并且|而且|且|但是|但)", text)
    caps, required, reserve, equal = {}, set(), 0, 0
    for i in range(0, len(clauses), 2):
        part = re.sub(r"^(?:请|本次活动|这次活动|本次|这次|务必)+", "", clauses[i])
        if m := _RESERVE.fullmatch(part):
            amount = m[1] or m[2]
            if amount.isascii():
                reserve = max(reserve, int(Decimal(amount) * 100))
            else:
                amount = cn(amount)
                if amount is None:
                    continue
                reserve = max(reserve, amount * 100)
        elif m := _EXCLUDE.fullmatch(part):
            caps[(m[1] or m[2]).upper()] = 0
        elif m := _CAP.fullmatch(part):
            sku, count = m[1].upper(), int(m[2])
            caps[sku] = min(caps.get(sku, count), count)
        elif m := _INCLUDE.fullmatch(part):
            required.add((m[1] or m[2]).upper())
        elif m := re.fullmatch(r"([1-9][0-9]*)款等量供货", part):
            if equal and equal != int(m[1]):
                clauses[i] = "严格均分"
                continue
            equal = int(m[1])
        else:
            continue
        clauses[i] = ""
    remaining = ",".join(c for c in clauses[::2] if c) if caps or required or reserve or equal else text
    return Limits(remaining, reserve, tuple(sorted(caps.items())), frozenset(required), equal)
