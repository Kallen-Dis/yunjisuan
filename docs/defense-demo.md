# 十分钟答辩演示脚本

如在浏览器演示，按[网页答辩 Demo](../README.md#网页答辩-demo)启动工作台。使用右上的**智能体抽测**完成教师抽测，中栏依次点击**改券重调度**、**库存纠偏**和**提交方案**，在右栏打开**证据链**和**策略对照**。以下终端步骤提供相同的演示路径与讲解顺序。

仓库根目录提前打开两个 PowerShell 窗口。第一个用于抽测和群聊，第二个打开证据追溯命令与提交版实测报告。现场流程使用 `--offline` 运行同一套业务、调度与证据逻辑。模型调用与 Token 采用仓库归档的 Qwen2.5 实测结果，避免在十分钟讲解中等待推理。

## 00:00–00:50 · 问题与角色

**主讲**：“系统为单品促销选定商品和限量，条件包括地区、优惠券和最低利润。库存智能体提供可售量，定价智能体核算利润，策划智能体用两份产物判断哪个方案可以发布。所有商品使用 SIM-001 模拟数据。”

## 00:50–02:30 · 教师现场抽测

打开[三个智能体现场抽测](agent-spot-checks.md)，请老师任选一个智能体并在支持范围内更换输入。运行前说出按哪一项通过条件判断。运行后指出 `output` 中的值、`artifact_id` 和 `trace`，并解释它们如何支持你的判断。

如果抽到策划，用归档的华东库存与 35 元券定价产物，可将原计划 200 件改成 210 或 211 件。210 件应选 B。211 件应被阻塞，B 的 210 件仅作为需批准的备选。

## 02:30–05:10 · 完整群聊与纠偏

在第一个窗口运行以下命令。

```powershell
python -m promotion chat --offline --strategy dynamic --interactive --out runs/defense/chat
```

先指给老师看初稿 A、200 件、20 元券、单件利润 21 元。随后依次在 `群聊>` 中输入以下三行，每次等助手输出后再继续。

```text
/set coupon 35
B 有 500 件，活动可以卖 400 件。
/finish
```

**主讲**：“改券后系统先让定价助手重算，再请策划助手改选 B，库存产物可以复用。收到错误库存消息后，系统让库存助手复核。B 在华东只可售 210 件，500 件库存和 400 件限量都经核对被拒绝。系统最后保留正式限量 200 件，B 单件利润 21 元。”

指出实际的调度顺序和最终 `status=ready`、`sku=B`、`quantity=200`。记录终端 `trace` 给出的文件位置。答辩时如果来不及逐行输入，可在终端直接执行同一流程的录入命令。

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
@('/set coupon 35', 'B 有 500 件，活动可以卖 400 件。', '/finish') |
    python -m promotion chat --offline --strategy dynamic --interactive --out runs/defense/chat
```

## 05:10–07:10 · 从结论回查证据

在第二个窗口用刚生成的日志执行下列命令。它优先选取指定演示目录中最近生成的日志。现场可把第一行的定位方式换成终端输出的实际路径。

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

**主讲**：“库存产物在初稿和终稿的 ID 相同，策划产物的引用里包含这个 ID。终稿的库存判断可以定位到 `stock:B:华东`，对应模拟商品表的 `/stock/1`，250 件现货扣除 30 件已锁定和 10 件安全库存，等于 210 件。复核表保留了 500 和 400 两条主张的处置状态。E 缺少库存快照，仍待核实。”

如果老师问何时停止，说明现场输入 `/finish` 后会在当前约束下校验方案。达到调度预算且仍有待办时，输出阻塞原因并保留已有记录。

## 07:10–09:00 · 真实模型对照结果

由组员打开[提交版实测 CSV](../evidence/final-submission/comparison/report.csv)。说明每例给两种策略相同的模型、工具、约束、干预和停止条件。四个案例各跑一次，两种策略共八轮。

**组员**：“八轮均通过，每种策略 13 项关键判断的证据都核验成功。动态调度 18 回合，固定轮询 21 回合，两种策略各调用模型 18 次，各用 5,492 Token。固定轮询的空转回合按同一口径跳过模型调用，所以这个原型的收益是减少调度空转。错误库存案例中的两项主张都被处置，最终方案也没有采用错误值。”

## 09:00–10:00 · 总结与追问

**主讲**：“业务计算和发布条件由可复算的数据与规则支撑，模型生成带证据引用的说明。证据链可以从最终方案查回上游产物、输入更改和纠偏动作。实测范围是四个模拟案例，生产环境还需要验证真实库存更新和更丰富的业务条件。”

如遇追问，优先用日志回答。老师问改券后为什么不用重查库存时，展示初稿和终稿相同的库存产物 ID。老师问错误信息如何处置时，展示 `resolution` 对应的 `claimed`、`verified`、`status` 和 `proof`。

若老师追问“连续更改、未知来源或预算耗尽时会怎样”，打开[评分项证据索引](defense-evidence-map.md)。X01 展示地区切换前后哪些判断仍有效，X02 展示预算耗尽后阻塞发布。现场可直接查看已归档的补充日志。
