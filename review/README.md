# 促销决策系统 · 首次整合后的改进对比

[共有改进 01–30](#common) · [组合扩展 31–50](#plus) · [下载交互对照包](https://raw.githubusercontent.com/Kallen-Dis/yunjisuan/ctasr/promo-comparison/review/compare.zip) · [查看复核记录](logs/)

[方案 A 报告 PDF（10 页）](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/output/pdf/experiment-report.pdf) · [方案 B 报告 PDF（12 页）](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/output/pdf/experiment-report.pdf)

比较基准为首次整合后的 <code>32b3830</code>，已包含第一轮调度优化。A 延续单品促销，B 在 A 的基础上增加组合促销。

| 选择 | 适用情形 | 具体变化 |
| --- | --- | --- |
| A　单品促销 | 沿用原任务，每次为活动选一款商品。 | 改进库存冲突处理、消息纠偏、调度和追问，保留单品选款流程。 |
| B　单品＋组合促销 | 允许多款商品共同满足活动件数。 | 包含 A 的单品能力，新增多款分配、券费与利润复算、跨页库存联动。 |

## 相同库存反馈下的发布结果

华东仓商品 B 账面可售 210 件，活动计划卖 200 件。将优惠券改为 35 元后，仓库反馈只剩 100 件。<b>原系统仍提交 200 件，A 和 B 都会暂停发布。</b> 两个方案均保留原库存记录，并展示相差的 100 件。

## 复点恢复与提交检查

新建华东仓会话，限量设为200件，优惠券设为35元。发送“华东仓刚盘点完，商品 B 只剩 100 件。”方案暂停后，在提示下填写205，点击“确认复点”。也可在同一会话发送“华东仓重新盘点后，商品 B 可售 205 件。”

| 操作 | 预期结果 |
| --- | --- |
| 确认可售205件 | 恢复提交200件的方案，账面可售量仍为210件 |
| 限量调至206件 | 库存差1件，重新暂停 |
| 限量调至211件 | 备选限量为205件，批准缩量后可提交 |
| 重新打开已提交的会话 | 商品、限量和库存依据与提交时一致 |

异地消息、互相矛盾的数量和未确认的补货不能解除原限制。B 的组合协作还会扣除额外预留量。若确认可售100件、另需预留32件，商品 B 最多分配68件。

![原系统与方案 B 同题实测](comparison.png)

## 组合方案的额外作用

活动目标为 400 件，商品 B 额外预留 32 件。仓库反馈商品 B 只剩 40 件，扣除预留量后可分配 8 件，低于初稿的 100 件。系统将缺少的 92 件转给商品 A，要求重新选择方案后再确认。

| 利润优先方案 | 分配数量 | 券费与预计总利润 |
| --- | --- | --- |
| 初稿 | A 190 件、B 100 件、C 110 件 | 券费 9,000 元，预计利润 10,660 元 |
| B 盘点为 40 件后 | A 282 件、B 8 件、C 110 件 | 券费 8,080 元，预计利润 10,200 元 |

以上使用模拟商品和离线规则。A 的 309 项测试和 B 的 419 项测试分别通过，两套测试有重叠。本轮未重新运行真实模型。

交互试跑需要完整解压组内对照包。Windows 安装 Python 3.11 或更高版本后双击“启动对比.cmd”，浏览器会自动打开。点击“同题试跑”可复现上图，点击“重新开始”可继续操作。

<a id="common"></a>

## 01–30　A 和 B 共有的改进

### 消息理解

| 改进点 | 原有表现 | 本轮变化及作用 |
| --- | --- | --- |
| 01　一句话里的多项数据<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/claims.py) | 先建议将 B 限量改成 230 件，再报 A 的利润。原系统只记录利润。 | 分别提取 B 的限量和 A 的单件利润，交给库存和定价核对。聊天中的建议不会直接修改正式活动。 |
| 02　口语库存反馈<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/count_language.py) | 原系统把华东仓的这条反馈标成“请明确单一活动地区”，没有核查库存。 | 识别“只剩”“还剩”等说法，关联商品和仓库，及时检查现有方案。 |
| 03　同句更正<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/revisions.py) | 先报 260 件，再更正为 180 件，原系统未核查这次更正。 | 保留原话，以更正后的 180 件检查 200 件的促销。 |
| 04　不确定的消息<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/evidence/qualifiers/README.md) | 消息末尾写“未经证实”，前面的库存和利润仍会进入核查。 | 识别限定语的作用范围，避免为明确存疑的数字安排多余的核查。 |
| 05　事实与活动建议<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/evidence/limit-review/README.md) | “A 只剩 100 件，活动先放 200 件”在原版未触发相应核查。 | 区分现存数量和计划投放量，检查两者能否同时成立。 |
| 06　商品编号和单位<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/grounding.py) | 默认处理 A 至 E 这样的单字母商品。 | 识别带前导零的长编号，区分编号、数量和金额。编号与件数连写、含义不清时拒绝采信。 |

### 发布控制

| 改进点 | 原有表现 | 本轮变化及作用 |
| --- | --- | --- |
| 07　账面库存与仓库反馈<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/stock_alerts.py) | 原版能按库存表纠正说法，但在实测中仍按账面 210 件给出 B 的发布方案。 | 仓库只报 100 件时，保留双方数字、涉及仓库和计划销量，暂停 200 件方案。 |
| 08　发布前再次核查<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/evidence/stock-review/README.md) | 结束讨论时没有这项新增的库存冲突限制。 | 提交时再次检查。即使要求立即结束，也不能把库存不足的方案标为可发布。 |
| 09　库存文件变化<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/data.py) | 工作台已读取的库存可能和磁盘上的文件不一致。 | 对商品快照做内容校验。文件变动或不可读时停止相关操作，提示重新加载，避免继续引用旧库存。 |

### 调度与复用

| 改进点 | 原有表现 | 本轮变化及作用 |
| --- | --- | --- |
| 10　优先核查当前选品<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/triage.py) | 动态调度已有任务优先级，多项争议同时出现时可能先查与现方案无关的商品。 | 优先检查当前选品，随后比较各角色尚未核实的指标数。重复同一信息不重复计权。 |
| 11　增加两种调度策略<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/web_static/index.html) | 已有动态调度、固定轮询、动态调度加历史复用。 | 增加动态调度和固定轮询各自的跨底线重筛版本，让两种调度在相同复用条件下比较。 |
| 12　利润底线变化<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/reuse.py) | 历史复用受原利润底线限制。 | 沿用同券额的单件利润金额，按新底线重新判断是否合格。网页和命令行均支持对照。 |
| 13　可设置回合上限<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/web.py) | 网页采用固定上限，已有操作前的回合预估。 | 新会话可设置上限，默认 24 回合。界面显示剩余量，便于比较短预算下谁先完成核查。 |
| 14　只剩一个回合时的备选<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/brief.py) | 原有备选可能漏掉可以立即复用的历史券额。 | 按策略筛选可复用记录，再预估完成所需回合。选项由使用者决定，避免自动放宽条件。 |
| 15　各策略下调整活动<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/web_static/app.js) | 原系统的“调整活动条件”入口仅在历史复用策略下显示。 | 在其他策略下也能调整活动条件，并查看这次变动对原有结论的影响。 |
| 16　备选操作与来源<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/brief.py) | 有些策略下只能查看备选，无法直接填入调整表单。 | 显示填入调整表单所需的回合数，区分直接沿用定价和按新底线重筛，提供金额来源。 |

### 模型与证据

| 改进点 | 原有表现 | 本轮变化及作用 |
| --- | --- | --- |
| 17　长编号与回答完整性<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/model.py) | 单字母商品的说明校验无法充分覆盖长编号与数字混写。 | 将商品编号、事实和证据逐项绑定。核对长编号、数量、金额及引用，未通过时采用可验证的规则说明。 |
| 18　地区信息单独验证<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/evidence/inventory-variant/README.md) | 模型列出了数量也可能漏掉仓库地区。 | 扩展实验将地区单列，校验商品、数量、单位和未知状态。R03 的两次提示对照为 8/9 与 9/9，仅说明这次输出的完整性。 |
| 19　长编号定价提示<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/local_model.py) | 原提示未针对编号被当作金额、长文被翻译等情况单独处理。 | 要求保留原始字段和值，返回后再核对。核验不通过的回答不计入完整模型说明。 |
| 20　结论追问<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/extensions/workbench.py) | 可展开证据，缺少按商品继续提问的入口。 | 可通过按钮或手动提问查看库存、单件利润及选品理由，引用已有证据，不改写已形成的方案。 |
| 21　解释没有采用的说法<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/tests/test_decision_notes.py) | 已有决策依据，未逐项展示为何忽略某些消息。 | 在最终方案中列出没有采纳的原话和处理理由，点击记录编号可回到当时的消息，核查哪些条件实际生效。 |
| 22　新旧记录回放<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/audit.py) | 旧会话使用创建时的解析逻辑。 | 回放按记录对应的规则重建事实，后续新输入使用当前规则。保留旧消息和证据编号，避免修改历史结论。 |
| 23　会话文件读取异常<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/58232446ba57d00c211f16fad517f0deb823161d/promotion/web_static/app.js) | 原来没有按新增场景和规则版本管理归档。 | 按场景读取会话。未通过读取检查的记录保留原文件并给出提示，其他可用记录仍能查看。 |

### 实验与复现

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

## 31–50　B 新增的组合促销扩展

### 消息理解

| 改进点 | 原有表现 | 本轮变化及作用 |
| --- | --- | --- |
| 31　组合讨论中撤回部分数字<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/evidence/revisions/README.md) | 没有组合库存限制的逐项撤回机制。 | 组合讨论按商品和相邻数值处理撤回，保留同一条消息中其他商品的有效反馈。 |

### 发布控制

| 改进点 | 原有表现 | 本轮变化及作用 |
| --- | --- | --- |
| 32　逐款检查实际分配量<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/promotion/capacity.py) | 原来能根据活动条件重算单品，未维护组合中各商品的盘点限制。 | 核对实际分配量与可用上限。受影响的方案暂停，无关商品仍可参与选择。 |
| 33　仓库及商品隔离<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/promotion/stock_bridge.py) | 原来没有从单品会话继承到组合讨论的库存记录。 | 按发言当时的仓库和商品保存信息，切换仓库后不把其他地区的库存误用到本仓。 |
| 34　矛盾的盘点数<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/evidence/dispute-review/README.md) | 原版没有组合方案中的争议状态。 | 同一商品先报 40 件又报 80 件时标记争议，阻止确认依赖这款商品的方案。 |
| 35　转述与正式复点<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/evidence/recount-review/README.md) | 原版没有解除组合库存争议的操作。 | 普通转述不能解除争议。明确复点只替换同仓同款的旧限制，超过账面可售量仍需核实。 |
| 36　单品与组合同步<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/evidence/bridge-review/README.md) | 只有单品流程。 | 打开组合讨论时导入此前的盘点，重新进入时再核对新增消息。未确认的方案跟进变化，已确认的记录留档。 |

### 组合促销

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

### 调度与复用

| 改进点 | 原有表现 | 本轮变化及作用 |
| --- | --- | --- |
| 47　解释组合方案暂停原因<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/promotion/turn_review.py) | 单品已有执行轨迹，缺少组合在不同预算下的发布检查。 | 区分正常完成、等待复核和回合用尽。留下未解决的条件，便于识别过早结束。 |

### 实验与复现

| 改进点 | 原有表现 | 本轮变化及作用 |
| --- | --- | --- |
| 48　独立验证分配结果<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/promotion/capacity_check.py) | 没有组合求解结果可供验证。 | 独立枚举小目录中的可行分配，与程序给出的数量、利润和券费比较，再模拟主力商品断供。 |
| 49　公开订单规模测试<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/evidence/order-review/README.md) | 模拟目录难以说明目标件数变化后能否正确处理缺口。 | 从公开订单件数选取 100 个分位点，让动态调度和固定轮询分别重跑。商品库存、利润及优惠券仍为模拟数据。 |
| 50　跨页回归与对照消息<br>[依据](https://github.com/Kallen-Dis/yunjisuan/blob/0971c35c03226ac70df273670592ce9ddd69011a/promotion/bridge_check.py) | 没有跨页库存流程。 | 用同一批库存消息和无关对照消息检验两种调度，逐项检查暂停、可用上限、引用及分配。对照对象是引入跨页同步修复前的组合流程。 |

## 操作入口

![原系统与改进后的工作台](workbench.png)
