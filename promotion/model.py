from dataclasses import dataclass
from decimal import Decimal
import json
import os
import re
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .agents import verification_note
from .brief import yuan
from .data import unique_fields
from .grounding import (CitationMismatch, UnverifiedSummary, check_summary, fallback_note, compact, matches_stock_rows, matches_price_rows,
                        matches_resolutions,
                        missing_results, normal_width, uncited_results)

LOCAL_REPLY_LIMIT = 128


def response_text(reply):
    """Use the same completion contract for explanations, labels and stock counts."""
    choices = reply.get("choices") if isinstance(reply, dict) else None
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        raise UnverifiedSummary("模型须返回一条完整回答")
    choice = choices[0]
    message = choice.get("message")
    if (choice.get("finish_reason", "stop") != "stop" or not isinstance(message, dict)
            or message.get("role", "assistant") != "assistant"
            or any(message.get(key) for key in ("refusal", "tool_calls", "function_call"))
            or not isinstance(message.get("content"), str) or not message["content"].strip()):
        raise UnverifiedSummary("未收到完整的模型文本")
    return message["content"]


def amounts_and_counts(text):
    """Compare explicit amounts and counts, allowing 36 and 36.00 to match."""
    return {(Decimal(value), unit) for value, unit in
            re.findall(r"([+-]?\d+(?:\.\d+)?)\s*(元|件)", normal_width(text))}


def token_usage(usage, *, failed=False, reply_limit=None):
    """Missing or malformed token counts stay unknown, never estimated as zero."""
    counts = {}
    for source, target in (("prompt_tokens", "input_tokens"), ("completion_tokens", "output_tokens")):
        n = usage.get(source)
        counts[target] = n if type(n) is int and n >= (0 if failed else 1) else None
    if reply_limit is not None and (counts["output_tokens"] or 0) > reply_limit:
        counts["output_tokens"] = None
    if not failed and None in counts.values():
        counts["usage_incomplete"] = True
    return counts


def numbered(sku):
    return isinstance(sku, str) and bool(re.fullmatch(r"[A-Z][0-9]{5}", sku))


# With long SKUs the model tends to replace numeric identifiers with amounts.
# Keep each fact next to its evidence key and verify the binding on return.
KEYED_INSTRUCTION = (
    "请原样输出以下 JSON 对象，保留每一个编号和完整中文原句，不合并，不省略。"
    "保留所有商品编号中的字母和前导零。只输出 JSON。"
)


def resolution_instruction(checks):
    """Use separate wording for an assertion, a proposed limit and an unknown stock."""
    if any(numbered(row["sku"]) and row["metric"] == "margin" for row in checks):
        return KEYED_INSTRUCTION
    if len(checks) > 1 and all(row["metric"] == "stock" and row["status"] == "verified" for row in checks):
        # Summarisation can collapse several matching stocks into verdicts without counts.
        return "请原样输出以下 JSON 对象，保留每一个编号和完整中文原句，不合并，不省略。"
    if len(checks) != 1 or checks[0]["metric"] == "margin":
        return (
            "你是促销核查助手。按证据编号逐条简述核查结果，保留各项主张、核实值和结论。"
            "只输出一个 JSON 对象，键为原证据编号，值为对应的中文字符串。"
        )
    row = checks[0]
    if row["verified"] is None:
        return (
            "你是库存核查助手。库存未知，禁止补充任何库存数。请逐字复述输入中的商品、主张件数、"
            "缺少库存记录的结论和括号内的编号。只返回原格式 JSON 对象，不增删内容。"
        )
    if row["metric"] == "quantity":
        return (
            f"你是库存核查助手。请完整复述输入 JSON，字符串必须以“{row['sku']}建议限量”开头。"
            "保留商品字母、建议限量、实际可售件数及核验结论，只输出原格式 JSON，不增删内容。"
        )
    return (
        f"你是库存核查助手。请逐字复述核查记录，以商品字母{row['sku']}开头，保留主张件数、实际可售量和原结论，"
        "不得概括或省略。只返回原格式的 JSON 对象，键是原证据编号，值是完整中文原句。"
    )


def resolution_prompt(row, *, stock_review=False):
    """Keep the proposed and observed quantities distinct within a short reply."""
    sku, n, value = row["sku"], row["claimed"], row["verified"]
    if value is None:
        return verification_note(row).replace(" ", "")
    if row["metric"] == "margin":
        fact = f"{sku}主张利润{yuan(n)}，实际利润{yuan(value)}"
    else:
        label = "建议限量" if row["metric"] == "quantity" else "主张可售量"
        fact = f"{sku}{label}{n}件，实际可售{value}件"
    verdict = "主张不成立" if row["status"] == "rejected" else (
        "库存足够" if row["metric"] == "quantity" else "主张成立")
    # A negation dropped by the local model reverses the decision.
    if stock_review and row["metric"] == "stock" and row["status"] == "rejected":
        verdict = "拒绝该主张"
    return f"{fact}，{verdict}"


@dataclass(frozen=True)
class Model:
    # Opt-in for the five-item stock experiment. Archived requests keep their original shape.
    separate_area = False
    keyed_prices = False
    numbered_price_instruction = KEYED_INSTRUCTION
    single_margin_instruction = None
    url: str = ""
    name: str = ""
    key: str = ""

    @classmethod
    def from_env(cls, offline=False, local_model=None):
        if offline:
            if local_model:
                raise ValueError("--offline 与 --local-model 不能同时使用。")
            return cls()
        if local_model:
            from .local_model import LocalModel
            model = LocalModel(local_model)
            model.single_margin_instruction = model.session_margin_instruction
            return model
        url = os.getenv("PROMO_MODEL_URL", "").strip()
        name = os.getenv("PROMO_MODEL_NAME", "").strip()
        if bool(url) != bool(name):
            raise ValueError("请同时配置 PROMO_MODEL_URL 和 PROMO_MODEL_NAME，或使用 --offline。")
        endpoint = urlsplit(url)
        if url and (endpoint.scheme not in {"http", "https"} or not endpoint.hostname):
            raise ValueError("PROMO_MODEL_URL 须为完整的 HTTP 或 HTTPS 请求地址。")
        return cls(url, name, os.getenv("PROMO_MODEL_API_KEY", ""))

    @property
    def mode(self):
        return "llm" if self.url else "offline"

    def describe(self, trace, role, facts, fallback, refs, *, output=None):
        if self.mode == "offline":
            return {"text": fallback, "evidence_ids": [], "origin": "offline"}
        payload = {
            "model": self.name,
            "temperature": 0,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        f"你是电商促销群聊中的{role}助手。用中文简短复述 verified_summary 的核验结论。"
                        "准确保留其中的单位与待核实状态，不添加或更改金额、件数、商品和通过结论。"
                        "只输出 JSON，用一句话说明，并引用给定的证据编号。"
                        f'格式示例 {{ "summary": "核验结论", "evidence_ids": ["{refs[0]}"] }}。'
                    ),
                },
                {"role": "user", "content": json.dumps(facts, ensure_ascii=False)},
            ],
        }
        selection = (output or {}).get("judgments", {}).get("selection")
        allowed = refs
        context = {}
        checks = (output or {}).get("resolutions", [])
        margin_fields = None
        rows = (output or {}).get("rows", {})
        local_price = (self.mode == "local-llm" and len(rows) == 1
                       and "coupon" in output and len(next(iter(rows))) == 1)
        batch = 1 < len(rows) <= 5 and any(map(numbered, rows))
        separate = (self.separate_area and self.mode == "local-llm" and len(rows) == 5
                    and set(rows) == set("ABCDE") and "region" in output)
        keyed_plan = selection and selection in refs and numbered(output.get("sku"))
        if checks:
            context["per_resolution"] = True
            if self.mode == "local-llm" and len(checks) >= 3:
                # A five-product JSON reply can exceed the default 128 tokens.
                # Keep one call per dispatch and leave short/control trials unchanged.
                payload["max_tokens"] = context["reply_limit"] = min(384, 48 * len(checks))
            # Stock-only recounts have their own wording. Keep mixed claims
            # and the original control experiment reproducible.
            stock_review = (self.mode == "local-llm" and self.separate_area
                            and all(row["metric"] == "stock" for row in checks))
            # Free text can drop the SKU or reverse a profit comparison.
            row = checks[0]
            if (self.single_margin_instruction and len(checks) == 1 and row["metric"] == "margin"
                    and row["verified"] is not None and not numbered(row["sku"])):
                margin_fields = {row["id"]: {
                    "商品": row["sku"], "主张利润": f"{row['claimed'] / 100:.2f}元",
                    "实际利润": f"{row['verified'] / 100:.2f}元",
                    "结论": "主张成立" if row["status"] == "verified" else "主张不成立",
                }}
                payload["messages"][0]["content"] = self.single_margin_instruction
                payload["messages"][1]["content"] = json.dumps(margin_fields, ensure_ascii=False, separators=(",", ":"))
            else:
                payload["messages"][0]["content"] = resolution_instruction(checks)
                payload["messages"][1]["content"] = json.dumps(
                    {row["id"]: resolution_prompt(row, stock_review=stock_review) for row in checks}, ensure_ascii=False)
        elif keyed_plan:
            allowed = [selection]
            context["summary_ref"] = selection
            by_id = {selection: f"选择{output['sku']}，活动限量{output['quantity']}件，单件利润{yuan(output['margin'])}"}
            payload["messages"][0]["content"] = KEYED_INSTRUCTION
            payload["messages"][1]["content"] = json.dumps(by_id, ensure_ascii=False)
        elif separate:
            # Keep the region out of the first SKU's text; each fact ID owns one result.
            context["numbered_stock"] = True
            by_id = {}
            for sku, row in rows.items():
                qty = row["available"]
                by_id[row["fact_id"]] = sku + ("库存待核实" if qty is None else f"可售{qty}件")
            payload["messages"][0]["content"] = "请逐字复制以下 JSON 对象，不改变键和值。只输出原始 JSON，不要解释，不要翻译。"
            payload["messages"][1]["content"] = json.dumps(
                {"地区": output["region"], **by_id}, ensure_ascii=False, separators=(",", ":"))
        elif batch and "region" in output:
            context["numbered_stock"] = True
            by_id = {}
            for sku, row in rows.items():
                area = "" if by_id else output["region"] + "，"
                value = "库存待核实" if row["available"] is None else f'可售{row["available"]}件'
                by_id[row["fact_id"]] = area + sku + value
            payload["messages"][0]["content"] = (
                "请逐字复制这个 JSON 对象，所有键和值都按原文保留。每条库存记录必须保留商品编号，"
                "包括库存待核实的商品也不能省略编号。仅返回 JSON。"
            )
            payload["messages"][1]["content"] = json.dumps(by_id, ensure_ascii=False)
        elif selection and selection in refs:
            # The selection links both upstream artifacts, constraints and corrections.
            # Keep the full provenance in the trace, send only the relevant ID.
            allowed = [selection]
            context = {"summary_ref": selection}
            payload["messages"][0]["content"] = (
                "你是电商促销群聊中的活动策划助手。请输出一个 JSON 对象，只含 summary 和 evidence_ids 两个字段。"
                "summary 用一句中文复述 verified_summary，保留商品、限量、单件利润或不可发布的结论，不能新增事实。"
                "evidence_ids 是数组，只引用给定的选品判断编号。"
            )
            payload["messages"][1]["content"] = json.dumps(dict(facts, evidence_ids=allowed), ensure_ascii=False)
        elif output and "region" in output and len(output.get("rows", {})) == 1:
            # Keep the SKU with its value even when there is just one result.
            sku, row = next(iter(output["rows"].items()))
            value = "库存待核实" if row["available"] is None else f'可售{row["available"]}件'
            by_id = {row["fact_id"]: f'{output["region"]}，{sku}{value}'}
            context["per_stock"] = True
            payload["messages"][0]["content"] = (
                "你是库存助手。按证据编号报告库存，保留地区、商品字母、件数或待核实状态。"
                "只返回一个 JSON 对象，键是原证据编号，值为完整中文字符串。"
            )
            payload["messages"][1]["content"] = json.dumps(by_id, ensure_ascii=False)
        elif len(rows) == 1 and len(next(iter(rows))) == 1 and not local_price:
            # Local pricing uses the keyed row below even for one product. A
            # free reply may restate only the coupon and omit the result.
            payload["messages"][0]["content"] = (
                "你是促销助手。请用一句中文完整复述 verified_summary 的内容，保留商品编号、单位、数字及结论。"
                "只返回 JSON 对象，summary 字段为中文字符串，evidence_ids 是给定的编号数组。"
            )
        elif output and "rows" in output and "coupon" in output:
            prices = output["rows"]
            keyed = (self.keyed_prices and self.mode == "local-llm" and set(prices) == set("ABCDE"))
            if keyed or batch or len(prices) == 1 or any(row["margin"] % 100 for row in prices.values()):
                # A free-form summary often drops the cents or reports verdicts alone.
                context["per_price"] = True
                by_id = {row["fact_id"]: f"{sku}利润{yuan(row['margin'])}，" + ("达标" if row["eligible"] else "不达标")
                         for sku, row in prices.items()}
                payload["messages"][0]["content"] = (
                    "你是促销定价助手。按证据编号逐条复述各商品的利润和达标结论，保留商品编号、金额、正负号和单位。"
                    "只输出一个 JSON 对象，键为原证据编号，值为对应的中文字符串。"
                )
                if keyed:
                    payload["messages"][0]["content"] = "请逐字复制以下 JSON 对象，不改变键和值。只输出原始 JSON，不要解释，不要翻译。"
                elif local_price:
                    # Keep the verdict in a separate field. In free text, small
                    # models sometimes stop after the amount or lose its sign.
                    sku, row = next(iter(prices.items()))
                    by_id = {row["fact_id"]: {
                        "商品": sku, "单件利润": f"{row['margin'] / 100:.2f}元",
                        "结论": "达标" if row["eligible"] else "不达标",
                    }}
                    payload["messages"][0]["content"] = self.numbered_price_instruction
                elif batch:
                    payload["messages"][0]["content"] = self.numbered_price_instruction
                elif len(prices) == 1:
                    payload["messages"][0]["content"] = (
                        "请原样输出以下 JSON 对象，保留原编号和完整中文原句，不增删任何内容。"
                        "每个值必须保留商品编号、利润金额和达标或不达标结论。只输出 JSON。"
                    )
                # On mixed zero/negative batches a compact prompt can elicit
                # product letters alone. Keep the full amounts and verdicts.
                margins = [row["margin"] for row in prices.values()]
                spaced = keyed and 0 in margins and min(margins) < 0
                payload["messages"][1]["content"] = json.dumps(
                    by_id, ensure_ascii=False,
                    separators=(",", ":") if (keyed or local_price) and not spaced else None)
            else:
                rows = "；".join(f"{sku}单件利润{yuan(row['margin'])}，" + ("达标" if row["eligible"] else "不达标")
                                for sku, row in prices.items())
                payload["messages"][0]["content"] = (
                    "你是促销定价助手。把 verified_summary 的每件商品、单件利润和达标结果写成一行中文字符串，"
                    "各商品用分号隔开。保留全部商品及原数值，不要列表。只返回 JSON 对象，summary 是字符串，"
                    "evidence_ids 是原编号数组。"
                )
                payload["messages"][1]["content"] = json.dumps(dict(facts, verified_summary=rows), ensure_ascii=False)
        limit = payload.get("max_tokens", LOCAL_REPLY_LIMIT) if self.mode == "local-llm" else None
        usage = {}
        try:
            result = self.request(payload)
            if not isinstance(result, dict):
                raise ValueError("响应必须是 JSON 对象")
            usage = result.get("usage") or {}
            if not isinstance(usage, dict):
                usage = {}
            content = response_text(result).strip()
            if content.startswith(chr(96) * 3) and content.endswith(chr(96) * 3):
                header, _, body = content.partition("\n")
                if header.strip().lower() not in (chr(96) * 3, chr(96) * 3 + "json"):
                    raise UnverifiedSummary("模型说明包含额外文字")
                content = body[:-3].strip()
            reply = json.loads(content, object_pairs_hook=unique_fields)
            if separate:
                if reply != {"地区": output["region"], **by_id}:
                    raise UnverifiedSummary("库存地区或逐项内容与原始依据不一致")
                area = reply.pop("地区")
                first = next(iter(by_id))
                reply[first] = area + "，" + reply[first]
            if (keyed_plan or context.get("numbered_stock") or context.get("per_resolution")
                    or context.get("per_price") or context.get("per_stock")):
                citations = [row["id"] for row in checks] if checks else list(by_id)
                if not isinstance(reply, dict) or set(reply) != set(citations):
                    raise UnverifiedSummary("核查编号缺失或多余")
                if context.get("per_price") and (keyed or local_price) and reply != by_id:
                    raise UnverifiedSummary("逐商品定价说明与对应证据不符")
                parts = [reply[ref] for ref in citations]
                if margin_fields:
                    if reply != margin_fields:
                        raise UnverifiedSummary("主张、核实利润或对应结论不符")
                    item = parts[0]
                    parts = [f"{item['商品']} 主张利润 {item['主张利润']}，实际利润 {item['实际利润']}，{item['结论']}"]
                if local_price and context.get("per_price"):
                    item = parts[0]
                    parts = [f"{item['商品']} 单件利润 {item['单件利润']}，{item['结论']}"]
                if context.get("numbered_stock"):
                    valid = matches_stock_rows(parts, output)
                elif keyed_plan:
                    valid = all(isinstance(reply[k], str) and compact(reply[k]) == compact(by_id[k]) for k in citations)
                elif context.get("per_stock"):
                    valid = (isinstance(parts[0], str) and output["region"] in parts[0]
                             and check_summary(parts[0], output) and not missing_results(parts[0], output))
                elif checks:
                    valid = matches_resolutions(parts, checks)
                else:
                    valid = matches_price_rows(parts, output)
                if not valid:
                    raise UnverifiedSummary("核查编号与对应说明不符")
                summary = "；".join(part.strip().rstrip("。.!") for part in parts)
            else:
                if not isinstance(reply, dict) or set(reply) != {"summary", "evidence_ids"}:
                    raise UnverifiedSummary("模型说明字段缺失或多余")
                summary, citations = reply["summary"], reply["evidence_ids"]
            if (not isinstance(summary, str) or not summary.strip().strip(" .。…！!") or len(summary) > 300
                or summary.strip().rstrip("。.!！") in {"核验结论", "摘要", "核验结果", "summary", "verified_summary"}
                or not isinstance(citations, list) or not citations
                or any(not isinstance(ref, str) or ref not in allowed for ref in citations)
                or len(citations) != len(set(citations))):
                raise ValueError("模型结论结构或证据引用无效")
            # A short pending fallback omits the proposed number. Only the original
            # claim may supply it, after checking each ID and its missing-data verdict.
            source = "；".join(resolution_prompt(row) for row in checks) if checks else fallback
            if not amounts_and_counts(summary) <= amounts_and_counts(source):
                raise ValueError("模型添加了未经核验的金额或件数")
            if output is not None and not check_summary(summary, output, history=trace.records):
                raise UnverifiedSummary("模型说明与当前回合的已核实事实不匹配")
            if output:
                missing = uncited_results(summary, output, citations)
                if missing:
                    context["citation_error"] = dict(summary=summary, supplied=citations, missing=missing)
                    raise CitationMismatch("发言未引用对应的核查依据")
                context["missing_results"] = missing_results(summary, output)
        except (URLError, OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, RuntimeError) as exc:
            failure = {**context, "role": role, "model": self.name, "status": "failed",
                       "error": type(exc).__name__, **token_usage(usage, failed=True, reply_limit=limit)}
            trace.add("model_call", failure, refs)
            return {"text": fallback_note(fallback, failure),
                    "evidence_ids": [], "origin": "fallback"}
        trace.add("model_call", {**context, "role": role, "model": self.name, "status": "ok", "checked_summary": output is not None,
                                 **token_usage(usage, reply_limit=limit)}, refs)
        return {"text": summary.strip(), "evidence_ids": list(dict.fromkeys(citations)), "origin": "llm"}

    def request(self, payload):
        headers = {"Content-Type": "application/json"}
        if self.key:
            headers["Authorization"] = f"Bearer {self.key}"
        request = Request(self.url, json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers)
        with urlopen(request, timeout=30) as response:
            return json.load(response, object_pairs_hook=unique_fields)
