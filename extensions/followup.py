"""Audited question handling, using the same scope checks for both controls."""

import re

from promotion.brief import yuan

from .semantic import TOPIC, clean, route

# A single query must concern this SKU and the current snapshot. Some cross-topic
# phrases are otherwise mistakenly taken as ordinary unit economics questions.
OUTSIDE = re.compile(
    r"华中|东北|西南|西北|全国|别的仓|其他仓|跨仓|运送|快递|开票|包裹|斤|重量|多重|体积|"
    r"货到付|款式|实拍|评论|打分|评分|尺码|尺寸|大小|型号|采购|进货|入库|补货|发货时间|"
    r"拆单|拆成|拆开|分单|合单|分批|分开送|分几|送几|送货|几次送|发几次|多久发|到达|自提|代收|签收|发往|寄到|寄出|寄送|寄几|"
    r"礼物|送礼|礼品|送给|送顾客|送人|赠品|自用|自购|送朋友|送客户|适合谁|推荐给|买来|送家人|性价比|搭配|适用|适配|相容|单据|小票|凭证|快递单|物流单|面单|"
    r"负责|谁来|谁在|权限|联系方式|邮费|邮资|路费|快递费|另一件|另一款|别款|别家|对比价|规格|总金额|总价|合起来|一共花|几种|几款|几类|种类|"
    r"税|佣金|汇率|成本价能|退换|保价|折旧|真假|优惠期|有效期|货源|"
    r"上次|历史|下次|之前|以前|上个月|上季度|上个|去年|以往|后天|前天|下季度|未来|"
    r"发货地|送到|周[一二三四五六日]|合计|总额|总利润|利润率|毛利率|平均|"
    r"改券|改价|加价到|改库存|帮我改|替我|帮我把|改下|换到|改一下|调整到|调整为|设为|调为|提高到|降到|追加到|变成|"
    r"变为|再发券|帮我发|下架|撤销|锁单|清空|跳过|覆盖|强制|打几折|优惠活动时间|"
    r"[零两二三四五六七八九十百千万]+[元块折件单]|[一二三四五六七八九十百]+百|"
    r"其他商品|另外一款|哪家|哪个仓|几号仓|发货速度|卖了|卖出去了|周转|多久|何时|"
    r"到期|改动|开售|能送|材质|过期|竞品|与其|颜色|好评|销量|预售|能退|能换货"
)
CUES = {
    "stock": r"可发|可供|余货|剩余量|供货|能发|够发|会缺|卖空|卖光|发几|接几|够卖|货够|发完|发出|出货|还有货|能卖|供得上|足够|存量|缺口|余量|够用|备齐|还有多少货|还剩|缺几|差几|几件|多少件|几单|几笔|有货|多接|手头|多卖|多供|余下|多发",
    "price": r"保本|少付|多付|少花|开销|净收入|售价|让价|卖价|报价|标价|单价|减价|降多少|降几|少收|降点|下调|便宜|每件收益|收入|净得|净剩|净挣|落袋|挣|倒贴|钱|块|元|花费|掏|支出|付款|回本|到手|折后|减免|买单|实收|赚头|赔本",
    "plan": r"挑|选|优先|名单|主打|候选|采用|合格|能上|入场|入围|合适|排除|资格|准入|不符合|未通过|过关|过了|过没过|适合|过审|主角|过线|入榜|没过|上场|被刷|通过|达标|门槛|条件|要求|能用|可行|能办|办得|最终|关卡|卡住|卡在|决定|敲定|定下来|定下|定了|用它|用这款|参加|排在|顺位|哪款|哪一款",
}
CROSS = re.compile(
    r"库存|现货|可售|备货|缺货|余货|锁定|仓库|断货|存货|还能发|够发|发几件|能发多少|几件货|多少货|几单"
)
MONEY = re.compile(
    r"价格|券|利润|钱|赚|毛利|赔|让利|便宜|亏|折扣|元|成本|补贴|几块|实付|售价|降价|卖价"
)
SELECT = re.compile(
    r"选中|入选|落选|主推|淘汰|为什么选|为何选|推荐|没选|不选|优先|上架|上线|发布|过审"
)


# The catalog has no city or branch-level stock. A place name cannot be
# silently interpreted as the region currently selected in the archive.
LOCALITY = re.compile(
    r"北京|上海|天津|重庆|香港|澳门|台湾|黑龙江|吉林|辽宁|内蒙古|河北|山西|陕西|"
    r"山东|河南|江苏|浙江|安徽|福建|江西|湖北|湖南|广东|广西|海南|四川|贵州|云南|"
    r"西藏|甘肃|青海|宁夏|新疆|深圳|广州|南京|杭州|苏州|成都|武汉|西安|郑州|"
    r"长沙|合肥|厦门|青岛|宁波|东莞|佛山|无锡|济南|大连|福州|省内|省外|外地|"
    r"分仓|本地仓|总仓|前置仓|单仓|哪个仓|哪座仓|哪个城市|哪里有货|本市|海外|国外|"
    r"[省县市区](?:的|有|还有|还剩|目前|现在|仓|库存|可售|现货|价格|利润)"
)


# The evidence is a regional snapshot. A named destination, an unknown
# qualifier before a quantity, or a trailing place can change its scope.
NEUTRAL = (
    r"(?:这款商品|这个商品|该商品|这批货|这款|这件|商品|这个|该款|产品|这次|本次|此次|这批|本批|"
    r"当前|现在|目前|实际|这里|这边|我们|咱们|手头|手里|手边|活动期间|活动地区|活动|促销|地区|区域|范围|每一件|每件|一件|单件|单个|每一个|每个|"
    r"现有|在库|在手|每卖一件|用?券后|扣除成本后|优惠后|打折后|按单件算|按目前价格|"
    r"库存|现货|剩余|可用|可卖|可供|可售量?|锁定|预留|安全|仓库里?|仓里|库里|的)"
)


def scope_tail(q):
    subject = r"(?:我想问一下|请帮我看看|帮忙看下|麻烦问下|想了解一下|能告诉我|可以告诉我|麻烦查一下|请问|麻烦|查一下|帮我查一下|帮我查|我想问|问一下|请查|看看|想问)?"
    # Remove known descriptors only from the front. Never remove a word
    # from the middle of an unrecognised locality.
    tail = re.sub("^" + subject, "", q)
    while (token := re.match(NEUTRAL, tail)):
        tail = tail[token.end():]
    return tail


def narrower_scope(q, tail):
    if re.search(r"发到|送至|寄往|调往|发往|发去|配送到|运到|运往|销往|发至|配送至", q):
        return True
    if re.match(
        r"^(?:在)?[一-鿿]{2,10}?(?:那边|当地|这边|的)?(?:现在|目前|当前)?"
        r"(?:还?有|还?剩下?|还?可以(?:发|卖|接|供))(?:多少|几)(?:件|单|货|笔)", tail
    ) and not re.match(r"扣|预留|锁定|卖完|卖出|发完|发走|出完|订单|实打实|之后|以后", tail):
        return True
    if re.match(r"^[一-鿿]{2,9}?(?:那边|当地)?的(?:每件|单件|每单)?(?:利润|毛利|价格|售价|单价|券后价)", tail):
        return True
    if re.search(r"库存|现货|可售|多少件|几件|利润|单价|售价|毛利|价格", q):
        for m in re.finditer(r"(?<!现)(?<!正)在(?!库|手)|按|限于|仅看|只看|[,;。!?]限", q):
            rest = q[m.end():]
            if re.match(r"[一-鿿]{2,9}?(?:算|有|剩|还|是|的|能|够|那边|呢|库存|现货|可售|利润|多少|几|[?。!]|$)", rest):
                if not re.match(NEUTRAL + r"|门槛|标准|红线|目标|最低|要求|照|每件|单件|件数|原价|券后|价格|利润|售价|成本|折后|多少|什么|哪里|多少件",rest):
                    return True
        end = re.search(r"[,;。!?]\s*(?:那|在)?([一-鿿]{2,9}?)(?:那边|当地)?呢[?。!]*$",q)
        if end and not re.fullmatch(NEUTRAL + r"+|够用|剩下|还剩多少|剩多少|多少件|有多少|还有多少|还能卖多少",end[1]):
            return True
    return False


def question_scope(text):
    # A reference to the current promotion is context, not a request
    # to choose a product. Retain named regions for the scope guard.
    q = clean(text)
    q = re.sub(r"^(这次|本次|此次)促销", r"\1活动", q)
    return re.sub(r"^(?:当前|本次|这次)?活动地区", "当前活动", q)


def gate(text):
    q = question_scope(text)
    if not q or len(clean(text)) > 90:
        return "请简短输入一个问题。"
    if re.search(
        r"(?:一共|合计|总共|全部|总计|整批|整单|全场|整场|整个活动|所有订单|累计|本批|这批|每批|卖完|售完).{0,8}(?:赚|利润|毛利|收益|收入|卖多少钱)|"
        r"(?:赚|利润|毛利|收入|收益).{0,5}(?:一共|总共|总计|整单|整批|全场|所有订单)|总(?:毛利|收益|收入)|(?:库存|可售量|现货)(?:如果|要是)?翻倍|"
        r"(?:释放|解锁|解冻).{0,6}(?:锁定|库存)|锁定.{0,6}(?:释放|解锁|解冻)",
        q,
    ):
        return (
            "只能按当前库存和单件价格核算，无法推断整批实际收益或假设库存变化后的结果。"
        )
    if OUTSIDE.search(q) or re.search(
        r"[0-9A-Za-z]|华东|华北|华南|地区|切换|改为|改成|调整为|提交|设置|取消|确认|指令",
        q,
    ):
        return "这里只核对当前方案的单款商品。更改条件请回到原会话，其他信息需另查。"
    if LOCALITY.search(q) or re.search(r"仓(?!库|里|内|中|储)|(?<=[一-鿿])仓库存", q):
        return "归档只能按当前活动地区核对，不能查询指定城市或单独仓库。"
    if sum(bool(p.search(q)) for p in (CROSS, MONEY, SELECT)) > 1:
        return "请把库存、定价和选品分开提问，每次只核对一项。"
    tail = scope_tail(q)
    if narrower_scope(q, tail):
        return "只能按当前活动地区汇总核对，无法按地点拆分或判断配送范围。"
    # Guard an unrecognised place preceding a stock query without relying
    # solely on a city list. Keep deictic and inventory qualifiers intact.
    prefix = re.match(
        r"^(?:(?:如果|假如|假设)?在)?([一-鿿]{2,7}?)"
        r"(?:那边|这边|当地)?(?:目前|现在)?(?:还剩多少|还有多少|还有没有|有没有|还有|的|有多少)?"
        r"(?:库存|现货|可售量|可售库存|仓库|存货|备货|有货|(?:还|最多)?能(?:卖|发|接|供)|"
        r"还剩多少件|的货还有多少|可卖几件|可发几件)",
        tail,
    )
    # An action or quantity before the noun is ordinary activity language.
    if (
        prefix
        and not re.search(
            r"扣|拿掉|不碰|预留|安全|锁定|发完|卖完|做完|发走|多单|几单|订单|手头的货|实打实|明天|昨天|下周|上周",
            prefix[1],
        )
        and not re.fullmatch(
            r"(?:现在|当前|这里|目前|我们|咱们|本次|这次|此次|活动|商品|这款|该款|这个|这批|本批|这件|这个商品|"
            r"这款商品|该商品|这个产品|产品|实际|可用|剩余|剩下|安全|可售|预留|锁定|可卖|现有|仓库|仓里|库里|手里|手头|"
            r"为什么|为何|想问|我想问|请查|查一下|查查|帮我查(?:一下)?|看看|仓库里|这批货|卖完|发完|以后|之后|后|获知|"
            r"最多|能保证多少单|货还|的货|还有没有|还有没|还有|还剩|有多少|有没有|还?有几件|查看|查询|多少|请问|查下|这边|那边|扣掉|扣除|扣过|不动|排除|的)+",
            prefix[1],
        )
    ):
        return "无法确认所指的库存范围，请只查询当前活动地区的汇总数据。"
    return ""


def cues(q):
    return {k for k, r in CUES.items() if re.search(r, q)}


# Explicit units and operations constrain the answer type even in a sentence
# about an activity. Do not treat a generic mention of a sale as a selection.
SPECIFIC = {
    "stock": r"没货|无货|库里|在库|仓里|手里的货|发走|余货|余量|余下多少件|还剩几件|剩多少件|供得上|有货吗|备够",
    "price": r"结账|买家.{0,5}掏|花多少|收银|让多少利|多少钱|几块钱|付多少|保本|回本|几元|多少元|到手要|要花|支付",
}


def explicit(q):
    hit = [k for k, r in SPECIFIC.items() if re.search(r, q)]
    if not hit:
        if re.search(
            "首选|优先级|是否入围|顺位|是否合格|要求.*达标|符合.*要求|入选理由|满足.*条件",
            q,
        ):
            return "clarify" if CROSS.search(q) or MONEY.search(q) else "plan"
        return None
    if (
        len(hit) > 1
        or SELECT.search(q)
        or (hit[0] == "stock" and MONEY.search(q))
        or (hit[0] == "price" and CROSS.search(q))
    ):
        return "clarify"
    return hit[0]


def control(q):
    q = clean(q)
    if gate(q):
        return "clarify"
    base = route(q, None)
    if base["via"] != "rule" or base["role"] != "clarify":
        typed = explicit(q)
        if typed:
            return typed
    if base["via"] == "rule":
        return base["role"]
    hit = cues(q)
    if not hit:
        hit = {k for k, r in TOPIC.items() if re.search(r, q)}
    return next(iter(hit)) if len(hit) == 1 else "clarify"


def classify(text, router):
    q = question_scope(text)
    reason = gate(text)
    if reason:
        return {"role": "clarify", "via": "scope", "reason": reason}
    typed = explicit(q)
    if typed:
        base = route(q, None)
        if base["via"] != "rule" or base["role"] != "clarify":
            return {"role": typed, "via": "rule"}
    d = route(q, router)
    if d["via"] != "qwen":
        return d
    scores = d["scores"]
    label = d["label"]
    top, other = sorted(scores.values(), reverse=True)[:2]
    hit = cues(q)
    if label not in CUES or scores[label] != top or top == other:
        d["role"] = "clarify"
    elif (
        label in hit
        and top >= 0.25
        and top - other >= 0.015
        and top - scores["clarify"] >= 0.08
    ) or (
        not hit
        and top >= 0.40
        and top - other >= 0.17
        and top - scores["clarify"] >= 0.21
    ):
        d["role"] = label
    elif hit and label not in hit:
        d["role"] = "clarify"
    return d


def when_unavailable(q, decision):
    """Keep explicit business questions usable without model weights.

    Do not resolve uncertainty from the model, or treat a generic verb, lone
    unit or single-character topic match as a sufficient business intent.
    """
    if decision["via"] not in {"unavailable", "error"}:
        return decision
    q = clean(q)
    hit = cues(q)
    if len(hit) != 1:
        return decision
    role = next(iter(hit))
    generic = {
        "下调",
        "决定",
        "最终",
        "合适",
        "要求",
        "条件",
        "能用",
        "通过",
        "适合",
        "足够",
        "可行",
        "余下",
        "余量",
        "手头",
        "还剩",
        "到手",
        "几笔",
        "过了",
        "够用",
        "够发",
        "合格",
        "能上",
    }
    if any(len(word) > 1 and word not in generic for word in re.findall(CUES[role], q)):
        return {"role": role, "via": "local-rule"}
    return decision


def _add_checks(a, view, sku, role, row):
    # Only the final planner's references survive changes to region or coupon.
    correction = view.result["judgments"].get("correction")
    if not correction:
        return
    pricing = role == "price"
    metrics = ("margin",) if pricing else ("stock", "quantity")
    value = row["margin" if pricing else "available"]
    label = "利润" if pricing else "库存"
    for ref in view.records[correction]["refs"]:
        item = view.records[ref]["data"]
        if item["sku"] != sku or item["metric"] not in metrics:
            continue
        if item["verified"] != value:
            raise ValueError(f"纠偏结果与{label}快照不一致。")
        name = {"margin": "单件利润", "stock": "可售", "quantity": "建议限量"}[
            item["metric"]
        ]
        claimed = yuan(item["claimed"]) if pricing else f"{item['claimed']}件"
        status = {
            "verified": "与核算金额一致" if pricing else "通过库存核验",
            "rejected": "与核算金额不符" if pricing else "未通过库存核验",
            "pending": f"{label}待核实",
        }[item["status"]]
        a["text"] += f"原消息中的「{name}{claimed}」{status}。"
        a["refs"].extend([correction, ref, item["proof"], item["event"]])
        if item["metric"] == "quantity" and item["status"] == "verified":
            reviews = view.result.get("limit_reviews", [])
            adoption = next((r for r in reviews if r["resolution"] == ref), None)
            if not adoption:
                raise ValueError("缺少策划对限量建议的处理记录。")
            a["text"] += {
                "different_limit": f"建议与正式限量{view.c.quantity}件不同，未采用。",
                "price_blocked": "定价不达标，未采用该建议。",
                "lower_priority": "另一款商品优先级更高，未采用该建议。",
                "matches_plan": "建议与已选商品和正式限量一致。",
            }[adoption["status"]]
            a["refs"].append(
                view.records[view.ids["pricing"]]["data"]["output"]["rows"][sku][
                    "fact_id"
                ]
            )
    a["refs"] = list(dict.fromkeys(a["refs"]))


def answer(view, sku, q, decision):
    role = decision["role"]
    a = view.answer(sku, role)
    if role == "clarify":
        if decision.get("reason"):
            a["text"] = decision["reason"]
        if decision["via"] in ("unavailable", "error"):
            a["text"] = (
                "本地模型不可用，请用明确的关键词提问，例如库存、利润或入选理由。"
            )
        return a
    row = view.candidates[sku]
    c = view.c
    a["refs"] = list(
        dict.fromkeys(
            [*a["refs"], view.ids["planner"], view.result["judgments"]["selection"]]
        )
    )
    if role == "stock" and sku in view.waiting:
        return a
    if role == "stock":
        n = view.limits.get(sku, {}).get("count", row["available"])
        if n is not None:
            if "翻倍" in q:
                target = c.quantity * 2
                diff = n - target
                a["text"] += f"若数量翻倍到{target}件，" + (
                    f"仍余{diff}件。" if diff > 0 else "刚好够用。" if diff == 0 else f"还差{-diff}件。"
                )
            if re.search("单|订单", q):
                a["text"] += "按每单一件折算，实际可接单数取决于每单件数。"
            if row["reasons"] and n >= c.quantity:
                a["text"] += "该商品仍有其他条件未满足。"
    elif role == "price":
        margin = row["margin"]
        a["text"] += (
            "单件亏损" + yuan(-margin) + "。"
            if margin < 0
            else "单件刚好保本。"
            if not margin
            else "单件不亏损。"
        )
        product = view.catalog.products[sku]
        if re.search(r"原价|标价|售价(?:是|为|多少|几)|挂牌价", q):
            a["text"] += f"商品原价{yuan(product['price'])}，优惠券{yuan(c.coupon)}。"
        if re.search(r"最低|底价|最少收|低到|低至", q):
            minimum = max(1, product["cost"] + product["fee"] + c.min_margin)
            a["text"] += f"要满足活动要求，券后价至少为{yuan(minimum)}。"
        if re.search(r"底线|差多少|高出|相差|门槛", q):
            delta = margin - c.min_margin
            a["text"] += (
                "刚好达到利润底线。"
                if not delta
                else f"比利润底线{'高' if delta > 0 else '低'}{yuan(abs(delta))}。"
            )
        if re.search("保本|亏|赔|倒贴|回本", q):
            cap = product["price"] - product["fee"] - product["cost"]
            if cap >= 0 and product["price"] >= 1:
                a["text"] += (
                    f"仅按不亏损计算，券额上限{yuan(min(cap, product['price'] - 1))}。活动仍须满足利润底线。"
                )
            else:
                a["text"] += "不发券也无法保本。"
        if re.search("一笔|一单|每单", q):
            a["text"] += "金额按每单一件计算。"
        if "成本" in q and "费用" in q:
            a["text"] += f"单件成本与费用合计{yuan(product['cost'] + product['fee'])}。"
        if "成本" in q and re.search("计算|怎么算|来源|怎么来", q):
            a["text"] += "成本取自商品记录，未提供采购明细。"
    else:
        order = view.catalog.priority
        chosen = view.result["sku"]
        a["text"] += (
            f"该商品优先级排第{order.index(sku) + 1}位，按顺序选择首个满足全部条件的商品。"
        )
        if chosen and sku != chosen:
            a["text"] += f"入选的{chosen}排第{order.index(chosen) + 1}位。"
    if role == "price" or (role == "stock" and sku not in view.limits):
        # Snapshot checks can reject the very recount now limiting this item.
        _add_checks(a, view, sku, role, row)
    if any(k not in view.records for k in a["refs"]):
        raise ValueError("归档依据不完整。")
    return a
