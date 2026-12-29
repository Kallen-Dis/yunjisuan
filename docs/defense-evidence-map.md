# 评分项对应的答辩证据

先演示一条从需求变更到提交的完整会话。顶部**答辩主线**提示下一步操作，右栏**本轮看点**列出沿用的产物、重新计算的结果和纠偏状态。现场顺序见[十分钟演示脚本](defense-demo.md)，四案例日志索引见[报告第 11.1 节](../output/pdf/experiment-report.pdf)。

| 评分项 | 现场展示或提交证据 |
| --- | --- |
| 问题建模与独立任务 · 10 分 | 说明为何需要库存、定价和策划三个角色。让老师选一个角色并更换输入，现场先报通过条件，再查看实际输出字段和原始依据。[现场抽测用例](agent-spot-checks.md) · [第 3.2 节独立运行记录](../evidence/scheduling/independent/README.md) · [独立策划与群聊核对](../evidence/scheduling/handoff/README.md) |
| 动态调度机制 · 30 分 | 先显示 20 元券的 A 方案，改到 35 元选 B，展示定价优先与库存继续有效。再开历史复用会话跑 20 → 35 → 20 元，从复用记录回查原定价产物。[主实验逐例数据](../evidence/scheduling/input-review/comparison/report.csv) · [历史复用对照](../evidence/scheduling/README.md) |
| 证据链与讨论控制 · 25 分 | 点击库存依据，从终稿 B 的库存判断回查 `stock:B:华东`。展示两条错误库存主张如何被拒绝，以及缺失库存的 E 何时保留待核实、何时因地区切换而退出当前依据。[连续变更补充验证](../evidence/boundary-validation/README.md) |
| 协作过程与最终结论 · 10 分 | 从最终策划产物点到被引用的库存、定价产物，说明为什么限量仍为 200 件。再用 X02 说明回合预算耗尽后如何输出阻塞并保留有效库存依据。[补充验证原始索引](../evidence/boundary-validation/report.json) |
| 对照实验与分析 · 15 分 | 说明同一案例使用相同模型、干预时机和预算。动态 / 轮询分别为 18 / 21 回合，各 18 次调用、4,212 Token。详见报告第 4 节。[提交版报告](../output/pdf/experiment-report.pdf) |
| 工程交付与答辩表现 · 10 分 | 从仓库根目录运行启动命令，准备两种可用的现场入口。指出报告中的版本、分工和复现命令，明确网页的真实模型比较来自已归档日志。[启动说明](../README.md) · [十分钟演示脚本](defense-demo.md) |

## 独立抽测的业务结果和模型说明

报告第 3.2 节的[库存](../evidence/scheduling/independent/e6baa0d75d3e.json)、[定价](../evidence/scheduling/independent/419cb759e091.json)和[策划](../evidence/scheduling/independent/90f0ca075a03.json)各调用一次本地模型，业务产物与模型说明均通过核验，共用 337 Token。华南商品 B 可售 150 件。商品 D 在 20.01 元券下单件利润为 14.99 元，低于底线。华东限量 211 件时，策划给出 B 的 210 件备选，须由用户批准。

报告第 6.4 节的[单品与组合记录](../evidence/linked/README.md)保留了模型回答“省钱”时的处置。要求不发额外补贴时，系统按实际补贴金额核对用户选择。单品终稿中的库存上限来自同仓复点，组合额外预留的 32 件只在组合中扣除。

## 容易被抽问的三个问题

1. **改券后的调度顺序。** 券额是定价与策划的依赖。券额变化使这两份产物过期，库存依赖地区与商品，库存产物 ID 仍有效。
2. **“E 有 999 件”的核查结果。** 系统只查到当前地区没有 E 的库存记录。这个结果支持暂缓采纳，无法推出它实际有多少件。切换地区后，旧待核实记录仍在原日志中，当前选品用新地区的库存证据。
3. **回合数与模型用量。** 动态调度跳过了 3 个空转回合。固定轮询空转也跳过模型请求，两组各用 4,212 Token。用连续改券实验单独展示历史复用少一次模型调用。

## 扩展商品的纠偏记录

[50 款商品纠偏记录](../evidence/expanded/web-after/example/archives/62156da93f00.json)中的 r0289、r0291 对应两条核查结果。长编号混合消息见[完整群聊](../evidence/expanded/mixed/final/7430c9f2cd5e/trace.jsonl)，从 r0087 回查四条核验记录。[扩展商品实测](../evidence/expanded/README.md)与[四案例复验](../evidence/expanded/comparison/report.csv)单独计量。

## 组合促销复算

[默认分配](../evidence/portfolio/P1.json) · [少一分钱](../evidence/portfolio/P2.json) · [预算不足](../evidence/portfolio/P3.json) · [临时预留](../evidence/portfolio/P4.json) · [华南换仓](../evidence/portfolio/P5.json) · [仅限一款](../evidence/portfolio/P6.json) · [经营偏好](../evidence/portfolio/preferences.json) · [边界表达](../evidence/portfolio/contrast.json)

在项目根目录运行 `python -B -m promotion.portfolio_check`。先将六次计算与归档结果对照，再使用相同请求和已保存的模型回答重放偏好判断。查看 draft、stock_issues、price_issues、options 和 records 可还原初稿、两次检查、备选组合和引用链。adjustments 和 outages 分别记录保留原件数的调整办法和单款断供时的替代方案。maximum 是当前已知可承诺的最大数量，最多计算到申请量。

连续干预实验见报告第 5 节。逐例记录位于 evidence/paired-prices。N04 中动态调度用 8 回合，固定轮询用 12 回合，模型调用均为 8 次。

## 同一会话的组合协作

[动态](../evidence/joint/dynamic.json)与[固定轮询](../evidence/joint/round-robin.json)的终稿分别为 r0112 与 r0130。来源见[动态初稿](../evidence/joint/dynamic-parent.json)和[轮询初稿](../evidence/joint/round-robin-parent.json)。运行 `python -B -m promotion.joint_check` 逐次检查调度、复核意见、模型用量和分配。

另用 [6 条偏好](../evidence/intent-review/README.md)分别比较逐次分类和沿用首次判断。运行 `python -B -m promotion.intent_review` 逐步核对分配、调度与确认。这里仅统计偏好分类请求，与第 8.3 节的 8 次输入分开计量。

## 多条主张与复测

[原始日志和核查步骤](../evidence/recheck/README.md)。配对试验逐步核对库存、利润、选品与纠偏。两个角色都需要核查时，优先查看上次入选商品受影响的指标。
