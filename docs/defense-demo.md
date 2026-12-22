# 十分钟答辩演示脚本

答辩前在仓库根目录运行 `python -m promotion.web --offline`，打开 `http://127.0.0.1:8765`。准备[正式报告](../output/pdf/experiment-report.pdf)第 7 节、附录 B 和[四案例复测](../evidence/scheduling/input-review/README.md)。主讲操作网页并讲业务与证据，组员演示历史复用并讲实验。老师抽测时可任选角色与输入。

现场网页使用 `--offline` 运行实际业务、调度与证据逻辑。讲到模型调用和 Token 时切换到归档的 Qwen2.5 真实模型结果。提前打开 PowerShell，备好后文的终端操作。

## 00:00–00:50 · 问题与角色

**主讲**：“系统为单品促销选定商品和限量，条件包括地区、优惠券和最低利润。库存智能体提供可售量，定价智能体核算利润，策划智能体用两份产物判断哪个方案可以发布。现场演示使用 SIM-001 的五款模拟商品。”

## 00:50–02:30 · 教师现场抽测

点击右上**智能体抽测**。请老师任选一个智能体并更换输入。运行前说出验收值，运行后在右栏展示产物与证据。三个备选输入如下，现场任选一个，老师追问时再切角色。[抽测命令与可换输入](agent-spot-checks.md)

| 角色 | 输入 | 预期 |
| --- | --- | --- |
| 库存 | B、华南 | SC 仓可售 150 件 |
| 定价 | D、20.01 元券、利润底线 15 元 | 单件利润 14.99 元，低于门槛 0.01 元 |
| 策划 | 华东、35 元券、211 件、利润底线 15 元 | 阻塞发布，B 的 210 件备选待批准。改成 210 件时可选 B |

## 02:30–05:10 · 完整群聊与纠偏

切回左侧群聊。初稿为 A、200 件、20 元券、单件利润 21 元。点击**改券重调度**并确认 35 元，等候选品变成 B。点击**库存纠偏**，展开两条处置，再点**提交方案**。核对“已提交 B”、限量 200 件、单件利润 21 元。

**主讲**：“券额变化后，定价先重算，策划改选 B，库存产物继续有效。收到错误库存主张后，库存助手查到 B 在华东只有 210 件。500 件库存和 400 件限量都经核查拒绝，正式方案保留 200 件。”

若网页演示受阻，可用同一流程的终端入口。每次等助手输出后再录入下一行。

```powershell
python -m promotion chat --offline --strategy dynamic --interactive --out runs/defense/chat
```

在 `群聊>` 依次输入三行。

```text
/set coupon 35
B 有 500 件，活动可以卖 400 件。
/finish
```

## 05:10–06:20 · 从结论回查证据

右侧点**证据链**，以终稿的**库存依据**打开 `stock:B:华东`。显示可售量的计算 `250 − 30 − 10 = 210`，再回到**纠偏依据**核对两条拒绝记录。指出策划产物引用库存与定价产物，条件变更和主张处置也各自留痕。使用终端时，可用刚生成的日志执行同样的追溯。

```powershell
$trace = Get-ChildItem -LiteralPath 'runs/defense/chat' -Filter 'trace.jsonl' -File -Recurse |
    Sort-Object LastWriteTimeUtc -Descending |
    Select-Object -First 1 -ExpandProperty FullName
$records = Get-Content -LiteralPath $trace -Encoding UTF8 | ForEach-Object { $_ | ConvertFrom-Json }
$final = $records | Where-Object kind -eq 'final' | Select-Object -Last 1
$inventory = $final.data.artifact_ids.inventory
$plan = $records | Where-Object id -eq $final.data.artifact_ids.planner
[pscustomobject]@{
    DraftInventory = $final.data.draft_artifact_ids.inventory
    FinalInventory = $inventory
    PlannerCitesInventory = $plan.refs -contains $inventory
}
$records | Where-Object kind -eq 'resolution' |
    ForEach-Object data | Format-Table metric, claimed, verified, status, proof
python -m promotion trace $trace $final.data.judgments.stock
```

## 06:20–07:35 · 历史结果复用

组员点右上**设置**，选择**动态调度＋历史复用**，保存后点**新建会话**。新会话初稿选 A。用**改券重调度**先改到 35 元，再改回 20 元，展示 A → B → A。右栏点**复用定价与利润**记录，查看原始产物和重新绑定的约束。

**组员**：“同一次会话恢复到 20 元时，已有定价可以通过输入和快照校验。系统恢复该产物，再调策划。本例归档实测少一次模型调用、少 314 Token。” [改券对照原始日志](../evidence/scheduling/README.md)

## 07:35–08:30 · 真实模型对照结果

组员在右侧点**策略对照**，展示原报告每组 5,492 Token，点击**查看优化版复测**，展示每组 4,212 Token。展开 E02 的**查看记录**，展示改券后调度与终稿。四个案例各跑一次，每个案例的两种策略使用相同模型、输入、干预顺序和 9 回合预算。

**组员**：“优化版八次运行全部通过，每种策略核验了 13 项关键证据。和原报告相比，每种策略的 Token 降了 23.3%。只比较优化版内的两种策略，动态调度 18 回合，固定轮询 21 回合，两组都是 18 次模型调用。动态调度省下的是 3 个空转回合。” [逐例复测](../evidence/scheduling/input-review/comparison/report.csv)

## 08:30–09:10 · 扩展商品的纠偏验证

组员切到报告第 9 页 B.3。终端运行 `python -m extensions.mixed --inspect evidence/expanded/mixed/final`，展示真实模型归档的复核结果。现场不重新加载模型。

**组员**：“把商品编号换成字母加五位数字，原版虽然仍选对了商品，却把四项主张都标为待澄清。这次可售 210 件属实，211 件限量超过库存，利润少报了一分钱，另一款商品的库存缺失也不能当成零。调整前 8 次模型说明只有 1 次完整，调整后 8 次都通过，限量仍为 200 件。” [原始记录与复测](../evidence/expanded/README.md)

## 09:10–10:00 · 总结与追问

**主讲**：“业务计算和发布条件由可复算的数据与规则支撑，模型生成带证据引用的说明。证据链可以从最终方案查回上游产物、输入更改和纠偏动作。主实验有四个模拟案例，扩展样本另做了接口测试和单款抽测，生产环境还需要验证真实库存更新和更丰富的业务条件。”

现场若需检查已提交的方案，可回到会话底部点击“可售库存”“单件利润”或“选品理由”，再展开原方案依据。可选演示时，左侧选 50 款并新建会话，改券到 35 元，库存纠偏后提交。选择 P00043，核对可售 201 件，最多再优惠 0.01 元。新的场景不改变已保存的基础会话。大目录使用离线复算。

如遇追问，优先用日志回答。老师问改券后为什么不用重查库存时，展示初稿和终稿相同的库存产物 ID。老师问错误信息如何处置时，展示 `resolution` 对应的 `claimed`、`verified`、`status` 和 `proof`。

如需展示待确认消息对后续调度的影响，执行 `python -m extensions.budget`，查看[六回合对照](../evidence/expanded/budget/README.md)。该实验使用单独设置的预算，网页主流程仍为24回合。

若老师追问“连续更改、未知来源或预算耗尽时会怎样”，打开[评分项证据索引](defense-evidence-map.md)。X01 展示地区切换前后哪些判断仍有效，X02 展示预算耗尽后阻塞发布。现场可直接查看已归档的补充日志。

### 可选演示 · 在同一群聊接续组合任务

如展示组合协作，用以下内容替换 07:35–09:10。会前准备一条默认基础会话，保留原稿中的单项抽测和完整单品群聊。

- 07:35–07:55　展示报告第 7 节，单品主对照共少 3 个空转回合，两边模型用量相同。
- 07:55–08:20　从默认单品初稿点“组合协作”。改为 400 件，B 预留 32 件。初稿的 B 超出库存，券费也超支。展示库存和定价各自提出的替代分配及其依据。
- 08:20–08:40　发送“仓库说B还剩五百件，先按四百件卖吧”。可用量只有 178 件，两项主张各自留下处置记录。
- 08:40–09:10　换华南并取消额外预留，展示暂停结果。试算 4 款，选择券费最低，确认 400 件、8400 元券费。切回单品会话。模型偏好分流可用[实测记录](../evidence/joint/dynamic.json)说明。

组合阶段的 45 和 27 回合对应报告中“组合群聊”一节包含两次经营偏好的完整流程。现场缩短版省去两次偏好输入，回合数需按现场记录说明。
