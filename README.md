# 电商促销决策系统 · 单品与组合促销

[设计与实验报告 PDF](output/pdf/experiment-report.pdf) · [报告源稿](docs/experiment-report.md) · [智能体抽测](docs/agent-spot-checks.md) · [十分钟演示](docs/defense-demo.md) · [答辩证据](docs/defense-evidence-map.md)

## 启动

解压后进入包含本说明和 promotion 目录的项目根目录。离线演示使用 Python 3.10 或更高版本的标准库。请直接运行解压出的代码。离线模式验证调度、核查和分配逻辑，真实模型的配置见下文“接入大模型”。

```powershell
python --version
python -B -m promotion.web --offline --port 8765
```

在浏览器打开 `http://127.0.0.1:8765/`。如端口被占用，将命令中的 8765 改为 8766，打开终端显示的地址。按 Ctrl+C 停止服务。使用本地模型时将 `--offline` 替换为 `--local-model "模型目录"`。

## 网页答辩 Demo

首次打开工作台，左侧可搜索会话或快捷抽测，中间显示群聊，右侧可切换证据链与策略对照。窄屏下用顶部两侧的按钮展开侧栏。沿着**答辩主线**点击高亮步骤，已完成的步骤会打勾。右栏的**本轮看点**列出条件变化、沿用的产物和重新核查的结果。

![促销决策工作台的初稿、商品库存和利润依据](docs/demo-workspace.png)

1. 点击**智能体抽测**，任选一个角色。库存预填商品 B、华南，定价预填 D、20.01 元券，策划预填 211 件。可修改输入并核对结果。抽测后点**返回刚才的群聊**。
2. 初稿选中 A。点击**调整优惠券**，将面额改为 35 元并确认。核对选品从 A 变为 B，库存产物沿用，定价和策划重新计算。
3. 点击**库存纠偏演示**。系统核对 B 的可售库存为 210 件，拒绝 500 件库存和 400 件限量两项主张。
4. 点击**提交方案**，核对商品 B、限量 200 件和单件利润 21 元。在右栏点开库存依据、纠偏依据或最终结论，再点关联的原始记录。
5. 在右上**设置**保存**动态调度＋历史复用**，点**新建会话**，先把券额改为 35 元，再恢复到 20 元。从右栏的复用记录回查首稿定价产物。
6. 在右栏切换到**策略对照**，核对报告第 4 节的[逐例结果](evidence/scheduling/input-review/comparison/report.csv)。两种策略各用 4,212 Token。展开 E02，点**查看记录**核对改券后的调度顺序。

要演示组合促销，另开基础五款的华东会话，保留 20 元券，在初稿下方点**组合协作**。可按[组合分配复验](#组合分配复验)核对库存变化后的分配。侧栏的**组合试算**单独打开计算页，不会写入群聊。

## 复点与限量核查

在基础五款场景新建会话，使用华东仓、限量 200 件、最低单件利润 15 元和 24 回合。将优惠券由 20 元调到 35 元，选品应从 A 变为 B。

1. 发送“华东仓刚盘点完，商品 B 只剩 100 件。”此时暂停发布。保留当前会话，先不要点“结束并保存”。
2. 在暂停提示下核对华东仓和商品 B，填入 205，点击“确认复点”。也可以发送“华东仓商品 B 复点后可售 205 件。”两种操作都由库存助手核查。此时 200 件的方案恢复可提交，库存表仍为 210 件。
3. 将限量提高到 206 件，核对缺口为 1 件。再改为 211 件，确认备选限量为 205 件。批准缩量并提交，重新打开归档核对结果。

盘点消息可以同时说明总数、扣减量和实际可售量。例如“华东仓B库存210件，扣除已锁定的20件后，实际可售190件。”此时不能提交200件的方案。三项数量不符时，需重新核实可售量。组合促销还要从可售量中扣除活动另设的预留件数。

若盘点只报“可用”件数，需先向仓库确认可售量，再填写复点结果。复点数低于活动限量时继续暂停，超过账面上限时先核对库存记录。回合耗尽后需保存并新建会话。

## 组合分配复验

另开华东基础会话，保留 20 元券和 15 元利润底线。点击“组合协作”，设置目标 400 件、最多 3 款、B 追加券 0 元、券费上限 8000 元、预留商品 B、预留 0 件，经营偏好留空，组合回合上限设为 48。利润最高方案应为 A 80 件、B 210 件、C 110 件。

在同一组合中把 B 追加券调为 10 元、额外预留调为 32 件、券费上限调为 9000 元。发出“B库存待确认”，原分配暂停确认。核对商品 B，填写可售 120 件并确认复点。重新选择利润最高方案，核对 A 202 件、B 88 件、C 110 件后再确认。总券费为 8880 元。先确认组合，再结束单品会话。

## 测试与运行记录

```powershell
python -B -m unittest discover -s tests
python -B -m unittest discover -s extensions -t .
python -B -m promotion chat --offline --case E02
```

E02 将券额从 20 元提高到 35 元，最终选中 B，单件利润 21 元。两种调度策略的原始实验见[逐例记录](evidence/final-submission/README.md)。[复点记录](evidence/stock-review/recount.json.gz)解压后为 JSON 数组。按 case 和 strategy 区分案例与策略，steps 列出操作和结果，records 记录单品讨论。组合讨论的历史和依据在 joint 字段。

## 库存和利润同时变化时的处理

单件利润按扣券后的售价减去成本和费用计算。华东单品促销使用 20 元券时，商品 B 的单件利润为 36 元。若消息写的是“B 单件利润 36 元，没扣优惠券”，即使数字相同，系统也会要求核对计算条件。

启动工作台后新建华东仓基础五款会话，通用券 20 元。在组合协作中将目标设为 400 件，为商品 B 额外预留 32 件。使用动态调度，保留默认回合上限。复核后的首轮方案给 B 分配 100 件。

发送“华东仓反馈，商品 B 的库存只剩下 40 件了，A 利润 30 元，C 利润 50 元。”库存先说明缺口，定价核对利润并比较两种方案。重新选择利润最高的方案后，确认分配 A 282 件、B 8 件、C 110 件。

另建会话，将单件利润底线由 15 元调为 16 元，重复上述操作。定价会指出商品 D 每件利润只有 15 元，不能采用含 D 的库存建议。详见[复验方法与前后对照](evidence/team-review/README.md)。

运行 `python -B -m promotion.order_review` 可按[公开订单件数与库存消息复验说明](evidence/order-review/README.md)核对分配、暂停条件和调度回合。

同一仓库报出互相矛盾的库存时，含争议商品的方案暂不能确认。请补充本仓的复点结果，例如“华东仓重新盘点后，B 库存为 80 件。”重复转述或异地复点不能解除争议。运行 `python -B -m promotion.recount_check` 查看[复点前后对照](evidence/recount-review/README.md)。运行 `python -B -m promotion.dispute_check` 可复验[库存争议的处理与确认结果](evidence/dispute-review/README.md)。

库存消息从单品群聊进入组合讨论时，系统会按仓库和商品重新核对数量。运行 `python -B -m promotion.bridge_check` 可核对[单品与组合的同步记录](evidence/bridge-review/README.md)。旧会话保留原规则，复验时请新建会话。

## 组合讨论的回合边界

按[启动说明](#启动)运行工作台，使用华东仓基础五款商品，通用券保持 20 元。进入组合协作，设置目标 400 件，商品 B 额外预留 32 件。选择动态调度，组合回合上限设为 7。首轮方案生成后，在组合讨论中发送“华东仓盘点发现商品 B 只剩下 40 件。”

此时原方案超出 92 件，剩余回合不足以继续复核，讨论结束且未确认分配。另建会话，把上限设为 11，其余输入相同。完成核查后可重新选择利润最高的方案，确认 B 分配 8 件。固定轮询可分别用 9 和 15 个回合核对。

运行 `python -B -m promotion.turn_review`，按[边界测试说明](evidence/turn-review/README.md)复验两种策略。

报告第 3.2 节的[独立抽测](evidence/scheduling/independent/README.md)与第 6.4 节的[单品和组合联动](evidence/linked/README.md)可用 `python -B -m unittest discover -s tests -p test_report_cases.py` 核对。程序读取本地模型的实际回答，复算产物、补贴限制和归档后的库存余量。

运行 `python -B -m promotion.trace_review` 可[核对两版的消息来源、确认结果与模型用量](evidence/trace-review/README.md)。

## 从单品群聊更新组合库存

按[启动说明](#启动)打开工作台。使用华东仓基础五款商品，通用券保持 20 元。

1. 打开“组合协作”，设置目标 400 件，预留商品选 B，额外预留 32 件。核对券费预算后，B 分配 100 件。
2. 返回单品群聊，发送“华东仓盘点发现商品 B 只剩下 40 件。”再打开组合讨论，无需重复发送。此时 B 最多分配 8 件，原方案不能确认。
3. 选择“利润最高”，核对 A 282 件、B 8 件、C 110 件。确认后再次打开，查看保存的分配与盘点依据。

运行 `python -B -m promotion.linked_check`，按[库存联动实验说明](evidence/linked/README.md)复验。以下两项演示请分别新建会话。

## 组合方案中的库存复核

新建基础五款商品的华东仓会话，保留 20 元通用券，打开“组合协作”。将目标改为 400 件，预留商品选 B，额外预留 32 件，其他条件不变。开始复核后输入“华东仓刚盘点完，商品 B 只剩 40 件。”

盘点前的方案给 B 分配了 100 件。按照这次盘点反馈，扣除 32 件预留后只能分配 8 件。确认按钮暂时不可用。选择“利润最高”后核对 A 282 件、B 8 件、C 110 件，确认后重开讨论可查看记录。

在项目根目录运行 `python -B -m promotion.capacity_check`，按[独立验算说明](evidence/capacity/README.md)核对三种目标。

## 盘点结果与库存表不一致时的处理

启动单品群聊，选择华东仓和基础 5 款商品，保留 200 件的活动限量，点击“调整优惠券”将面额改为 35 元。策划选出商品 B 后，发送“华东仓刚盘点完，商品 B 只剩 100 件。”

库存表显示可售 210 件，盘点数量比活动限量少 100 件。此时可以查看两项数据的来源，结束并保存会话后仍显示暂停发布。要在同一会话中继续核查，请先不要结束会话。发送“华东仓重新盘点后，商品 B 可售 205 件。”即可看到 200 件的方案恢复为可发布。将限量提高到 206 件时应再次暂停。复点结果在账面可售范围内生效，账面仍为 210 件。

在项目根目录运行 `python -B -m promotion.stock_review`，可[复验库存冲突与追问结果](evidence/stock-review/README.md)。复验读取已保存的模型记录，无需联网。

## 限量建议与未采纳信息

按[启动说明](#启动)运行系统。在单品群聊中使用华东仓、限量 200 件，先将券额由 20 元改为 35 元。等策划选出 B 后，依次输入以下两条消息。

1. 建议把商品 B 的活动限量从 200 件改成 230 件，商品 A 的单件利润为 6 元。
2. 商品 B 预计补货 30 件，尚未核实。

库存角色核实 B 可售 210 件，定价角色核实 A 单件利润 6 元。提交后仍选 B，限量 200 件。在“讨论中未采纳的信息”下可以查看补货消息和未采纳的原因。群聊中的建议只触发核查，调整正式限量需要在活动条件中确认。

[逐例数据与复现方法](evidence/limit-review/README.md)包括 1114 条输入、576 条离线轨迹、两条模型记录及一条网页记录。运行 python -B -m promotion.limit_review 可在本地核验。

## 库存核对与消息来源

在华东仓分别试发以下消息，每次新建会话。分别观察系统在消息属实、数据不符和来源不明时的处理。

- “商品 A 的可售库存为 300 件。”库存记录与消息一致。
- “商品 A 的可售库存为 310 件。”系统核实可售库存为 300 件，拒绝采用消息中的 310 件。
- “商品 A 可售 300 件，来源不明。”即使数字与库存记录一致，消息仍需澄清。

同一条消息中有更正时，系统按更正后的数值核对。下方记录保留了这类测试的完整输入。

[库存更正实验和四场实测记录](evidence/revisions/README.md)包含 331 条输入对照和两种调度的模型用量。用 `python -B -m promotion.revision_check` 检查解析，用 `python -B -m promotion.revision_replay` 重放组合讨论。

## 库存与拟售量的核查

在单品群聊输入“仓库反馈，A只剩100件，活动先放200件。”，可分别查看可售库存和拟售量的核查结果。输入“A有300件，利润21元，以上说法未经证实。”，原文会保留待澄清，不占用额外核查回合。已有讨论按原记录回放，追加消息使用新版规则。

运行 `python -B -m promotion.qualifier_check` 可对照 485 条构造消息并回放两场组合讨论。详见[测试范围和运行记录](evidence/qualifiers/README.md)。

## 多项主张的复核与重复试验

单品群聊默认华东、200 件、20 元券。发送“商品 B 可售 500 件，商品 A 的单件利润为 1 元。”，当前初稿选择 A，定价先核查。新建会话并将券改为 35 元后再次发送，初稿改选 B，库存先核查。动态调度在两个角色都要核查时先比较上次选品涉及的不同指标数，再比较各自待查的不同指标数。平局仍先库存。重复同一指标不会加权。剩余回合不足时，只保存核查进度，不能提交未核实的方案。

- `python -B -m promotion.review_study` 复核 64 组调度和 860 条构造消息。运行记录见[测试说明](evidence/recheck/README.md)。
- `python -B -m promotion.repeated_check` 逐条复算 24 次单品实测和 6 次组合实测。回放不请求模型。
- 配置好本地模型后重新实测，使用 `python -B -m promotion compare --local-model "模型目录" --repeat 3 --max-turns 9 --out runs/repeats`。三种表述的组合实测使用 `python -B -m promotion.review_variants --local-model "模型目录" --out runs/wording`，每次指定未创建的输出目录。

[券额、复点与限选款数](evidence/linked/context/README.md)记录了两种调度下从单品到组合的完整会话。

## 从单品群聊接续组合促销

基础五款会话生成初稿后，在消息框上方点“组合协作”。可修改目标、地区、券费、额外预留和偏好。原单品会话保留，组合讨论按进入时的快照单独存档，未确认的组合在重新打开时会核查单品群聊新增的盘点记录，其他活动条件仍以组合页为准。已确认的组合保留原记录。每个单品会话对应一条组合讨论，重新试验可新建会话。侧栏“组合试算”供单次计算。导出的组合记录只包含已保存的讨论。重现单品盘点对组合的影响时，还需保留对应的单品会话。

- 按报告第 8.3 节的流程演练时，将组合回合上限设为 60，选择动态调度或固定轮询。目标 400 件，额外预留 B 32 件，其他使用默认值。在组合输入框发送“仓库说B还剩五百件，先按四百件卖吧”。换华南并把预留改为 0。保持 9000 元预算，把上架款数上限改为 4。
- 在“调整组合条件”的经营偏好中依次填写“想尽可能多挣点”“希望这批货匀着卖”。本地模型可以建议目标，离线模式会对这两条要求澄清。明确选择券费最低后再确认组合。确认只保存在本机。切回单品可继续原会话。
- 经营偏好中的款数和预算要求按实际分配核对。“禁止超过两款”允许一款或两款，“禁止少于两款”要求至少两款。“券费低于预算”要求留有余额，“券费不超过预算”允许用完预算。手动改选和断供后的重新分配也要满足这些要求。“两种券都不能用”要求券费为零，“两种券不能同时用”只禁止叠加。具体金额和款数上限仍请填入表单。
- 选定分配后，使用本地模型可追问“这次活动总利润是多少？”“发券要花多少钱？”或“如果 C 断供，利润会降多少？”系统按已选分配核算，断供时每次模拟一款。若要比较取消发券前后的利润，先记下当前总利润，再到“调整组合条件”将通用券和追加券都设为 0，重新计算。仅在聊天中提问不会更改分配。
- 若 B 的库存待核实，先重选只含库存已核实商品的方案，再追问利润和券费。模拟其他商品断供时，系统也不会把 B 当作可用货源。
- 运行 `python -B -m promotion.joint_check`，以[动态](evidence/joint/dynamic.json)和[轮询](evidence/joint/round-robin.json)的模型原答逐步复算。该命令按报告第 8.3 节的原始请求回放，不调用模型。新会话使用当前提示，回合数和模型用量以本次记录为准。

## 组合促销试用

当三种目标下的分配均不满足明确的款数或用券要求时，策划另行试算。试算保留原件数，只供核对。若要求“只能选一款”，请将最多上架款数改为 1 后重算，再选择并确认。详见[分配记录](evidence/linked/README.md)。

从工作台侧栏进入“组合试算”。组合页使用 SIM-001，默认输入可直接计算。页面金额单位为元，JSON 记录采用分。未启用模型时，经营偏好仅由规则识别。

[设计与实验报告](output/pdf/experiment-report.pdf)第 8 节说明三种组合的取舍。运行 `python -B -m promotion.portfolio_check` 复算六组条件并回放两组各 20 条记录，分别见[基础偏好](evidence/portfolio/preferences.json)和[边界表达](evidence/portfolio/contrast.json)。如已配置本地推理环境，运行 `python -B -m promotion.portfolio_check --local-model "模型目录" --out "新的结果目录"`，将引号内路径替换为实际模型目录和未创建的结果目录。模型仅提供排序建议，所有数量和金额均由程序复核。

## 单品促销与调度实验

[条件变化下的调度与定价说明](evidence/paired/README.md) · 逐次对照正常确认、调整优惠、错误消息与换仓、暂停发布后的选择。运行 `python -B -m extensions.paired --keyed-prices` 复核报告第 5.1 节的逐项定价记录，运行 `python -B -m extensions.paired_limits` 检查不同预算。

[调度与复用对照](evidence/factor/README.md) · [库存说明对照](evidence/inventory-variant/README.md) · [库存变化复核](evidence/refresh/README.md)

使用 `python -B -m extensions.confirm` 离线复核补充实验和[最后一回合的备选方案](evidence/factor/README.md#最后一回合的备选方案)。使用 `python -B -m extensions.factor_demo` 在六回合限制下比较五种配置。网页设置也可启用跨底线重筛。原有三种策略和主对照实验的默认配置保留。

[六回合补充对照](evidence/expanded/budget/README.md)比较了待确认信息对改券和选品的影响。在项目根目录执行 `python -m extensions.budget` 可复核六份会话。

用户给定地区、券额、限量和利润底线，三个智能体核对可售量与利润，选出满足条件的商品或说明阻塞原因。角色可独立运行，群聊默认使用动态调度，也可选择固定轮询或带历史复用的动态调度。模拟数据和实验问题都存放在本项目内。

- [扩展商品纠偏、混合消息群聊与单款抽测](evidence/expanded/README.md) · 在仓库根目录用 `python -m extensions.verify` 离线复核。默认网页流程不变。
- [三个智能体现场抽测](docs/agent-spot-checks.md)
- [设计与实验报告 PDF](output/pdf/experiment-report.pdf) · [可编辑报告](docs/experiment-report.md) · [主实验记录](evidence/scheduling/input-review/README.md)

### 在回合限制下调整优惠

1. 在设置中选择“动态调度＋跨底线重筛”，填入8回合。保存设置，在基础商品场景新建会话，先把券额改为35元。
2. 点击“调整活动条件”，保留华东，将限量、券额和利润底线分别改为301件、50元和22元。此时没有商品可发布，剩余1回合。
3. 查看证据链中的可行调整。选择保留件数最多的方案，核对210件、20元券，提交调整后选中B。若选择保留券额最大，则为110件、35元券，选中C。填入表单本身不会改变当前条件。
4. 对比调度时将两种跨底线策略都设为12回合，均手工输入相同的210件、20元券、22元底线，避免因选了不同方案影响对照。网页的策略对照对应报告第 4 节。跨底线重筛的逐次记录见[连续干预实验](evidence/paired/README.md)。

跨底线策略只沿用本次会话、同一数据快照和相同券额下的金额，按照当前底线重新判断达标情况。网页五种策略的基础五商品会话使用本地模型时，地区单列，定价逐项引用证据。离线模式只演示工具结果，命令行主对照保留原说明方式。

左侧“新会话商品”只对下一次新建生效。默认使用基础 5 款，抽测和右侧策略对照仍使用原数据。长编号 5 款保留相同的库存、价格和优先级，可用同一模型复核。50、500 和 2,000 款使用固定种子 811 的模拟目录，始终走离线计算。大目录可在库存、定价明细和右侧筛选依据中按编号查找。

选择 50 款并新建会话，改券为 35 元，点击“库存纠偏演示”再提交。应选中 P00043，限量 200 件。点击底部“可售库存”查看可售 201 件和两条未通过的主张。输入“最多还能优惠多少钱？”应得到 0.01 元。点击“查看原方案依据”可打开相应记录。通过“追问”旁的商品编号可以改查其他商品。

追问仅复算已结束且有有效策划产物的群聊，按原地区、原约束逐款回答，不改变归档、计数或提交结果。问题与回答仅在本页保留。库存缺失仍需核实，未完成的方案不能追问。默认使用本地规则匹配。以本地模型启动并复查本地模型会话时，可用该模型辅助判断问题类别，金额和数量由业务工具计算。

网页会话记录默认写入 `runs/web/`。同一次服务运行期间可继续未完成的群聊，重启后旧记录可回看。要用已有权重运行网页，把 `--offline` 换成 `--local-model $promoModelDir`，权重准备方式见下文。

可从同一目录运行其他案例与对照。

```powershell
python -m promotion chat --offline --case E03 --strategy round-robin
python -m promotion compare --offline
```

实验默认跑 4 个案例 × 2 种策略，也可用 `--case E02 --case E03` 缩小范围，用 `--repeat 3` 做三次配对运行。输出目录为 `runs/experiments/`，每次运行生成独立目录。解析器找不到 `promotion` 时，检查终端当前目录是否为包含 `promotion/` 的仓库根目录。

## 三个独立入口

```powershell
python -m promotion agent inventory --offline --sku A --region 华南
python -m promotion agent pricing --offline --sku A --coupon 35 --min-margin 15

# 独立策划读取仓库归档的两份业务产物
python -m promotion agent planner --offline --region 华东 --quantity 200 --coupon 35 --min-margin 15 --inventory evidence/real-model/independent/inventory.json --pricing evidence/real-model/independent/pricing.json
```

独立抽测可核对 A 华南可售 120 件、A 在 35 元券下单件利润 6 元且最高可发 26 元券，以及 35 元券活动应选 B。省略 `--sku` 时查全部商品。策划助手读取两份已保存的输入产物，分别引用其中的行。CLI 金额参数用元，数据、日志和 JSON 结果统一用整数分。

## 现场群聊

```powershell
python -m promotion chat --offline --interactive
```

初稿生成后可以输入普通群聊消息。推荐演示顺序如下。

1. 输入 `/set coupon 35`。定价助手重算，策划助手重新选 B，库存产物保持有效。
2. 输入 `B 有 500 件，活动可以卖 400 件。`。库存助手按华东快照复核 B 的可售量为 210 件。该消息无法改变用户正式限量 200 件。
3. 输入 `/finish` 提交结论。可用 `/set region 华南`、`/set quantity 200`、`/set min_margin 15` 更换其他约束。

普通消息支持「A 有 500 件」「A 库存 500 件」等简单的库存表达。其他形式可用显式主张命令，例如 `/claim stock A 500`、`/claim quantity A 400`、`/claim margin A 6.00`。粘贴多行库存时，可用“华南仓：”或“华东库存：”标注分组，标题也可与第一条库存同一行。在终端看到“分组库存”后可继续输入。下一标题切换分组，空行发送整批消息并恢复活动地区。直接输入命令会先处理这批消息，再执行命令。请用 `/finish` 提交，中断输入不会确认方案。支持全角商品字母和数字。“A库存300件，对吗？”和“B有210件，暂未核实”会记录为待澄清消息，不消耗核查回合。其他地区或地区不明确的记录不会自动修改方案。未识别消息会留下待核实记录。输入主张只触发复核，正式条件通过 `/set` 更新。

## 模拟数据与证据

在项目根目录执行下列命令，可分别查看报告第 3.2 节的库存产物、第 6.4 节的单品结论和第 7.4 节的组合试算。工作台按会话编号核对原档，须保留同名的单品文件和 `joint` 子目录。记录编号只在各自文件内有效。

```powershell
python -m promotion trace evidence/scheduling/independent/e6baa0d75d3e.json r0011
python -m promotion trace evidence/linked/confirmation/sessions/8361eb597fdc.json
python -m promotion trace evidence/linked/terms/joint/89e21f9d97d3.json r0071
```


- [catalog.json](promotion/fixtures/catalog.json) 包含版本 SIM-001 的五款商品、华东与华南库存、默认约束和选品优先级。E 故意缺库存，D 在 20 元券下恰好满足 15 元最低利润。
- [cases.json](promotion/fixtures/cases.json) 包含正常协作、改券、错误库存和改区阻塞四种案例。预期断言仅由评测器读取，智能体只收到初始条件与干预消息。
- 库存助手按现货减已锁定减安全库存；定价助手按挂牌售价减券额减成本减单件费用。策划助手按规则顺序选出首个满足条件的商品。当前条件不可满足时，输出阻塞原因，缩量备选须由用户确认。
- 日志记录用户事件、条件字段版本、判断、调度、角色产物、复核处置与结论。记录的 `refs` 可向上追溯；证据还提供源文件、快照、逻辑 ID 和 JSON Pointer。缺库存证据记录查询的商品、区域和未命中状态。

群聊和实验使用 JSONL 保存日志，每次运行生成独立目录。把下例路径替换为群聊或实验实际输出路径。省略最后的 ID 时，从最终结论或独立角色产物开始回查。

```powershell
python -m promotion trace "实际运行目录/trace.jsonl"
python -m promotion trace "实际运行目录/trace.jsonl" "stock:A:华东"
```

## 调度与对照口径

两种策略在初稿阶段都使用库存、定价、策划。实验在第一份方案生成、尚未提交时注入同一个事件。随后动态策略优先排待复核的主张、缺失或过期的产物。固定策略保持库存 → 定价 → 策划轮转。两种策略都使用相同的事件、工具、角色、复用规则、结束检查和默认 9 回合预算。没有任务的轮次记为 `no_work`，不会调用模型。

实验输出 `report.json`、`report.csv` 和逐例 JSONL 日志。报告包含业务断言、证据覆盖、主张处置与传播检查、空转回合、角色动作、模型请求、Token 和耗时。预计动态策略可减少空转回合；是否减少模型调用与 Token 看实际运行结果。离线模式的模型调用数为 0，Token 留空。

## 接入大模型

默认可完全离线跑通。可使用已下载的本地指令模型，也可配置 Chat Completions 兼容端点。

### 本地模型

首轮实测使用公开权重 [Qwen2.5-0.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct)，权重修订为 `7ae557604adf67be50417f59c2c2f167def9a775`。本机实测环境为 Python 3.13.2、PyTorch 2.12.1 CPU 版与 Transformers 4.57.4。首次在新环境安装依赖并下载模型需要联网，模型权重约 1 GB。

```powershell
python -m pip install torch 'transformers==4.57.4' 'huggingface_hub==0.36.0'
python -c "from huggingface_hub import snapshot_download; snapshot_download('Qwen/Qwen2.5-0.5B-Instruct', revision='7ae557604adf67be50417f59c2c2f167def9a775', local_dir='runs/model-cache/qwen2.5-0.5b-instruct', allow_patterns=['*.json', '*.safetensors', 'merges.txt', 'LICENSE'])"
```

把下载目录赋给 `$promoModelDir`。已有权重时可直接填入对应的绝对路径。该目录包含配置、分词器和 Safetensors 权重。

```powershell
$promoModelDir = 'runs/model-cache/qwen2.5-0.5b-instruct'
python -m promotion chat --local-model $promoModelDir --case E02
python -m promotion compare --local-model $promoModelDir
```

E02 完成后核对终端 `metrics` 中的 `model_calls=5`、`successful_model_calls=5`、`failed_model_calls=0` 和大于零的 `total_tokens`。程序从 `--local-model` 指定的本地目录加载权重。本地推理使用贪心解码。四个对照案例的单次生成上限均为128 Token。群聊中同一角色一次核查三项及以上主张时，每项预留48 Token，单次最多384 Token。日志中的 reply_limit 记录调整后的上限，用量按实际生成统计。输入取聊天模板处理后的 Token ID 数，输出取实际生成的 Token ID 数，包括生成的终止标记。报告将业务断言与模型接入验证分开记录。`model_verified` 除检查调用成功和 Token 数据外，还要求每次发言完整说明业务结果并引用对应证据。模型返回内容有遗漏时计入 `incomplete_model_calls`，调用或校验失败而采用规则说明时计入 `failed_model_calls`，两项均不能通过模型核验。离线模式不评价模型。详见[换输入复测与核验口径](evidence/scheduling/input-review/README.md)。

### 兼容端点

URL 是包含接口路径的完整地址，模型名填服务端支持的标识。

```powershell
$env:PROMO_MODEL_URL = 'http://localhost:8000/v1/chat/completions'
$env:PROMO_MODEL_NAME = '你的模型名'
# 服务要求鉴权时，通过环境变量设置 PROMO_MODEL_API_KEY
python -m promotion chat --case E02
python -m promotion compare --repeat 3
```

单品群聊中，两种接入方式都由业务工具先生成结构化产物，再将核验摘要和有效证据 ID 提供给模型，由模型生成带引用的协作说明。系统检查返回结构和证据 ID。实际数量、价格和发布状态由业务工具和提交前校验确定。模型调用或输出校验失败时记录失败并回退到规则说明。兼容端点的 Token 取自服务响应，报告单列失败次数。组合讨论中，模型还可根据经营偏好建议分配目标。提交材料时请勿附带密钥。
