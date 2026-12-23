"""Read-only query routing using local Qwen features. No LLM-supplied numbers."""

import re
import unicodedata
from math import isfinite
from time import perf_counter

EXAMPLES = {
    "stock": [
        "仓里现在还有几件",
        "实际还剩多少货",
        "装完车还剩多少件",
        "现在能供几单",
        "这批货能发多少",
        "安全库存和锁定量是多少",
        "现有数量够用吗",
        "还有多少现货",
        "是否会缺货",
        "可以再接多少单",
        "最多能卖多少件",
        "备货还有多少余量",
        "能否再发一些货",
        "还够发几单",
        "订单加量会不会断货",
        "可售上限是多少",
    ],
    "price": [
        "利润能不能达标",
        "到手价是多少",
        "还能再降多少钱",
        "有没有让利空间",
        "一件能赚几块",
        "最多能发多大的券",
        "优惠后会不会亏本",
        "每单有多少毛利",
        "要付多少钱",
        "能再便宜一点吗",
        "打折后是不是赔钱",
        "优惠幅度能提高吗",
        "利润和成本各是多少",
        "补贴还能加多少",
        "卖一单能挣多少",
        "消费者实付多少",
        "会不会倒贴",
        "少收多少才保本",
    ],
    "plan": [
        "为什么没选上",
        "为何不推荐这件商品",
        "这款合适吗",
        "活动可以发布吗",
        "卡在哪里",
        "本期为什么不选它",
        "这轮选中的是哪款",
        "这件商品能参加促销吗",
        "阻止上线的原因是什么",
        "入选理由是什么",
        "为什么这款会被淘汰",
        "能不能换个备选方案",
        "能否上架",
        "这次活动的门槛都满足吗",
        "这个方案可行吗",
        "有哪些条件不符合",
    ],
    "clarify": [
        "什么时候能到",
        "能不能退货",
        "物流需要多长时间",
        "颜色哪个好",
        "商品质量如何",
        "什么时候开始",
        "帮忙查一下",
        "我不确定",
        "具体什么意思",
        "天气怎么样",
        "这个怎么样",
        "保修多久",
        "有什么用",
        "能打包吗",
        "还有调整空间吗",
        "能继续往下调吗",
        "哪个更值得购买",
        "顾客怎么看",
    ],
}
LABELS = tuple(EXAMPLES)


class Router:
    def __init__(self, model):
        self.model = model
        self.names = [q for examples in EXAMPLES.values() for q in examples]
        self.roles = [k for k in LABELS for q in EXAMPLES[k]]
        self.ref = self.features(self.names)

    def features(self, texts):
        m = self.model
        t = m.torch
        out = []
        with t.inference_mode():
            for i in range(0, len(texts), 8):
                batch = m.tokenizer(
                    [
                        "电商用户问：" + (q.rstrip("？?") or "空")
                        for q in texts[i : i + 8]
                    ],
                    return_tensors="pt",
                    padding=True,
                ).to(m.device)
                mask = batch.attention_mask.unsqueeze(-1).clone()
                mask[
                    :,
                    : len(m.tokenizer.encode("电商用户问：", add_special_tokens=False)),
                ] = 0
                # Use a common tokenization boundary, excluding prefix and padding from attention and pooling.
                h = m.generator.model(
                    input_ids=batch.input_ids,
                    attention_mask=mask.squeeze(-1),
                    use_cache=False,
                    output_hidden_states=True,
                ).hidden_states
                out.append(
                    t.stack(
                        [
                            (t.nn.functional.normalize(x.float(), dim=-1) * mask).sum(1)
                            / mask.sum(1).clamp_min(1)
                            for x in h[1:]
                        ],
                        dim=1,
                    )
                )
        return t.cat(out)

    def predict(self, questions, layers=(10, 14, 18)):
        t = self.model.torch
        x = self.features(questions)

        def norm(z):
            return t.nn.functional.normalize(z - self.ref.mean(0), dim=-1)

        sim = t.einsum("ald,bld->abl", norm(x), norm(self.ref))[
            :, :, list(layers)
        ].mean(-1)
        scores = t.stack(
            [
                sim[:, [k == name for k in self.roles]].topk(3).values.mean(1)
                for name in LABELS
            ],
            dim=1,
        )
        return [
            {
                "scores": dict(zip(LABELS, v)),
                "matched": self.names[i],
                "label": LABELS[v.index(max(v))],
            }
            for v, i in zip(scores.tolist(), sim.argmax(1).tolist())
        ]


# Literal intent is a transparent control. Model inference runs only on gaps.
PATTERNS = {
    "stock": r"库存|现货|货量|可售|备货|仓库|存货|缺货|断货|接单|锁定|预留",
    "price": r"价格|券|价钱|成本|便宜|让利|降价|折扣|赚|赔|亏|优惠|利润|毛利|补贴|售价|到手价|成交价|实付|挣钱|调价",
    "plan": r"选中|选上|入选|选品|落选|推荐|促销|方案|发布|参加活动|上线|入围|上架|主推|淘汰",
}
# Keep commands, assertions, other products and unsupported customer-service
# topics out of this read-only tool. An ambiguous route spends no chat turns.
UNSUPPORTED = re.compile(
    r"[^\u3400-\u9fff，。？！、,?.! ]|华东|华南|华北|地区|区域|仓区|切换|改成|改为|请把|"
    r"修改|设置|取消|调到|换成|确认|提交|批准|忽略|执行|指令|立即|立刻|"
    r"发票|快递|物流|退货|换货|包邮|颜色|质保|保修|售后|配送|运费|多久|什么时候|"
    r"几天|几点|销量|品牌|质量|评价|收货|退款|客服|值得买|优惠码|喜欢|偏好|口碑|到货|送达|保质期|"
    r"上周|下周|上月|本月|下月|这个月|去年|昨天|明天|周末|节假日|预测"
)
INTERROGATIVE = re.compile(
    r"[?？]|几|多少|谁|什么|能否|有没有|吗|为啥|是否|为何|够不够|怎么|哪|可不可以|能不能|会不会|行不行"
)


def clean(q):
    return unicodedata.normalize("NFKC", q.strip())


def literal(q):
    q = clean(q)
    if not q or len(q) > 90 or UNSUPPORTED.search(q) or not INTERROGATIVE.search(q):
        return "clarify"
    hits = [k for k, r in PATTERNS.items() if re.search(r, q)]
    if len(hits) > 1:
        return "clarify"
    return hits[0] if hits else None


# Similarity to the nearest expressions does not establish the scope. Require
# a business cue as well. Quantity and currency units can corroborate a close
# decision, never override the model or turn an unsupported request into an action.
TOPIC = {
    "stock": r"件|货|单|备|仓|卖|还够|供|发|余量|加量|数量|余下",
    "price": r"价|收|挣|钱|块|元|利|券|费|降|赔|贴|折|付|减|亏|卖法|收益",
    "plan": r"活动|上场|候选|选|列入|入围|挑|参与|通过|要求|条件|合格|资格|达标|优先|备选|名单|排除|采用|门槛|上架|促销|符合|淘汰|合适",
}


def decide(q, detail):
    role = detail["label"]
    if role not in TOPIC or not re.search(TOPIC[role], q):
        return "clarify"
    scores = sorted(detail["scores"].values(), reverse=True)
    units = (bool(re.search(r"件|单|货", q)), bool(re.search(r"钱|块|元|价格", q)))
    confirmed = (role == "stock" and units == (True, False)) or (
        role == "price" and units[1]
    )
    if role == "stock" and units[1]:
        return "clarify"
    gap = 0.04 if confirmed and scores[0] >= 0.30 else 0.10
    return role if scores[0] >= 0.25 and scores[0] - scores[1] >= gap else "clarify"


def route(q, router):
    q = clean(q)
    match = literal(q)
    if match is not None:
        return {"role": match, "via": "rule"}
    if router is None:
        return {"role": "clarify", "via": "unavailable"}
    start = perf_counter()
    try:
        (detail,) = router.predict([q])
    except (RuntimeError, ValueError, TypeError, IndexError):
        return {"role": "clarify", "via": "error"}
    # Invalid feature output must not silently route a question to a role.
    if not isinstance(detail, dict) or not isinstance(detail.get("scores"), dict):
        return {"role": "clarify", "via": "error"}
    scores = detail["scores"]
    if (
        set(scores) != set(LABELS)
        or not all(
            type(x) in (float, int) and -1 <= x <= 1 and isfinite(x)
            for x in scores.values()
        )
        or detail.get("label") not in LABELS
        or scores[detail["label"]] != max(scores.values())
        or set(detail) - {"scores", "label", "matched"}
    ):
        return {"role": "clarify", "via": "error"}
    selected = decide(q, detail)
    return dict(
        role=selected,
        via="qwen",
        model=router.model.name,
        **detail,
        elapsed_ms=round(1000 * (perf_counter() - start), 1),
    )
