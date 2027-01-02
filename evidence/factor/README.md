# 调度顺序和历史复用的独立对照

[预设输入与判定条件](design.json) · [预算扫描逐条记录](budgets.csv) · [离线检查程序](../../extensions/factor.py)

## 结果

四个案例均从同一份 SIM-001 和华东 200 件、20 元券、单件利润底线 15 元开始。使用本地 Qwen2.5-0.5B-Instruct，单会话 15 回合，初稿完成后依次提交同样的事件。每个案例每种策略实跑一次。保留实际请求、原始回复、每个角色的业务产物、纠偏、调度和终稿，单项实验另行计量。

| 调度方式 | 总回合 | 空转 | 调用 | 输入 | 输出 | 总 Token | 完整说明 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 固定轮询 | 36 | 6 | 30 | 4675 | 2308 | 6983 | 29 |
| 动态调度 | 30 | 0 | 30 | 4675 | 2308 | 6983 | 29 |
| 固定轮询＋新复用 | 36 | 11 | 25 | 3791 | 1793 | 5584 | 25 |
| 动态调度＋新复用 | 25 | 0 | 25 | 3791 | 1793 | 5584 | 25 |
| 原动态复用 | 27 | 0 | 27 | 4133 | 2003 | 6136 | 27 |

每一组均按事先列出的选品序列与群聊纠偏要求检查，所有回合的产物和终稿由独立复算程序复核。模型说明不全或和原始依据不一致时，即使规则说明能补足，仍不计入完整说明。

**调度顺序的作用。** 不开启历史复用时，动态调度相对固定轮询从 36 回合降到 30 回合。两组各调用 30 次模型。开启同样的新复用后，动态调度从 36 回合降到 25 回合，两组各调用 25 次。轮询空转时本来就不会调用模型。

**历史复用的作用。** 保持动态调度不变，新复用相比不复用将模型调用从 30 次降到 25 次，Token 从 6,983 降到 5,584，减少 20.0%。其中一部分收益在原动态复用策略中已经存在。与原动态复用直接比较，本轮再少 2 次调用，少 552 Token。按原有复用方式，恢复旧券额时若利润底线也变了，通常需要重新定价。本轮允许在商品快照与券额相同的前提下取出历史定价，按当前底线重算达标状态和券额上限，重新产生判断和证据引用。新的券额没有可用原始定价时仍需正常计算。策划结论不复用。

案例 R03、R05、R08 来自已有测试集，F01 为本轮新增。这四个案例刻意覆盖历史复用、条件变化和无复用机会，不是随机业务流量，不能用来估算日常节省比例。实验仍采用原来的模型提示，单独的库存提示试验没有并入本表。

## 逐例核验

- R03 同时改到华南和 35 元券，再恢复华东和 20 元券。中途无法按 200 件发布，恢复后选 A。未开启复用的两种调度在回到华东时，模型漏掉“库存待核实”对应的 E，系统回退到规则说明。
- R05 先升到 35 元券，再恢复 20 元券且将利润底线调高到 22 元。A 的 21 元利润不再达标，B 的 36 元可用。按首次结论直接选择 A 会出错。
- R08 原话为“A 有 300 件，活动可以卖 400 件。”前一句核实，后一句拒绝。最终维持 200 件。没有可复用的重复计算，因此各组的模型调用相同。
- F01 升到 35 元券，再恢复 20 元券、将限量提高到 211 件、利润底线设为 21.01 元，最后将底线调回 21 元。中途 A 利润差一分、B 库存差一件，不能发布。降低底线一分后 A 恢复资格。

选择顺序从初稿开始，短横线代表当前条件下没有可发布的商品。点击案例编号查看轨迹、说明比例查看模型原始请求和回复、Token 查看统计。

| 轨迹 | 策略 | 选择顺序 | 回合 | 完整说明/调用 | Token | 复用 | 其中重筛 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| [R03](R03/round-robin/6de9a7759000/trace.jsonl) | 固定轮询 | A-A | 9 | [8/9](R03/round-robin/calls.jsonl) | [2207](R03/round-robin/metrics.json) | 0 | 0 |
| [R03](R03/dynamic/1184f7178352/trace.jsonl) | 动态调度 | A-A | 9 | [8/9](R03/dynamic/calls.jsonl) | [2207](R03/dynamic/metrics.json) | 0 | 0 |
| [R03](R03/rotation-history/f4cfb2f58105/trace.jsonl) | 固定轮询＋新复用 | A-A | 9 | [7/7](R03/rotation-history/calls.jsonl) | [1634](R03/rotation-history/metrics.json) | 2 | 0 |
| [R03](R03/dynamic-history/458282b6316d/trace.jsonl) | 动态调度＋新复用 | A-A | 7 | [7/7](R03/dynamic-history/calls.jsonl) | [1634](R03/dynamic-history/metrics.json) | 2 | 0 |
| [R03](R03/reuse/d42ebb109549/trace.jsonl) | 原动态复用 | A-A | 7 | [7/7](R03/reuse/calls.jsonl) | [1634](R03/reuse/metrics.json) | 2 | 0 |
| [R05](R05/round-robin/1cb37d701600/trace.jsonl) | 固定轮询 | ABB | 9 | [7/7](R05/round-robin/calls.jsonl) | [1633](R05/round-robin/metrics.json) | 0 | 0 |
| [R05](R05/dynamic/49bac8154229/trace.jsonl) | 动态调度 | ABB | 7 | [7/7](R05/dynamic/calls.jsonl) | [1633](R05/dynamic/metrics.json) | 0 | 0 |
| [R05](R05/rotation-history/d692ac588f8f/trace.jsonl) | 固定轮询＋新复用 | ABB | 9 | [6/6](R05/rotation-history/calls.jsonl) | [1357](R05/rotation-history/metrics.json) | 1 | 1 |
| [R05](R05/dynamic-history/fb63c5f5307b/trace.jsonl) | 动态调度＋新复用 | ABB | 6 | [6/6](R05/dynamic-history/calls.jsonl) | [1357](R05/dynamic-history/metrics.json) | 1 | 1 |
| [R05](R05/reuse/af763846f2f6/trace.jsonl) | 原动态复用 | ABB | 7 | [7/7](R05/reuse/calls.jsonl) | [1633](R05/reuse/metrics.json) | 0 | 0 |
| [R08](R08/round-robin/8b90b5690bf2/trace.jsonl) | 固定轮询 | AA | 6 | [5/5](R08/round-robin/calls.jsonl) | [1086](R08/round-robin/metrics.json) | 0 | 0 |
| [R08](R08/dynamic/3d383aa9370e/trace.jsonl) | 动态调度 | AA | 5 | [5/5](R08/dynamic/calls.jsonl) | [1086](R08/dynamic/metrics.json) | 0 | 0 |
| [R08](R08/rotation-history/1058bf2dee7a/trace.jsonl) | 固定轮询＋新复用 | AA | 6 | [5/5](R08/rotation-history/calls.jsonl) | [1086](R08/rotation-history/metrics.json) | 0 | 0 |
| [R08](R08/dynamic-history/a1904935a739/trace.jsonl) | 动态调度＋新复用 | AA | 5 | [5/5](R08/dynamic-history/calls.jsonl) | [1086](R08/dynamic-history/metrics.json) | 0 | 0 |
| [R08](R08/reuse/e9f2243fe782/trace.jsonl) | 原动态复用 | AA | 5 | [5/5](R08/reuse/calls.jsonl) | [1086](R08/reuse/metrics.json) | 0 | 0 |
| [F01](F01/round-robin/17a2e3fc0429/trace.jsonl) | 固定轮询 | AB-A | 12 | [9/9](F01/round-robin/calls.jsonl) | [2057](F01/round-robin/metrics.json) | 0 | 0 |
| [F01](F01/dynamic/996e912fd8c2/trace.jsonl) | 动态调度 | AB-A | 9 | [9/9](F01/dynamic/calls.jsonl) | [2057](F01/dynamic/metrics.json) | 0 | 0 |
| [F01](F01/rotation-history/c710277832fe/trace.jsonl) | 固定轮询＋新复用 | AB-A | 12 | [7/7](F01/rotation-history/calls.jsonl) | [1507](F01/rotation-history/metrics.json) | 2 | 2 |
| [F01](F01/dynamic-history/18c7538f1edb/trace.jsonl) | 动态调度＋新复用 | AB-A | 7 | [7/7](F01/dynamic-history/calls.jsonl) | [1507](F01/dynamic-history/metrics.json) | 2 | 2 |
| [F01](F01/reuse/afb06f4708d6/trace.jsonl) | 原动态复用 | AB-A | 8 | [8/8](F01/reuse/calls.jsonl) | [1783](F01/reuse/metrics.json) | 1 | 1 |

## 预算不足时能否完成变更

另外独立做离线预算扫描。4 个实测案例与 [8 个新增案例](../../extensions/frontier.py)分别尝试 3 到 15 回合的每个整数上限，共 12 × 13 × 5 = 780 次。每个预算下重新建会话，不能执行下一步时保留原计划，任务判未完成。正确拦截无可行商品属于完成。调度器预估和实际回合逐步核对。不同预算重复使用相同场景，156 个设置并非 156 个独立业务案例。

| 方式 | 全区间完成 | 6 回合 | 7 回合 | 8 回合 | 9 回合 | 12 回合 |
| --- | --- | --- | --- | --- | --- | --- |
| 固定轮询 | 81/156 | 2/12 | 2/12 | 2/12 | 8/12 | 12/12 |
| 动态调度 | 106/156 | 3/12 | 7/12 | 7/12 | 12/12 | 12/12 |
| 固定轮询＋新复用 | 81/156 | 2/12 | 2/12 | 2/12 | 8/12 | 12/12 |
| 动态调度＋新复用 | 117/156 | 5/12 | 11/12 | 12/12 | 12/12 | 12/12 |
| 原动态复用 | 113/156 | 3/12 | 9/12 | 12/12 | 12/12 | 12/12 |

预算充足时没有完成率差异。固定轮询即使取回历史结果，仍要轮到策划才能重做方案，所以在这批案例中只节省模型调用。七回合只是扫描中的一个观察点，全部档位记录见 budgets.csv。

## 最后一回合的备选方案

华东原定发20元券，先改为35元，再改为50元、限量301件且单件利润至少22元。动态调度在8回合预算中已用7回合。此时原条件下不能发布。仍允许讨论调整，但不能自动降低限量或券额。

同样只剩1回合，B 可以调成210件、20元券，单件利润36元。C 可以调成110件、35元券，单件利润22元。两者都要按新底线重筛。B 的限量更高，C 的券额更大。若想让 B 发34元券，虽然利润刚好达标，仍需重新定价和策划，剩余回合不够。固定轮询还需要经过库存和定价两个位置，不能按动态调度的成本计算。

运行 `python -B -m extensions.factor_demo --cap 8 --coupon 50 --limit 301 --floor 22` 查看五种策略的结果。末尾为动态调度加新复用的试算。可加 `--out runs/choice` 将五组会话保存到新目录。

[独立检查程序](../../extensions/last_turn.py)对5种策略、2个地区、5档件数、3种券额和6档利润底线逐一组合。各组按调度需要设置总预算，使第二次变更后均只剩一回合。该检查比较备选是否正确，不能据此比较相同总预算下的完成率。固定地区和利润底线，用原始库存及成本计算可行的件数和券额，排除件数和券额都不占优的组合。对所有列出的可执行方案分别复制会话、应用变更并核查终稿。900组均与独立枚举一致，共实际执行327个备选。已满足原条件的案例不要求再提供降券或减量方案。

## 运行方法

在项目根目录运行以下命令。默认只复核现有记录。现场演示使用离线规则，最后一条把限量改成 211 件并提高利润底线。

```powershell
python -B -m extensions.factor
python -B -m extensions.frontier
python -B -m extensions.last_turn
python -B -m extensions.factor_demo
python -B -m extensions.factor_demo --floor 21.01 --limit 211 --cap 9
```

使用已配置本地模型的环境运行 `python -B -m extensions.factor --local-model $promoModelDir --out runs/factor-new` 可重新实测五组。输出路径须未存在。运行 20 个会话需要一定时间。原网页操作流程和主实验的 9 回合预算没有变化。
