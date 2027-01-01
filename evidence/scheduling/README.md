# 促销条件撤销后的调度与证据核验

第 5.4 节的[三组用量与逐例日志](current/README.md)按本次实验的模型输入和输出统计。以下为早期调度实验记录。扩展商品的对照和原四案例复跑分别见[扩展验证](../expanded/README.md)与[逐例实测](../expanded/comparison/report.csv)。

## 改动与实测

[同一行换仓、疑问句与多商品核查](message-scope/README.md) · [三种策略的前后对照](message-scope/comparison.jsonl) · [本地模型会话](message-scope/trace.jsonl)

[单项与多项核查、跨区清单、对照表复核](claim-review/README.md) · [连续会话日志](claim-review/trace.jsonl)

[换输入抽测、按仓库核查和模型回答完整性](input-review/README.md) · [本轮四例真实模型对照](input-review/comparison/report.csv)

[单商品说明、分行地区、会话回放和四例复测](final-check/README.md)

| 检查内容 | 改前 | 改后 | 日志 |
|---|---|---|---|
| 改券后恢复，R01 | 原动态策略重新定价，调用7次 | 核对历史定价后复用，调用6次，最终同样选A | [改前](model-before/5b073d353287/trace.jsonl) · [改后](model-reuse/e9783b93e056/trace.jsonl) |
| 同一条消息含重复库存主张 | 4项分别核查 | 合并完全相同的主张，保留2项不同说法分别核查 | [改前](binding/before/trace.jsonl) · [改后](binding/after/trace.jsonl) |
| 保存改券结果时文件被占用 | 后台与已保存方案不一致 | 保留原方案，重试成功才更新 | [失败和重试](recovery/checks.json) |
| 券额跨过利润底线一分钱 | 10次调用中3次回退到规则说明 | 同一输入下10次模型说明全部通过核验 | [改前](edges/before/trace.jsonl) · [改后](edges/after/trace.jsonl) |

各行是独立实验，前两行对照调度和核查次数，最后一行对照模型说明。原四例报告与补充实验分开保存。运行入口见[仓库说明](../../README.md)，复测命令见本页末尾。

## 分项记录

[一分钱边界与换数据复测](edges/README.md) · [浏览器记录](edges/browser.txt) · [全量测试](tests.txt)

[异常恢复与连续干预](recovery/README.md) · [异常前后对照](recovery/checks.json) · [本地模型重试日志](recovery/trace.jsonl)

[重复主张与证据错引](binding/README.md) · [模型改前](binding/before/trace.jsonl) · [改后](binding/after/trace.jsonl) · [引用对照](binding/citations.csv)

[剩余一回合时的调整与实测](budget/README.md) · [模型改前](budget/model-before/24720ae8725d/trace.jsonl) · [模型改后](budget/model-after/35fbf5741ae9/trace.jsonl)

[地区与商品核查、分歧处理](scope/README.md) · [模型改前日志](scope/model-before/347ee02dd063/trace.jsonl) · [改后日志](scope/model-after/54ce9fb7d7e0/trace.jsonl)

[调度抽查与评分核验](inspection/README.md) · [异常记录改前](inspection/before.jsonl) · [改后](inspection/after.jsonl) · [三策略实测索引](inspection/model/runs.jsonl)

[定价说明与促销条件调整](decisions/README.md) · [连续变更前后对照](decisions/paired.jsonl) · [本地模型记录](decisions/model/842c81d88d36/trace.jsonl)

[独立策划与群聊交叉核对](handoff/README.md) · [输入异常前后对比](handoff/comparison.jsonl) · [211件受阻到210件确认的完整日志](handoff/checked/18f3921eefdc/trace.jsonl)

[利润底线复筛与多条件对照](impact/README.md) · [模型改前日志](impact/before/7a65d6aca0c6/trace.jsonl) · [改后日志](impact/after/6a4f0f3d406c/trace.jsonl)

[重复误报与回合预算对照](repetition/README.md) · [本地模型改前日志](repetition/before/fbfaf6800977/trace.jsonl) · [改后日志](repetition/after/2ec15a45c11e/trace.jsonl)

[商品与数值核对、中文改写和误拦复查](grounding/README.md)

[第三轮限量确认、利润边界与模型复测](limits/README.md)

[第二轮群聊核验与修复前后日志](discussion/README.md) · [混合主张的真实模型记录](discussion/model/982c2f742831/trace.jsonl)

基线版本 `0d20ffc`。本组补充实验使用 SIM-001，原四个案例和网页的“策略对照”仍对应原报告。[逐例数据与日志路径](results.csv) · [输入及预期](../../promotion/scenarios.py) · [回合上限与分项实验](sensitivity.csv)

同一场活动把券额从20元改到35元，再恢复20元，初稿和终稿都选A，中间选B。原动态调度第二次修改时又调用了定价智能体。新策略找回初稿的定价结果，核对数据和当前条件后，交给策划智能体重新选品。**本例少调用一次模型，少用314个Token。**

## 早期模型对照

本机 Windows、Python 3.11.15、CPU，Qwen2.5-0.5B-Instruct 本地推理。四个场景各跑一次三种策略，同一输入、角色、工具、干预顺序和15回合上限。四例包括两例可以复用、两例不应复用。点击逐例Token数可查看原始日志。

| 案例 | 固定轮询 Token | 原动态 Token | 历史复用 Token | 原动态 → 复用调用次数 |
|---|---:|---:|---:|---:|
| R01 撤销改券 | [2160](model-before/6f0b57590d48/trace.jsonl) | [2160](model-before/5b073d353287/trace.jsonl) | [1846](model-reuse/e9783b93e056/trace.jsonl) | 7 → 6 |
| R03 同时恢复地区和券额 | [2759](model-before/7f859a364b72/trace.jsonl) | [2759](model-before/e142f9649137/trace.jsonl) | [2144](model-reuse/3bab1872055d/trace.jsonl) | 9 → 7 |
| R04 不同商品的相同限量 | [1535](model-before/22efff543092/trace.jsonl) | [1535](model-before/2b55d7c5b134/trace.jsonl) | [1535](model-reuse/1c6d520113a4/trace.jsonl) | 5 → 5 |
| R05 恢复券额并提高利润底线 | [2219](model-before/c43630df207c/trace.jsonl) | [2219](model-before/6bb500d9ff5b/trace.jsonl) | [2219](model-reuse/c252e47f9d5a/trace.jsonl) | 7 → 7 |
| 合计 | 8673 | 8673 | 7744 | 28 → 25 |

三组均通过4例。固定轮询、原动态和历史复用分别调度33、28、25回合。固定轮询的5个空转回合没有调用模型。原动态输入6161、输出2512，复用后输入5456、输出2288，共减少929个Token（10.7%）。这批历史实验的81次调用均通过当时的结构与引用检查。后续增加了说明内容核验，复跑时可能触发规则回退，计费统计仍包含这些调用。每种策略的11份策划产物均通过独立复算。

R05 是必要的反例。20元券恢复后，利润底线从15元提高到22元。A的利润仍是21元，此时必须淘汰A并选择B。只按券额查找旧定价会错误沿用A原先达标的判断。

## 复用范围与安全条件

- [调度实现](../../promotion/engine.py)只在选择 `reuse` 后开启。库存按地区匹配，完整定价结论同时匹配券额和利润底线。券额未变、利润底线改变时，可沿用已核实的金额并重新筛选。只保存当前会话原始产物，策划和主张复核始终按需执行。目录数据在会话内视为固定快照，检测到变化时停止提交并要求新建会话。
- [历史记录](../../promotion/reuse.py)核对快照及产物摘要，重新关联当前约束。R01 的 `r0069` 指向旧定价 `r0035` 和新券额记录 `r0066`。历史复用属于本地操作，单独记录，不计为一次智能体调度。
- [独立核验](../../promotion/audit.py)按事件顺序检查调度、失效和复用，依据库存、成本、费用和活动条件复算候选商品、选品及备选限量。新策略提交前进行检查，日志也可离线核验。核验范围是结构化业务记录。模型说明可能过短或遗漏信息，网页在群聊中展示结构化结果，模型原文可展开查看。

## 误判复现

R04 中，群聊称C库存500件、可卖200件。C实际可售110件，两条主张都被拒绝。最后选择的是A，活动限量沿用用户指定的200件。旧评测只比较数值，把A的200件判为错误传播。新评测只检查仍适用于当前条件、商品与指标相符且已被拒绝的主张，并单独核对终稿数据来源。

[原评测输出](collision-before.jsonl) · [新评测输出](collision-after.jsonl) · [修复位置](../../promotion/evaluation.py) · [回归测试](../../tests/test_reliability.py)

同一份输入在原动态和固定轮询下均复现误报。变更的是评测判定，两版业务终稿相同。上表和下表对三种策略统一使用修正后的判定标准。

## 离线场景

每个案例从华东、200件、20元券、最低利润15元开始，初稿均为A。每次干预后按预设顺序核对结果，缺货阻塞也可为正确结果。R10 的上限为6回合，其他案例为15回合。表中链接为各次运行的调度回合数。

| 案例 | 预期变化 | 固定轮询 | 原动态 | 历史复用 |
|---|---|---:|---:|---:|
| R01 券额撤销 | B → A | [9](offline-before/59b6c8708049/trace.jsonl) | [7](offline-before/8378f742fa26/trace.jsonl) | [6](offline-reuse/7022a6b213b5/trace.jsonl) |
| R02 地区切换后恢复 | 阻塞 → A | [9](offline-before/6d09311f3acd/trace.jsonl) | [7](offline-before/fe7c7aa86f98/trace.jsonl) | [6](offline-reuse/32c7e5b887ad/trace.jsonl) |
| R03 跨区改券再同时恢复 | 阻塞 → A | [9](offline-before/eced1d8681c2/trace.jsonl) | [9](offline-before/ee039c8e2de1/trace.jsonl) | [7](offline-reuse/f2e5f8f73527/trace.jsonl) |
| R04 跨商品同限量 | 拒绝C的两项主张，选A | [6](offline-before/e63ad897a380/trace.jsonl) | [5](offline-before/863ad292e6d6/trace.jsonl) | [5](offline-reuse/3c6ff73bdb59/trace.jsonl) |
| R05 同券额但利润底线不同 | B → B | [9](offline-before/43c495f6f0fe/trace.jsonl) | [7](offline-before/5a2e1db8a1f9/trace.jsonl) | [7](offline-reuse/1ed279fc5120/trace.jsonl) |
| R06 库存缺失待核实 | A → 阻塞，E仍待核实 | [9](offline-before/9eaff6faeb4e/trace.jsonl) | [7](offline-before/fda4b9572454/trace.jsonl) | [7](offline-reuse/fbe0bd6f2300/trace.jsonl) |
| R07 纠偏后换区 | A → 阻塞 → A | [12](offline-before/6261ffe3c169/trace.jsonl) | [9](offline-before/6de357bf2b0f/trace.jsonl) | [8](offline-reuse/1cfffa4d82cd/trace.jsonl) |
| R08 真库存与错误限量共存 | 确认库存、拒绝过量，选A | [6](offline-before/a21db71258c1/trace.jsonl) | [5](offline-before/1f1aaba34378/trace.jsonl) | [5](offline-reuse/f0758761eaf5/trace.jsonl) |
| R09 利润误报后改券 | A → B，原利润主张失效 | [9](offline-before/65e403f25187/trace.jsonl) | [7](offline-before/8c29d890970c/trace.jsonl) | [7](offline-reuse/021db9706d7f/trace.jsonl) |
| R10 六回合内撤销改券 | B → A（6回合内） | [6](offline-before/2ab5d6446395/trace.jsonl) 未完成 | [6](offline-before/c539d52909a6/trace.jsonl) 未完成 | [6](offline-reuse/21d11423fa73/trace.jsonl) |
| R11 无关信息与重复确认 | A → A | [3](offline-before/b31c38c43175/trace.jsonl) | [3](offline-before/89ba8802e8b8/trace.jsonl) | [3](offline-reuse/76d839293281/trace.jsonl) |
| R12 临界数量与恢复 | B → 阻塞 → B | [12](offline-before/55867929b061/trace.jsonl) | [7](offline-before/356ba87e43d3/trace.jsonl) | [7](offline-reuse/6dbc22a3ba22/trace.jsonl) |
| 通过数 | | 11/12 | 11/12 | 12/12 |
| 合计回合 | | 99 | 79 | 74 |

R10 只有6回合，固定轮询和原动态都能安全停止，但未能按要求交付恢复后的方案。新策略通过复用定价完成了最后一次策划。12例中共复用6次，少用5个调度回合，另一次留出的机会用于完成R10。离线测试不调用模型，Token列留空。

## 控制实验与局限

逐一设置3至10回合上限，共96次离线运行。另做16次分项实验，保持15回合预算，分别启用库存和定价复用。[完整数据](sensitivity.csv)

| 案例 | 完成所需最少回合（轮询／动态／复用） | 关闭复用 | 仅库存 | 仅定价 | 两项开启 |
|---|---|---:|---:|---:|---:|
| R01 | 9／7／6 | 7 | 7 | 6 | 6 |
| R02 | 9／7／6 | 7 | 6 | 7 | 6 |
| R03 | 9／9／7 | 9 | 8 | 8 | 7 |
| R05 | 9／7／7 | 7 | 7 | 7 | 7 |

R03 两项各节省1回合。R05 在四种开关下都用7回合。另在8种操作组成的512种三步序列中，对照两种动态策略的终稿业务字段，结果一致。

实验只覆盖模拟商品和指定输入，重复条件的比例会影响实际收益。模型负责说明，业务结论由规则及核验确定。保存历史和核验日志会增加本地开销。两组推理有并行时段，耗时仅作环境记录，不能据此断言提速。原始模型运行完成后增设了提交前核验，测试用保存的响应重放全部48份日志，逐条检查最终代码的业务记录。重放不计入模型实验。

## 查看与复跑

在项目根目录运行下列命令。网页中选择设置里的“动态调度＋历史复用”，新建会话后改券至35元再恢复20元，点击复用记录查看前后依据。也可在“调整活动条件”同时修改地区、券额、限量及利润底线。

```powershell
python -m promotion.web --offline
```

核查现有日志、汇总表和测试结果，无需模型权重。

```powershell
python -m promotion.audit evidence/scheduling/model-reuse/e9783b93e056/trace.jsonl
python -m promotion.score evidence/scheduling offline-before offline-reuse model-before model-reuse
python -m unittest discover -s tests -v
```

重新采集会生成新目录。真实模型按[项目说明](../../README.md)准备，将模型目录赋给 $promoModelDir。本次权重 model.safetensors 的 SHA-256 为 `fdf756fa7fcbe7404d5c60e26bff1a0c8b8aa1f72ced49e7dd0210fe288fb7fe`。

```powershell
$out = "runs/recheck-$(Get-Date -Format yyyyMMdd-HHmmss)"
python -m promotion.trials --out "$out/offline"
python -m promotion.sensitivity "$out/sensitivity.csv"
python -m promotion.trials --local-model $promoModelDir --out "$out/model"
python -m promotion.score $out offline model --out "$out/results.csv"
```

[测试记录](tests.txt) · [逐例汇总](results.csv) 中 observed 按干预顺序记录选品，短横线表示没有符合条件的商品，叹号表示预算耗尽。各组的 runs.jsonl 保存原始次数和成本，trace 列指向该次完整日志。
