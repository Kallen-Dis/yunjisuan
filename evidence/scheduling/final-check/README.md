# 促销协作复测

## 单独运行三个智能体

以 c798c09 为改前版本，在同一台 CPU 上使用同一份 Qwen2.5-0.5B-Instruct 权重与 SIM-001 数据。每个输入各运行一次，按商品复算业务结果，并单独查看模型说明能否通过校验。两版的三个业务结果完全相同。改前有两次需要改用规则说明，改后三次模型说明均通过。样本有限，不能据此推断所有商品的通过率。

| 输入 | 业务结果 | 改前说明 | 改后说明 |
|---|---|---|---|
| 库存，华南 B | SC 仓可售 150 件 | [规则补全](before/2e2b98348451/trace.jsonl) | [模型通过](after/5cc1a8d450a5/trace.jsonl) |
| 定价，D，券 20.01 元，利润下限 15 元 | 到手价 64.99 元，利润 14.99 元，未达标 | [规则补全](before/2cb0881832d9/trace.jsonl) | [模型通过](after/00751971a7ac/trace.jsonl) |
| 策划，华东，券 35 元，限量 211 件 | 暂不发布，B 的 210 件备选需确认 | [模型通过](before/4d7ebf84b034/trace.jsonl) | [模型通过](after/67ce1234533a/trace.jsonl) |

单件商品的说明改用已核实的完整摘要，保留数字、结论和证据校验。库存、利润及选品计算规则未改。[改前](before/)和[改后](after/)各角色 JSON 中的 passed 表示业务结果与预期相符，模型状态见 model_calls。

## 分行消息与历史记录

[分行输入对照](region.json)使用离线复用策略，预算 6 回合。华东活动收到带华南标题的两行库存信息。改前丢失地区，额外用掉两个回合，余下 1 回合无法完成改券。改后这两行保留华南范围，剩 3 回合，改券后选中 B。空行会结束当前分段。

回放时根据日志恢复有效核查、待核实内容和剩余步骤。抽测会核对输出、商品和来源。异常记录单独隔离，保留原文件。[回放与故障测试](../../../tests/test_recovery.py) · [全量测试](../tests.txt) · [浏览器回归](browser.txt)

## 四个案例的策略对照

同一模型，每例每种策略运行一次，预算 9 回合。8 次业务结果均符合预期，36 次模型调用均通过核验。两种策略各有 13 项有效证据，错误信息在两组中均被拒绝，未进入终稿。

| 版本与策略 | 调度回合 | 模型调用 | 输入 Token | 输出 Token | 总 Token |
|---|---:|---:|---:|---:|---:|
| 原报告动态调度 | 18 | 18 | 3893 | 1599 | 5492 |
| 原报告固定轮询 | 21 | 18 | 3893 | 1599 | 5492 |
| 优化版动态调度 | 18 | 18 | 2839 | 1373 | 4212 |
| 优化版固定轮询 | 21 | 18 | 2839 | 1373 | 4212 |

同一版本内，动态调度少了 3 个空转回合，两种策略的模型调用次数和用量相同。每组比原报告少 1280 Token 属于跨版本差异，不能归因于动态调度。本轮单商品修正前的 c798c09 四例复测也为每组 4212 Token。

[原报告数据](../../final-submission/comparison/report.csv) · [本轮对照表](comparison/report.csv) · [逐项判断](comparison/report.json) · [逐次日志](comparison/traces/)

在仓库根目录按[项目说明](../../../README.md)配置本地模型目录后运行以下命令。

```powershell
python -m promotion agent inventory --local-model $promoModelDir --sku B --region 华南
python -m promotion agent pricing --local-model $promoModelDir --sku D --coupon 20.01 --min-margin 15
python -m promotion agent planner --local-model $promoModelDir --region 华东 --quantity 211 --coupon 35 --min-margin 15 --inventory evidence/real-model/independent/inventory.json --pricing evidence/real-model/independent/pricing.json
python -m promotion compare --local-model $promoModelDir --repeat 1 --max-turns 9 --out runs/retest
python -m unittest discover -s tests -v
```
