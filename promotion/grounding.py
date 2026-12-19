"""Conservative checks for the Chinese claims used by the three agents."""
from decimal import Decimal
import re
import unicodedata

from .agents import verification_note


class UnverifiedSummary(ValueError):
    pass


def compact(text):
    text = unicodedata.normalize("NFKC", text).replace("−", "-")
    if re.search(r"\d\s+\d", text):
        return ""
    return re.sub(r"\s+", "", text).strip("。.!")


def check_stock(text, output):
    area = re.escape(output["region"])
    text = text.removeprefix("库存与履约助手").removeprefix("确认了")
    text = re.sub(rf"^(?:区域)?{area}(?:地区)?", "", text)
    text = re.sub(r"^(?:以下产品的可售数量|的库存情况|可售商品总量)?[:。]", "", text)
    for part in re.split("[,;、。]", text):
        match = re.fullmatch(r"([A-Z])(?:库存待核实|(?:可售|库存为?)?(\d+)件)", part)
        if not match or match[1] not in output["rows"]:
            return False
        count = int(match[2]) if match[2] else None
        if output["rows"][match[1]]["available"] != count:
            return False
    return True


def check_prices(text, output):
    text = text.removeprefix("优惠券打折后,")
    last = None
    for part in re.split("[,;。]", text):
        if part in ("达标", "不达标"):
            if last is None or last["eligible"] != (part == "达标"):
                return False
            last = None
            continue
        match = re.fullmatch(r"(优惠券|券额|最低(?:单件)?利润|([A-Z])(?:单件)?利润)为?([+-]?\d+(?:\.\d+)?)元", part)
        if not match:
            return False
        last = None
        if match[2]:
            last = output["rows"].get(match[2])
            if not last:
                return False
            expected = last["margin"]
        else:
            expected = output["min_margin" if match[1].startswith("最低") else "coupon"]
        if Decimal(match[3]) != Decimal(expected) / 100:
            return False
    return True


def check_plan(text, output):
    if output["status"] == "blocked":
        return bool(re.fullmatch(
            r"(?:当前|目前)?(?:(?:没有证据充分且满足全部条件的商品|无符合条件的商品)(?:,活动不可发布)?|活动不可发布)", text))
    parts = re.split("[,;。]", text)
    if not re.fullmatch(rf"(?:建议)?(?:选择|选用|选)?{re.escape(output['sku'])}", parts[0]):
        return False
    for part in parts[1:]:
        count = re.fullmatch(r"(?:活动)?限量(\d+)件", part)
        margin = re.fullmatch(r"(?:单件)?利润为?([+-]?\d+(?:\.\d+)?)元", part)
        if count and int(count[1]) == output["quantity"]:
            continue
        if margin and Decimal(margin[1]) == Decimal(output["margin"]) / 100:
            continue
        if part != "活动可发布":
            return False
    return True


def check_summary(summary, output):
    """Only accept supported phrasing. Unknown claims get the verified explanation."""
    text = compact(summary)
    if not text:
        return False
    if re.fullmatch(r"已(?:检查|核对)(?:当前|本轮)产物", text):
        return True  # Neutral acknowledgement with no business claim.
    if "resolutions" in output:
        if not output["resolutions"]:
            return False
        # A claimed quantity is not necessarily a verified quantity.
        role = "定价与利润" if output["resolutions"][0]["metric"] == "margin" else "库存与履约"
        text = text.removeprefix(role + "助手:")
        verified = {compact(verification_note(row)) for row in output["resolutions"]}
        return all(part in verified for part in text.split(";"))
    if "status" in output:
        return check_plan(text, output)
    if "region" in output:
        return check_stock(text, output)
    return check_prices(text, output)
