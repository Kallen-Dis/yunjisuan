# 十分钟答辩演示脚本

答辩前在仓库根目录运行 `python -m promotion.web --offline`，打开 `http://127.0.0.1:8765`。准备[正式报告](experiment-report.md)第 4 节和[四案例复测](../evidence/scheduling/input-review/README.md)。主讲操作网页并讲业务与证据，组员演示历史复用并讲实验。老师抽测时可任选角色与输入。

现场网页使用 `--offline` 运行实际业务、调度与证据逻辑。讲到模型调用和 Token 时切换到归档的 Qwen2.5 真实模型结果。提前打开 PowerShell，备好后文的终端操作。

## 00:00–00:50 · 问题与角色

**主讲**：“系统为单品促销选定商品和限量，条件包括地区、优惠券和最低利润。库存智能体提供可售量，定价智能体核算利润，策划智能体用两份产物判断哪个方案可以发布。所有商品使用 SIM-001 模拟数据。”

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

## 07:35–09:10 · 真实模型对照结果

组员在右侧点**策略对照**，确认标题为“主实验 · 报告第 4 节”，每种策略均为 4,212 Token。展开 E02 的**查看记录**，展示改券后调度与终稿。四个案例各跑一次，每个案例的两种策略使用相同模型、输入、干预顺序和 9 回合预算。

**组员**：“八次运行全部通过，每种策略核验了 13 项关键证据。动态调度 18 回合，固定轮询 21 回合，两组都是 18 次模型调用。动态调度省下的是 3 个空转回合。” [逐例复测](../evidence/scheduling/input-review/comparison/report.csv)

## 09:10–10:00 · 总结与追问

**主讲**：“业务计算和发布条件由可复算的数据与规则支撑，模型生成带证据引用的说明。证据链可以从最终方案查回上游产物、输入更改和纠偏动作。实测范围是四个模拟案例，生产环境还需要验证真实库存更新和更丰富的业务条件。”

如遇追问，优先用日志回答。老师问改券后为什么不用重查库存时，展示初稿和终稿相同的库存产物 ID。老师问错误信息如何处置时，展示 `resolution` 对应的 `claimed`、`verified`、`status` 和 `proof`。

若老师追问“连续更改、未知来源或预算耗尽时会怎样”，打开[评分项证据索引](defense-evidence-map.md)。X01 展示地区切换前后哪些判断仍有效，X02 展示预算耗尽后阻塞发布。现场可直接查看已归档的补充日志。

### 复点操作备查

在基础五款场景新建会话，使用华东仓、限量 200 件、最低单件利润 15 元和 24 回合。将优惠券由 20 元调到 35 元，选品应从 A 变为 B。

1. 发送“华东仓刚盘点完，商品 B 只剩 100 件。”此时暂停发布。保留当前会话，先不要点“结束并保存”。
2. 在暂停提示下核对华东仓和商品 B，填入 205，点击“确认复点”。也可以发送“华东仓商品 B 复点后可售 205 件。”两种操作都由库存助手核查。此时 200 件的方案恢复可提交，库存表仍为 210 件。
3. 将限量提高到 206 件，核对缺口为 1 件。再改为 211 件，确认备选限量为 205 件。批准缩量并提交，重新打开归档核对结果。

仅填写已经核实的可售件数。输入数量不足时继续暂停，超过账面上限时先核对库存记录。回合耗尽后需保存并新建会话。
