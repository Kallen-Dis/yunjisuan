# 三个智能体的现场抽测

网页抽测使用基础商品 A 至 E。测试扩展编号时，在侧栏切换“新会话商品”后新建群聊，或使用[独立样本](../evidence/expanded/README.md)。核验 P00043 时先报华东可售 201 件、35 元券后单件利润 15.01 元，再用 `python -m extensions.review --example` 查看两项依据。

在仓库根目录选用下面对应的命令。老师任选一个角色并在表中范围内更换输入。运行前说明通过条件，运行后核对 JSON 的 `output`，用 `trace` 字段提供的路径回查证据。CLI 的金额参数用元，JSON 中的金额用分。答辩现场默认用 `--offline` 快速返回业务产物。

[报告第 3.2 节的三次独立抽测](../evidence/scheduling/independent/README.md)分别使用华南商品 B、商品 D 的 20.01 元券和华东 211 件的限量。下列命令使用相同输入，表中另列可替换的条件。

## 1. 库存与履约智能体

**任务**是根据商品和地区查询库存快照，计算可售量，并提供相关仓库与证据。现场支持将 `--sku` 换成 A 至 E，将 `--region` 换成华东或华南。

```powershell
python -m promotion agent inventory --offline --sku B --region 华南
```

| 现场输入 | 通过条件 |
| --- | --- |
| A，华南 | `output.region=华南`，`rows.A.available=120`，`warehouse=SC`。可售量为 150 − 20 − 10，证据为 `stock:A:华南`。 |
| B，华南 | `rows.B.available=150`，`warehouse=SC`。可售量为 180 − 20 − 10，证据为 `stock:B:华南`。 |
| E，华南 | `rows.E.available=null`，仓库为空，判断状态为 `pending`，引用 `missing:E:华南`。 |

## 2. 定价与利润智能体

**任务**是按售价、券额、成本和单件费用计算实付价及单件利润，并判断是否达标。现场可将 `--sku` 换成 A 至 E，更换 `--coupon` 或 `--min-margin`。金额须为非负数，最多保留两位小数。本表固定利润底线为 15 元。下表各字段在 `output.rows` 下对应商品的记录中。

```powershell
python -m promotion agent pricing --offline --sku D --coupon 20.01 --min-margin 15
```

| 现场输入 | 通过条件 |
| --- | --- |
| D，20.01 元券 | `pay_price=6499`，`margin=1499`，`eligible=false`。单件利润比底线少 0.01 元。 |
| D，21 元券 | `pay_price=6400`，`margin=1400`，`eligible=false`，`max_coupon=2000`。用 `product:D`、券额和利润下限复算。 |
| D，20 元券 | `pay_price=6500`，`margin=1500`，`eligible=true`。利润恰好等于底线。 |
| A，35 元券 | `pay_price=6400`，`margin=600`，`eligible=false`。依据包括 `product:A` 和现场券额。 |

## 3. 活动策划智能体

**任务**是读取两份已归档的库存与定价产物，结合需求输出选品方案或指出可确认的替代方案。抽测时使用仓库随附的华东库存和 35 元券定价产物、利润底线 15 元。请老师更换正整数 `--quantity`。地区、券额或利润底线变动时，准备同样条件下的两份上游产物。

```powershell
$inputs = 'evidence/real-model/independent'
python -m promotion agent planner --offline --region 华东 --coupon 35 --min-margin 15 --quantity 211 --inventory "$inputs/inventory.json" --pricing "$inputs/pricing.json"
```

| 现场输入 | 通过条件 |
| --- | --- |
| 210 件 | `status=ready`，`sku=B`，`quantity=210`，`margin=2100`。B 可售 210 件，利润满足下限。 |
| 211 件 | `status=blocked`，`sku=null`。备选项为 `alternative.sku=B`、`alternative.quantity=210`、`alternative.requires_approval=true`，E 的库存仍待核实。 |
| 200 件 | `status=ready`，`sku=B`，`quantity=200`。结论引用库存与定价的输入产物。 |

这条命令只调度策划角色。从策划 `artifact_id` 追踪时，能看到两份上游产物是从文件导入的。命令读取[库存产物](../evidence/real-model/independent/inventory.json)和[定价产物](../evidence/real-model/independent/pricing.json)。核对[211 件的策划记录](../evidence/scheduling/independent/90f0ca075a03.json)，再按[210 件与群聊对照](../evidence/scheduling/handoff/README.md)查看批准缩量后的选品。

## 留存抽测记录

记录抽测输入、通过条件、实际结果和日志路径。未通过时写明哪一项与预期不符。下面以定价为例，在 PowerShell 中运行后可从产物回查售价、成本、费用和券额。

```powershell
$result = python -B -m promotion agent pricing --offline --sku D --coupon 20.01 --min-margin 15 | ConvertFrom-Json
$result.output.rows.D
python -B -m promotion trace $result.trace $result.artifact_id
```
