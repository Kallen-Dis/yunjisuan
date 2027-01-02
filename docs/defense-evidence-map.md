# 评分项对应的答辩证据

先演示一条从需求变更到提交的完整会话。顶部**答辩主线**提示下一步操作，右栏**本轮看点**列出沿用的产物、重新计算的结果和纠偏状态。现场顺序见[十分钟演示脚本](defense-demo.md)，四案例日志索引见[报告第 11.1 节](../output/pdf/experiment-report.pdf)。

| 评分项 | 现场展示或提交证据 |
| --- | --- |
| 问题建模与独立任务 · 10 分 | 说明为何需要库存、定价和策划三个角色。让老师选一个角色并更换输入，现场先报通过条件，再查看实际输出字段和原始依据。[现场抽测用例](agent-spot-checks.md) · [第 3.2 节独立运行记录](../evidence/scheduling/independent/README.md) · [独立策划与群聊核对](../evidence/scheduling/handoff/README.md) |
| 动态调度机制 · 30 分 | 发 20 元券时选商品 A，改发 35 元券后选 B。核对库存产物沿用，定价与策划重新计算。另开会话将券额从 20 元调至 35 元再恢复，回查初稿定价。[E02 改券](../evidence/scheduling/input-review/comparison/traces/9e5fa75f1ab3/trace.jsonl) · [R01 历史复用对照](../evidence/scheduling/current/README.md) |
| 证据链与讨论控制 · 25 分 | 点击库存依据，从终稿 B 的库存判断回查 `stock:B:华东`。展示库存和限量两项错误主张如何被驳回，以及缺失库存的 E 何时保留待核实、何时因地区切换而退出当前依据。[连续变更补充验证](../evidence/boundary-validation/README.md) |
| 协作过程与最终结论 · 10 分 | 从策划产物回查库存和定价，说明限量为何仍为 200 件。组合促销可对照[两场讨论的终稿](#同一会话的组合协作)。再用 X02 说明回合预算耗尽后如何输出阻塞并保留有效库存依据。[X02 动态调度](../evidence/boundary-validation/traces/91d63cbc91ab/trace.jsonl) · [X02 固定轮询](../evidence/boundary-validation/traces/c7b9e6d30f9f/trace.jsonl) |
| 对照实验与分析 · 15 分 | 说明同一案例使用相同模型、干预时机和预算。动态 / 轮询分别为 18 / 21 回合，各 18 次调用、4,212 Token。[第 4 节逐例数据](../evidence/scheduling/input-review/comparison/report.csv) · [八份原始日志](../evidence/scheduling/input-review/comparison/traces/) |
| 工程交付与答辩表现 · 10 分 | 从仓库根目录运行启动命令，准备两种可用的现场入口。指出报告中的版本、分工和复现命令，明确网页的真实模型比较来自已归档日志。[启动说明](../README.md) · [十分钟演示脚本](defense-demo.md) |

## 独立抽测的业务结果和模型说明

报告第 3.2 节的[库存](../evidence/scheduling/independent/e6baa0d75d3e.json)、[定价](../evidence/scheduling/independent/419cb759e091.json)和[策划](../evidence/scheduling/independent/90f0ca075a03.json)各调用一次本地模型，业务产物与模型说明均通过核验，共用 337 Token。华南商品 B 可售 150 件。商品 D 在 20.01 元券下单件利润为 14.99 元，低于底线。华东限量 211 件时，策划给出 B 的 210 件备选，须由用户批准。

报告第 6.4 节用同一场活动核对两项限制。用户要求不发额外补贴时，模型回答“省钱”。[组合讨论](../evidence/linked/confirmation/sessions/joint/8361eb597fdc.json)中，含 B 的方案需额外补贴 1,000 元，[改选请求被拒绝](../evidence/linked/confirmation/dynamic.json)。B 复点可售 205 件，组合预留 32 件后可分配 173 件。回到[单品会话](../evidence/linked/confirmation/sessions/8361eb597fdc.json)时仍按 205 件核对，限量 200 件可以提交。

## 从单品终稿回查两份产物

报告第 2.2 节用 [E02 动态调度日志](../evidence/scheduling/input-review/comparison/traces/9e5fa75f1ab3/trace.jsonl)说明改券后的选品。以下命令在项目根目录运行，编号只对应这次归档。

```powershell
python -B -m promotion trace evidence/scheduling/input-review/comparison/traces/9e5fa75f1ab3/trace.jsonl r0065
```

终稿 `r0065` 选 B，限量 200 件。查看策划产物 `r0062` 的 `refs`，可分别查到两项依据。

- 库存产物 `r0020` 沿用初稿。判断 `r0012` 引用 `stock:B:华东`，可售 250 − 30 − 10 = 210 件。
- 定价产物 `r0056` 取代初稿的 `r0035`。判断 `r0051` 引用 `product:B` 和新券额，单件利润为 129 − 35 − 65 − 8 = 21 元。

## 容易被抽问的三个问题

1. **改券后的调度顺序。** 券额是定价与策划的依赖。券额变化使这两份产物过期，库存依赖地区与商品，库存产物 ID 仍有效。
2. **“E 有 999 件”的核查结果。** 系统只查到当前地区没有 E 的库存记录。这个结果支持暂缓采纳，无法推出它实际有多少件。切换地区后，旧待核实记录仍在原日志中，当前选品用新地区的库存证据。
3. **回合数与模型用量。** 主实验中，固定轮询比动态调度多 3 个空转回合。空转时不调用模型，两组各用 4,212 Token。第 5.4 节的 R01 可对照[不复用](../evidence/scheduling/current/dynamic/03bb7265384d/trace.jsonl)和[复用定价](../evidence/scheduling/current/reuse/f7457a70cf7d/trace.jsonl)两份日志。查找复用事件 `r0069`，它指向初稿定价 `r0035`。模型调用从 7 次减至 6 次，用量从 1,629 降至 1,357 Token，节省 272 Token。

## 扩展商品的纠偏记录

- [50 款商品的网页记录](../evidence/expanded/web-after/example/archives/62156da93f00.json)用离线模式运行。查找 `r0289` 和 `r0291`，核对 P00043 可售 201 件，库存 500 件和拟售 400 件的说法均被驳回。
- [长编号商品群聊](../evidence/expanded/budget/mixed/b47c78fff535/trace.jsonl)使用本地 Qwen。查找 `r0087`，沿引用查看库存、限量、缺失记录和利润四项处置。8 次模型说明均通过校验，共 1,484 Token。[模型原始回复](../evidence/expanded/budget/mixed/responses.jsonl) · [六回合实验与混合消息](../evidence/expanded/budget/README.md)

## 连续改券与重新选品

报告第 5.1 节的 [N04](../evidence/paired-prices/N04/) 先改发 35 元券，再把限量提高到 301 件、券额提高到 50 元、利润底线提高到 22 元。方案暂停后，用户改为 210 件和 20 元券，保留 22 元底线，重新选中 B。[动态调度](../evidence/paired-prices/N04/dynamic-history/592417960409/trace.jsonl)用 8 回合，[固定轮询](../evidence/paired-prices/N04/rotation-history/a45cd577eab9/trace.jsonl)用 12 回合，各调用模型 8 次。

## 组合促销复算

[默认分配](../evidence/portfolio/P1.json) · [少一分钱](../evidence/portfolio/P2.json) · [预算不足](../evidence/portfolio/P3.json) · [临时预留](../evidence/portfolio/P4.json) · [华南换仓](../evidence/portfolio/P5.json) · [仅限一款](../evidence/portfolio/P6.json) · [经营偏好](../evidence/portfolio/preferences.json) · [边界表达](../evidence/portfolio/contrast.json)

在项目根目录运行 `python -B -m promotion.portfolio_check`。先将六次计算与归档结果对照，再使用相同请求和已保存的模型回答重放偏好判断。查看 draft、stock_issues、price_issues、options 和 records 可还原初稿、两次检查、备选组合和引用链。adjustments 和 outages 分别记录保留原件数的调整办法和单款断供时的替代方案。maximum 是当前已知可承诺的最大数量，最多计算到申请量。

## 同一会话的组合协作

报告第 8.3 节的两场讨论各有 8 次输入，含两次经营偏好调整。运行 `python -B -m promotion.joint_check` 可按归档回答逐次核对。下表的回合和用量只计组合讨论，每份单品初稿另用 536 Token。

| 调度 | 单品初稿 | 组合讨论 | 终稿编号 | 总回合 | 有效动作 | 模型调用 | Token |
|---|---|---|---|---:|---:|---:|---:|
| 动态调度 | [初稿](../evidence/joint/current/dynamic-parent.json) | [讨论记录](../evidence/joint/current/dynamic.json) | `r0112` | 27 | 27 | 5 | 609 |
| 固定轮询 | [初稿](../evidence/joint/current/round-robin-parent.json) | [讨论记录](../evidence/joint/current/round-robin.json) | `r0130` | 45 | 27 | 5 | 609 |

动态调度中，`r0092` 和 `r0101` 记录了模型对利润优先和分散供货的建议。用户最终选择券费最低，华南仓供货 400 件，券费 8,400 元，预计利润 9,580 元。

另用 [6 条偏好](../evidence/intent-review/README.md)分别比较逐次分类和沿用首次判断。运行 `python -B -m promotion.intent_review` 逐步核对分配、调度与确认。这里仅统计偏好分类请求，与第 8.3 节的 8 次输入分开计量。

## 多条主张与复测

[原始日志和核查步骤](../evidence/recheck/README.md)。配对试验逐步核对库存、利润、选品与纠偏。两个角色都需要核查时，优先查看上次入选商品受影响的指标。
