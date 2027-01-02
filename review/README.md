# 方案 B 从首版到当前版的改动

**[改进对照清单（首版 B 至当前 B）](%E6%94%B9%E8%BF%9B%E5%AF%B9%E7%85%A7%E6%B8%85%E5%8D%95.md)** · [当前 B 源码](https://github.com/Kallen-Dis/yunjisuan/tree/591320a505b0c150fa18637c0641668370145959) · [实验报告 PDF](https://github.com/Kallen-Dis/yunjisuan/blob/591320a505b0c150fa18637c0641668370145959/output/pdf/experiment-report.pdf) · [四版逐例对照](B-cases.md) · [全部文件差异](https://github.com/Kallen-Dis/yunjisuan/compare/2ba948cd76056f960c2e3f335e87fed7e5d6143c...591320a505b0c150fa18637c0641668370145959)

对照起点是 [12 月 22 日首次上传的 B](https://github.com/Kallen-Dis/yunjisuan/commit/2ba948cd76056f960c2e3f335e87fed7e5d6143c)。旧清单引用的是 [12 月 23 日的 B](https://github.com/Kallen-Dis/yunjisuan/commit/0971c35c03226ac70df273670592ce9ddd69011a)，当时已经修复了复点问题。下表直接比较首版、旧清单版和[当前 B](https://github.com/Kallen-Dis/yunjisuan/commit/59e523613bc9fe437cbb1ea136ef993d694f269d)。这份对照供组内验收，报告与运行记录在 [PR #3](https://github.com/Kallen-Dis/yunjisuan/pull/3)。

**最直观的变化是同一份分配能不能确认。** 华东要卖 400 件，通用券 20 元，商品 B 每件另补 10 元，预算 9,000 元。首版和当前版都能算出利润最高的分配。若用户又要求“另外不发追加券”，首版仍允许确认含 100 件 B 的方案。当前版会指出冲突，改选 A 290 件、C 110 件后可以确认，目标仍是 400 件，券费从 9,000 元降到 8,000 元，预计利润也相应从 10,660 元降到 10,160 元。

[经营目标变更与分仓复点](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/allocation-terms/receipt-scope.csv)中，G01、G02 可查看模型判断与实际允许改选的范围。W01、W03、W36 分别核对复点说明后置、两地同时报数和只报两款合计的处理。

此前的[逐款复点与经营目标记录](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/allocation-terms/scope-check.csv)中，G01 对照模型原答与实际可确认的方案，G02、G03 核对指定目标能否保留，W01、W17 比较逐款数量和合计数量的处理。

前一组[复点与经营目标记录](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/allocation-terms/decision.csv)列出模型原答及每项选择结果。重点看 1W01 的两款库存、1G01 的目标排除和 1G07 的用券与件数限制。

此前核对了并列报数、复点前后的销售、模型判断与用户要求冲突时的处理，以及指定商品必须参加时的方案重算。可直接查看[输入、分配及确认结果](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/allocation-terms/scope.csv)。

## 相同操作下的结果

这里列出三个阶段的结果，逐例表另列早期修复前的版本。每次用新会话，金额、商品数据和操作顺序相同。单品限量 200 件，组合目标 400 件。操作栏中的 B 指商品 B。

| 操作 | 12 月 22 日首版 | 12 月 23 日旧清单版 | 当前 B |
| --- | --- | --- | --- |
| 华东报 B 只剩 100 件，再确认可售 205 件 | 仍按 100 件暂停 | 恢复提交 | 恢复提交，账面数仍为 210 件 |
| 单独发送“商品 B 可售库存为 100 件。” | 仍可提交 | 暂停 | 暂停，不能承诺供应 200 件 |
| 不加偏好，选利润最高 | 能确认 | 能确认 | 分配不变，A 190、B 100、C 110 件 |
| 要求不发追加券，分别选利润最高和券费最低 | 两个方案都能确认 | 两个方案都能确认 | 拒绝含追加券的方案，允许无追加券的方案 |
| 要求“只能选两款” | 三款也能确认 | 三款也能确认 | 三款被拒，两款可确认 |
| 要求“至少选三款” | 两款也能确认 | 两款也能确认 | 两款被拒，三款可确认 |
| 要求“预算必须留有余额” | 花完预算也能确认 | 花完预算也能确认 | 拒绝花完 9,000 元，允许花 8,000 元 |
| 要求“不能只靠两款供货” | 两款也能确认 | 两款也能确认 | 两款被拒，三款可选 |
| 要求“券费预算至少剩500元” | 花完预算也能确认 | 花完预算也能确认 | 拒绝花完预算，允许剩余 1,000 元 |
| 要求“三款平均分配” | 可确认 190、100、110 件 | 可确认相同分配 | 拒绝件数不等的分配 |
| 要求“不使用商品B” | 含 B 也能确认 | 含 B 也能确认 | 拒绝含 B 的方案，允许只选 A 和 C |

[四版逐例结果](B-cases.md)另列出当时修复前的 `a4ac31f`，保留当时的失败记录。第 17 例原先允许两款供货，第 14、24 例又拦住了符合要求的方案。现在逐项核对实际分配，策划会列出符合条件的选择。第 13、20、23 例也会直接说明余额、件数或选品冲突。

**几项要求可以一起检查。** 在同一组 400 件的条件下，要求至少三款、保留 500 元预算且不使用 B。利润最高方案含 B 且用完预算，券费最低方案只有两款。三种候选中只剩分散供货，A 和 D 各 145 件，C 110 件，余下 1,000 元。另核对了单款分配上限、指定商品必须参与、禁用追加券和排除商品的区别。见[两种调度下的手动改选记录](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/allocation-terms/README.md)和[边界测试](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/tests/test_allocation_terms.py)。

**相同条件的不同说法。** 商品 B 最多安排 99 件时，原先三种选择都被拦住。现在只排除分配 100 件 B 的方案，另两种可以确认。上限改成 100 件后，三种都可选。禁用追加券时，策划说明哪款商品使用了追加券，不再提示按券的张数排序。[40 条经营偏好与选择结果](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/allocation-terms/choice-results.csv)

## 其他改动及核对位置

| 环节 | 首版已有的能力 | 后续补充及作用 |
| --- | --- | --- |
| 盘点与发布 | 能因缺货暂停，也能核查部分复点消息 | 区分同仓复点、跨仓反馈、撤回和复点后的销售。盘点数影响本次履约上限，保留库存表原值。网页和命令行均可核对恢复依据。[连续操作记录](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/linked/context/README.md) · [终端测试](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/tests/test_terminal_review.py) |
| 单品与组合联动 | 单品盘点可以影响组合分配 | 增加组合复点对单品提交的核对。切换页面或重开会话时复核相关记录，避免把过期分配当成有效结论。[双向联动](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/tests/test_linked.py) · [复点记录](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/linked/README.md) |
| 定价与利润 | 能复算券后利润、纠正错误金额 | 同时核对商品、券额、地区、费用与时间。20 元券下 B 的利润是 36 元，换成 35 元券后为 21 元，不能沿用前一个数字。单款费用发生争议时区分受影响的商品。[定价依据](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/tests/test_margin_basis.py) |
| 经营要求与最终确认 | 模型已可建议利润优先、节省券费或分散供货 | 把经营目标和必须遵守的条件分开。模型建议、手动改选和最终确认都要对照实际分配检查。覆盖款数、用券范围、追加券、预算余量及多条要求的修改或撤回。[限制核对](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/tests/test_hard_preference.py) · [实测记录](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/linked/context/README.md) |
| 条件变化与备选方案 | 可重算库存、预留和券费 | 复核缩量、补预算和替代供货时保留有效限制。举例来说，目标 400 件，通用券每件 20 元，7,999.99 元最多供 399 件，补到 8,000 元才够。输入变化后重算受影响的结果。[双策略逐步记录](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/allocation-check/README.md) |
| 追问与断供试算 | 已能计算组合及断供备选 | 区分“如果断供”和实际盘点。连续追问数量、券费、利润时沿用同一假设，改选后更新比较基准。比较另一方案不会替用户改选。[追问测试](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/tests/test_outage_followup.py) · [只读核对](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/tests/test_joint_confirmed_questions.py) |
| 模型判断与调用成本 | 已能根据偏好安排角色复核 | 当模型、请求和判断规则相同且原判断有效时，在同一场讨论中复用该判断。预算、预留和活动限量仍分别重算。补充模型用量核对，区分缺失的计量信息与零消耗。[偏好实测](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/intent-review/README.md) · [计量测试](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/tests/test_single_token_audit.py) |
| 证据与归档 | 已保存会话、引用和回合记录 | 补充组合记录导出、历史规则回放及确认后的证据核查，便于从最终分配查到原始输入、复核意见和处理结果。[导出测试](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/tests/test_joint_export.py) · [追溯记录](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/trace-review/README.md) |
| 报告和抽测 | 已有报告与案例记录 | 将独立抽测、连续干预、库存联动、组合分配和重算放入对应章节。第 11 节列出复现入口。三名角色均有单独输入、通过条件、产物和模型用量。[报告源稿](https://github.com/Kallen-Dis/yunjisuan/blob/591320a505b0c150fa18637c0641668370145959/docs/experiment-report.md) · [三个角色的实测](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/scheduling/independent/README.md) |

## 怎样看模型与调度实验

- **模型改变了哪一步。** 6 条偏好中，3 条仅用规则时需要澄清。模型把“希望这批货匀着卖”识别为分散供货，库存角色据此试算逐款断供。模型把“希望净剩多一点”识别为利润优先，定价角色据此比较收益。[模型建议和复核角色](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/intent-review/README.md)
- **哪些调用省下来了。** 两种调度各测 6 条偏好，每条连续调整 4 次条件。从逐次判断改为复用首次判断后，分类请求从 80 次降至 16 次，Token 从 10,650 降至 2,130，分配结果和调度顺序一致。80% 的降幅只适用于这组偏好分类实验。报告引用的首版四案例主实验中，两种策略各 18 次请求、4,212 Token。[24 份讨论记录及复算命令](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/intent-review/README.md)
- **调度何时有用。** 首版已有 4 回合时先核查入选商品的 48/48 与 24/48 对照。后续补充了组合讨论 9 至 16 回合的 112 条离线记录。12 至 14 回合时，每档动态调度能确认 7 例，固定轮询能确认 2 例。15、16 回合时均能确认 7 例。正确暂停同样可能符合要求，确认数不能当成正确率。[逐例表](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/trace-review/budget-sweep.csv) · [判定条件](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/trace-review/README.md)

## 哪些内容沿用了原有工作

首版 B 已有多商品分配、利润最高／券费最低／分散供货三类目标、库存预留、区域切换和 400 件案例。单独演示一次 400 件的分配可以说明协作过程。要看后续改动，继续加上“不发追加券”或“只能选两款”，再检查不符合要求的方案能否确认。

12 月 28 日的操作导览、证据回查和移动端布局来自[队友的 Demo 提交](https://github.com/Kallen-Dis/yunjisuan/commit/3f8317af23c62ead2b1b65cf4296ffe9df050ccc)。这部分随主分支合入，未计作 B 独立新增的功能。[合入后到当前的差异](https://github.com/Kallen-Dis/yunjisuan/compare/1c4fd6f6eee94ef5cb850331b3ad0fb096190848...591320a505b0c150fa18637c0641668370145959)
