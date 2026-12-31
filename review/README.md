# 方案 B 从首版到当前版的改动

**[改进对照清单（首版 B 至当前 B）](%E6%94%B9%E8%BF%9B%E5%AF%B9%E7%85%A7%E6%B8%85%E5%8D%95.md)** · [当前 B 源码](https://github.com/Kallen-Dis/yunjisuan/tree/59e523613bc9fe437cbb1ea136ef993d694f269d) · [实验报告 PDF](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/output/pdf/experiment-report.pdf) · [四版逐例对照](B-cases.md) · [全部文件差异](https://github.com/Kallen-Dis/yunjisuan/compare/2ba948cd76056f960c2e3f335e87fed7e5d6143c...59e523613bc9fe437cbb1ea136ef993d694f269d) · [早期 50 项清单](#archive)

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
| 报告和抽测 | 已有报告与案例记录 | 将独立抽测、连续干预、库存联动、组合分配和重算放入对应章节。第 11 节列出复现入口。三名角色均有单独输入、通过条件、产物和模型用量。[报告源稿](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/docs/experiment-report.md) · [三个角色的实测](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/scheduling/independent/README.md) |

## 怎样看模型与调度实验

- **模型改变了哪一步。** 6 条偏好中，3 条仅用规则时需要澄清。模型把“希望这批货匀着卖”识别为分散供货，库存角色据此试算逐款断供。模型把“希望净剩多一点”识别为利润优先，定价角色据此比较收益。[模型建议和复核角色](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/intent-review/README.md)
- **哪些调用省下来了。** 两种调度各测 6 条偏好，每条连续调整 4 次条件。从逐次判断改为复用首次判断后，分类请求从 80 次降至 16 次，Token 从 10,650 降至 2,130，分配结果和调度顺序一致。80% 的降幅只适用于这组偏好分类实验。报告引用的首版四案例主实验中，两种策略各 18 次请求、4,212 Token。[24 份讨论记录及复算命令](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/intent-review/README.md)
- **调度何时有用。** 首版已有 4 回合时先核查入选商品的 48/48 与 24/48 对照。后续补充了组合讨论 9 至 16 回合的 112 条离线记录。12 至 14 回合时，每档动态调度能确认 7 例，固定轮询能确认 2 例。15、16 回合时均能确认 7 例。正确暂停同样可能符合要求，确认数不能当成正确率。[逐例表](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/trace-review/budget-sweep.csv) · [判定条件](https://github.com/Kallen-Dis/yunjisuan/blob/59e523613bc9fe437cbb1ea136ef993d694f269d/evidence/trace-review/README.md)

## 哪些内容沿用了原有工作

首版 B 已有多商品分配、利润最高／券费最低／分散供货三类目标、库存预留、区域切换和 400 件案例。单独演示一次 400 件的分配可以说明协作过程。要看后续改动，继续加上“不发追加券”或“只能选两款”，再检查不符合要求的方案能否确认。

12 月 28 日的操作导览、证据回查和移动端布局来自[队友的 Demo 提交](https://github.com/Kallen-Dis/yunjisuan/commit/3f8317af23c62ead2b1b65cf4296ffe9df050ccc)。这部分随主分支合入，未计作 B 独立新增的功能。[合入后到当前的差异](https://github.com/Kallen-Dis/yunjisuan/compare/1c4fd6f6eee94ef5cb850331b3ad0fb096190848...59e523613bc9fe437cbb1ea136ef993d694f269d)

---

<a id="archive"></a>

## 历史对照 · 原系统与早期 A、B

从首版 B 到当前 B 的改动见[改进对照清单](%E6%94%B9%E8%BF%9B%E5%AF%B9%E7%85%A7%E6%B8%85%E5%8D%95.md)。

以下 50 项、截图、测试数和交互包保留当时的版本，基准为首次整合后的 `32b3830`。要复现上面的当前版结果，请使用[当前 B 的源码](https://github.com/Kallen-Dis/yunjisuan/archive/59e523613bc9fe437cbb1ea136ef993d694f269d.zip)。

[共有改进 01–30](#common) · [组合扩展 31–50](#plus) · [下载早期交互对照包](https://raw.githubusercontent.com/Kallen-Dis/yunjisuan/ed29699a14c7f98792bd0f8f14ca9d0eb5ef6a89/review/compare.zip) · [查看复核记录](logs/)

[方案 A 报告 PDF（10 页）](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/output/pdf/experiment-report.pdf) · [12 月 23 日 B 报告 PDF（12 页）](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/output/pdf/experiment-report.pdf)

比较基准为首次整合后的 <code>32b3830</code>，已包含第一轮调度优化。A 延续单品促销，B 在 A 的基础上增加组合促销。

| 选择 | 适用情形 | 具体变化 |
| --- | --- | --- |
| A　单品促销 | 沿用原任务，每次为活动选一款商品。 | 改进库存冲突处理、消息纠偏、调度和追问，保留单品选款流程。 |
| B　单品＋组合促销 | 允许多款商品共同满足活动件数。 | 包含 A 的单品能力，新增多款分配、券费与利润复算、跨页库存联动。 |

### 相同库存反馈下的发布结果

华东仓商品 B 账面可售 210 件，活动计划卖 200 件。将优惠券改为 35 元后，仓库反馈只剩 100 件。<b>原系统仍提交 200 件，A 和 B 都会暂停发布。</b> 两个方案均保留原库存记录，并展示相差的 100 件。

### 复点恢复与提交检查

新建华东仓会话，限量设为200件，优惠券设为35元。发送“华东仓刚盘点完，商品 B 只剩 100 件。”方案暂停后，在提示下填写205，点击“确认复点”。也可在同一会话发送“华东仓重新盘点后，商品 B 可售 205 件。”

| 操作 | 预期结果 |
| --- | --- |
| 确认可售205件 | 恢复提交200件的方案，账面可售量仍为210件 |
| 限量调至206件 | 库存差1件，重新暂停 |
| 限量调至211件 | 备选限量为205件，批准缩量后可提交 |
| 重新打开已提交的会话 | 商品、限量和库存依据与提交时一致 |

异地消息、互相矛盾的数量和未确认的补货不能解除原限制。B 的组合协作还会扣除额外预留量。若确认可售100件、另需预留32件，商品 B 最多分配68件。

![原系统与方案 B 同题实测](comparison.png)

### 组合方案的额外作用

活动目标为 400 件，商品 B 额外预留 32 件。仓库反馈商品 B 只剩 40 件，扣除预留量后可分配 8 件，低于初稿的 100 件。系统将缺少的 92 件转给商品 A，要求重新选择方案后再确认。

| 利润优先方案 | 分配数量 | 券费与预计总利润 |
| --- | --- | --- |
| 初稿 | A 190 件、B 100 件、C 110 件 | 券费 9,000 元，预计利润 10,660 元 |
| B 盘点为 40 件后 | A 282 件、B 8 件、C 110 件 | 券费 8,080 元，预计利润 10,200 元 |

以上使用模拟商品和离线规则。A 的 309 项测试和 B 的 419 项测试分别通过，两套测试有重叠。当时未重新运行真实模型。

交互试跑需要完整解压组内对照包。Windows 安装 Python 3.11 或更高版本后双击“启动对比.cmd”，浏览器会自动打开。点击“同题试跑”可复现上图，点击“重新开始”可继续操作。

<a id="common"></a>

### 01–30　A 和 B 共有的改进

#### 消息理解

| 改进点 | 原有表现 | 本轮变化及作用 |
| --- | --- | --- |
| 01　一句话里的多项数据<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/claims.py) | 先建议将 B 限量改成 230 件，再报 A 的利润。原系统只记录利润。 | 分别提取 B 的限量和 A 的单件利润，交给库存和定价核对。聊天中的建议不会直接修改正式活动。 |
| 02　口语库存反馈<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/count_language.py) | 原系统把华东仓的这条反馈标成“请明确单一活动地区”，没有核查库存。 | 识别“只剩”“还剩”等说法，关联商品和仓库，及时检查现有方案。 |
| 03　同句更正<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/revisions.py) | 先报 260 件，再更正为 180 件，原系统未核查这次更正。 | 保留原话，以更正后的 180 件检查 200 件的促销。 |
| 04　不确定的消息<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/evidence/qualifiers/README.md) | 消息末尾写“未经证实”，前面的库存和利润仍会进入核查。 | 识别限定语的作用范围，避免为明确存疑的数字安排多余的核查。 |
| 05　事实与活动建议<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/evidence/limit-review/README.md) | “A 只剩 100 件，活动先放 200 件”在原版未触发相应核查。 | 区分现存数量和计划投放量，检查两者能否同时成立。 |
| 06　商品编号和单位<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/grounding.py) | 默认处理 A 至 E 这样的单字母商品。 | 识别带前导零的长编号，区分编号、数量和金额。编号与件数连写、含义不清时拒绝采信。 |

#### 发布控制

| 改进点 | 原有表现 | 本轮变化及作用 |
| --- | --- | --- |
| 07　账面库存与仓库反馈<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/stock_alerts.py) | 原版能按库存表纠正说法，但在实测中仍按账面 210 件给出 B 的发布方案。 | 仓库只报 100 件时，保留双方数字、涉及仓库和计划销量，暂停 200 件方案。 |
| 08　发布前再次核查<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/evidence/stock-review/README.md) | 结束讨论时没有这项新增的库存冲突限制。 | 提交时再次检查。即使要求立即结束，也不能把库存不足的方案标为可发布。 |
| 09　库存文件变化<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/data.py) | 工作台已读取的库存可能和磁盘上的文件不一致。 | 对商品快照做内容校验。文件变动或不可读时停止相关操作，提示重新加载，避免继续引用旧库存。 |

#### 调度与复用

| 改进点 | 原有表现 | 本轮变化及作用 |
| --- | --- | --- |
| 10　优先核查当前选品<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/triage.py) | 动态调度已有任务优先级，多项争议同时出现时可能先查与现方案无关的商品。 | 优先检查当前选品，随后比较各角色尚未核实的指标数。重复同一信息不重复计权。 |
| 11　增加两种调度策略<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/web_static/index.html) | 已有动态调度、固定轮询、动态调度加历史复用。 | 增加动态调度和固定轮询各自的跨底线重筛版本，让两种调度在相同复用条件下比较。 |
| 12　利润底线变化<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/reuse.py) | 历史复用受原利润底线限制。 | 沿用同券额的单件利润金额，按新底线重新判断是否合格。网页和命令行均支持对照。 |
| 13　可设置回合上限<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/web.py) | 网页采用固定上限，已有操作前的回合预估。 | 新会话可设置上限，默认 24 回合。界面显示剩余量，便于比较短预算下谁先完成核查。 |
| 14　只剩一个回合时的备选<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/brief.py) | 原有备选可能漏掉可以立即复用的历史券额。 | 按策略筛选可复用记录，再预估完成所需回合。选项由使用者决定，避免自动放宽条件。 |
| 15　各策略下调整活动<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/web_static/app.js) | 原系统的“调整活动条件”入口仅在历史复用策略下显示。 | 在其他策略下也能调整活动条件，并查看这次变动对原有结论的影响。 |
| 16　备选操作与来源<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/brief.py) | 有些策略下只能查看备选，无法直接填入调整表单。 | 显示填入调整表单所需的回合数，区分直接沿用定价和按新底线重筛，提供金额来源。 |

#### 模型与证据

| 改进点 | 原有表现 | 本轮变化及作用 |
| --- | --- | --- |
| 17　长编号与回答完整性<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/model.py) | 单字母商品的说明校验无法充分覆盖长编号与数字混写。 | 将商品编号、事实和证据逐项绑定。核对长编号、数量、金额及引用，未通过时采用可验证的规则说明。 |
| 18　地区信息单独验证<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/evidence/inventory-variant/README.md) | 模型列出了数量也可能漏掉仓库地区。 | 扩展实验将地区单列，校验商品、数量、单位和未知状态。R03 的两次提示对照为 8/9 与 9/9，仅说明这次输出的完整性。 |
| 19　长编号定价提示<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/local_model.py) | 原提示未针对编号被当作金额、长文被翻译等情况单独处理。 | 要求保留原始字段和值，返回后再核对。核验不通过的回答不计入完整模型说明。 |
| 20　结论追问<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/extensions/workbench.py) | 可展开证据，缺少按商品继续提问的入口。 | 可通过按钮或手动提问查看库存、单件利润及选品理由，引用已有证据，不改写已形成的方案。 |
| 21　解释没有采用的说法<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/tests/test_decision_notes.py) | 已有决策依据，未逐项展示为何忽略某些消息。 | 在最终方案中列出没有采纳的原话和处理理由，点击记录编号可回到当时的消息，核查哪些条件实际生效。 |
| 22　新旧记录回放<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/audit.py) | 旧会话使用创建时的解析逻辑。 | 回放按记录对应的规则重建事实，后续新输入使用当前规则。保留旧消息和证据编号，避免修改历史结论。 |
| 23　会话文件读取异常<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/web_static/app.js) | 原来没有按新增场景和规则版本管理归档。 | 按场景读取会话。未通过读取检查的记录保留原文件并给出提示，其他可用记录仍能查看。 |

#### 实验与复现

| 改进点 | 原有表现 | 本轮变化及作用 |
| --- | --- | --- |
| 24　多种商品规模<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/extensions/scale.py) | 默认使用五款商品，缺少长编号和大目录入口。 | 单品页提供基础五款、长编号五款，以及 50、500、2,000 款的离线场景。大目录结果不外推到组合求解。 |
| 25　旧案例回归与混合消息<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/evidence/expanded/README.md) | 已有原版四案例和调度记录。 | 复跑原有案例，另测混合消息、长编号和短预算变更。区分原样通过的能力与后来解决的问题。 |
| 26　分离调度和历史复用的贡献<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/evidence/factor/README.md) | 只比较不同策略的总回合，难以判断节省的是等待还是模型调用。 | 在相同干预下分别启用调度和复用，记录空转、调用、Token 和完整说明。减少空转不等于减少模型用量。 |
| 27　相同预算的对照<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/evidence/paired/README.md) | 原有调度记录未覆盖新增重筛策略。 | 让两种调度采用相同的历史复用规则，逐步核对选品顺序、备选和完成所需回合。 |
| 28　库存快照更新<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/evidence/refresh/README.md) | 原案例不能证明历史结论在数据变更后是否仍然有效。 | 在五份变化的库存快照上复核旧结论，区分保留原记录与按新库存重新判断。 |
| 29　保留实验复现材料<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/docs/experiment-report.md) | 已有实验报告与运行轨迹。 | 补充运行命令、配对输入、逐条结果、自动化检查、实验报告及操作说明。保留历史实验的比较对象和限制。 |
| 30　验证网页参数与备选方案<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/extensions/test_web_profiles.py) | 原系统不支持新增网页策略和自定预算。 | 增加网页接口测试，逐条核对回答。验证输入非法上限、预算不足或备选过期时，系统会保留原有决定。 |

<a id="plus"></a>

### 31–50　B 新增的组合促销扩展

#### 消息理解

| 改进点 | 原有表现 | 本轮变化及作用 |
| --- | --- | --- |
| 31　组合讨论中撤回部分数字<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/evidence/revisions/README.md) | 没有组合库存限制的逐项撤回机制。 | 组合讨论按商品和相邻数值处理撤回，保留同一条消息中其他商品的有效反馈。 |

#### 发布控制

| 改进点 | 原有表现 | 本轮变化及作用 |
| --- | --- | --- |
| 32　逐款检查实际分配量<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/promotion/capacity.py) | 原来能根据活动条件重算单品，未维护组合中各商品的盘点限制。 | 核对实际分配量与可用上限。受影响的方案暂停，无关商品仍可参与选择。 |
| 33　仓库及商品隔离<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/promotion/stock_bridge.py) | 原来没有从单品会话继承到组合讨论的库存记录。 | 按发言当时的仓库和商品保存信息，切换仓库后不把其他地区的库存误用到本仓。 |
| 34　矛盾的盘点数<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/evidence/dispute-review/README.md) | 原版没有组合方案中的争议状态。 | 同一商品先报 40 件又报 80 件时标记争议，阻止确认依赖这款商品的方案。 |
| 35　转述与正式复点<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/evidence/recount-review/README.md) | 原版没有解除组合库存争议的操作。 | 普通转述不能解除争议。明确复点只替换同仓同款的旧限制，超过账面可售量仍需核实。 |
| 36　单品与组合同步<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/evidence/bridge-review/README.md) | 只有单品流程。 | 打开组合讨论时导入此前的盘点，重新进入时再核对新增消息。未确认的方案跟进变化，已确认的记录留档。 |

#### 组合促销

| 改进点 | 原有表现 | 本轮变化及作用 |
| --- | --- | --- |
| 37　多款商品共同供货<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/promotion/portfolio.py) | 为活动挑选一款可满足限量的商品，无法直接求多款合计 400 件的分配。 | 在各款可售量、利润要求、活动位和总券费限制下求出逐款件数、券费及总利润。 |
| 38　单独试算与群聊<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/promotion/web_static/joint.js) | 没有组合试算或组合讨论入口。 | 可以单独试算，也能从单品讨论进入组合协作，连续修改条件并保留每次决定。 |
| 39　活动条件更细<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/promotion/web_static/portfolio.html) | 单品设置地区、券额、限量和利润底线。 | 组合增加最多参与款数、逐款预留、指定商品加券和总券费预算，单独显示每项约束的影响。 |
| 40　三种分配目标<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/evidence/portfolio/preferences.json) | 单品候选之间做选择。 | 并列比较总利润最高、总券费最低、单款供货峰值最低三种分配。显示为了分散供货要放弃多少利润。 |
| 41　识别不可行原因<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/tests/test_portfolio.py) | 单品能提供备选，但无法解释组合方案的预算与活动位缺口。 | 区分库存不足、预算不足和活动位不足，给出可行的调整量，由用户决定是否修改条件。 |
| 42　库存与定价交叉核算<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/promotion/coordination.py) | 已有三个角色协作，尚未处理多款分配。 | 库存角色按供货压力提出分配，定价复算券费和利润，策划再检查是否满足目标，记录未采纳原因。 |
| 43　在必要时交叉复核<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/evidence/team-review/README.md) | 没有组合中库存缺口和利润争议并存的处理。 | 先判断库存变化是否真的会导致超量，存在实际缺口且需要核算利润时再增加交叉复核。 |
| 44　盘点后重新分配<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/evidence/capacity/README.md) | 单品不能把短缺部分分给另一个商品。 | 逐款扣除预留后重算三种目标。B 盘点为 40 件、预留 32 件时最多分配 8 件，其他商品补足缺口。 |
| 45　保留选择或要求重选<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/tests/test_joint.py) | 没有跨轮次的组合选择。 | 原选择已不可行时取消确认资格，要求重选。分配仍然可行时也会更新券费、利润差额和断供影响。 |
| 46　多次确认与回合耗尽<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/evidence/turn-review/README.md) | 没有组合确认流程。 | 复核未完成时重复确认不会越过库存限制，记录未完成的原因和受影响的商品。 |

#### 调度与复用

| 改进点 | 原有表现 | 本轮变化及作用 |
| --- | --- | --- |
| 47　解释组合方案暂停原因<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/promotion/turn_review.py) | 单品已有执行轨迹，缺少组合在不同预算下的发布检查。 | 区分正常完成、等待复核和回合用尽。留下未解决的条件，便于识别过早结束。 |

#### 实验与复现

| 改进点 | 原有表现 | 本轮变化及作用 |
| --- | --- | --- |
| 48　独立验证分配结果<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/promotion/capacity_check.py) | 没有组合求解结果可供验证。 | 独立枚举小目录中的可行分配，与程序给出的数量、利润和券费比较，再模拟主力商品断供。 |
| 49　公开订单规模测试<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/evidence/order-review/README.md) | 模拟目录难以说明目标件数变化后能否正确处理缺口。 | 从公开订单件数选取 100 个分位点，让动态调度和固定轮询分别重跑。商品库存、利润及优惠券仍为模拟数据。 |
| 50　跨页回归与对照消息<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/promotion/bridge_check.py) | 没有跨页库存流程。 | 用同一批库存消息和无关对照消息检验两种调度，逐项检查暂停、可用上限、引用及分配。对照对象是引入跨页同步修复前的组合流程。 |

### 操作入口

![原系统与改进后的工作台](workbench.png)
