# 组员执行清单

合并后复查可在仓库根目录运行 `python -m extensions.verify`，核对[八次复测和扩展样本](../evidence/expanded/README.md)。答辩按[十分钟脚本](defense-demo.md)操作。以下保留原阶段任务。

负责人为组员。用自己的电脑从仓库重新克隆，独立验证系统、复跑对照实验，并提交实验报告初稿。以下命令适用于 Windows PowerShell。日期按北京时间。

| 截止时间 | 交付物 |
| --- | --- |
| **2026 年 12 月 21 日前** | 独立验收记录 `verification.md`、三个角色的结果 JSON 和原始日志、网页演练记录。 |
| **2026 年 12 月 27 日前** | 真实模型的逐例 CSV、JSON、运行日志，以及 `experiment-report.md` 初稿。 |
| **2027 年 1 月 2 日前** | 完成报告校对，确认答辩对照结果和讲解分工，参加十分钟彩排。 |
| **2027 年 1 月 5 日 12:00 前** | 配合主讲人核对最终提交包。提交时间以任务书为准。 |

## 一、独立验收

- [ ] **克隆并记录版本。** 从准备放项目的父目录执行。后续命令在同一 PowerShell 窗口的仓库根目录运行。

```powershell
git clone https://github.com/Kallen-Dis/yunjisuan.git
Set-Location yunjisuan
$reviewRoot = Join-Path 'runs/teammate' (Get-Date -Format 'yyyyMMdd-HHmmss')
New-Item -ItemType Directory -Path $reviewRoot -Force | Out-Null
git rev-parse HEAD | Set-Content -Encoding utf8 "$reviewRoot/commit.txt"
python --version | Set-Content -Encoding utf8 "$reviewRoot/python-version.txt"
python -m unittest discover -s tests -v
python -m promotion chat --offline --case E02 --out "$reviewRoot/startup"
```

**通过条件**为自动化测试全部通过，E02 初稿选择 A，改为 35 元券后选择 B，限量 200 件、单件利润 21 元，终端给出日志路径。遇到失败时记录命令、环境和错误原文。

- [ ] **验证三个独立角色。** 使用与首轮独立验证不同的输入。三条命令分别产出结果 JSON 与独立日志。

```powershell
$inputs = 'evidence/real-model/independent'
python -m promotion agent inventory --offline --sku B --region 华南 --save "$reviewRoot/inventory.json" --out "$reviewRoot/agents"
python -m promotion agent pricing --offline --sku D --coupon 20 --min-margin 15 --save "$reviewRoot/pricing.json" --out "$reviewRoot/agents"
python -m promotion agent planner --offline --region 华东 --coupon 35 --min-margin 15 --quantity 211 --inventory "$inputs/inventory.json" --pricing "$inputs/pricing.json" --save "$reviewRoot/planner.json" --out "$reviewRoot/agents"
```

| 角色与输入 | 通过条件 |
| --- | --- |
| 库存与履约 · B、华南 | `output.rows.B.available=150`、`warehouse=SC`，可追溯到 `stock:B:华南`。 |
| 定价与利润 · D、20 元券、利润底线 15 元 | `pay_price=6500`、`margin=1500`、`eligible=true`，依据包含 `product:D`。JSON 金额以分为单位。 |
| 活动策划 · 华东、35 元券、211 件 | `status=blocked`、`sku=null`，备选为 B 的 210 件且 `requires_approval=true`，E 库存待核实。日志只有一次策划角色独立调度，并引用两份输入产物。 |

从 JSON 读取实际日志位置再回查。默认从该日志的最终产物开始。

```powershell
foreach ($role in @('inventory', 'pricing', 'planner')) {
    $record = Get-Content -LiteralPath "$reviewRoot/$role.json" -Raw -Encoding UTF8 | ConvertFrom-Json
    python -m promotion trace $record.trace $record.artifact_id
}
```

- [ ] **演练网页。** 打开终端显示的本地地址。先在右上方抽测任一角色，再新建对话，依次执行 **改券重调度 → 确认 35 元 → 库存纠偏 → 提交方案**，最后查看右栏的证据链和策略对照。操作完成后按 Ctrl+C 返回终端。

```powershell
python -m promotion.web --offline --out "$reviewRoot/web"
```

**通过条件**为改券后选 B，错误的 500 件库存和 400 件限量均被拒绝，终稿仍为 200 件。证据链能打开 `stock:B:华东` 并看到实际可售 210 件。策略对照能显示四个归档案例并点开任意一个日志。将以上各项的实际结果及记录路径写入 `verification.md`。

## 二、真实模型配对复跑

- [ ] **准备同一版本的模型。** 首轮使用 Qwen2.5-0.5B-Instruct 修订 `7ae557604adf67be50417f59c2c2f167def9a775`。首次下载约 1 GB。已有同一修订的权重时，把 `$promoModelDir` 赋为现有目录并从环境记录命令开始。

```powershell
$promoModelDir = 'runs/model-cache/qwen2.5-0.5b-instruct'
python -m pip install torch 'transformers==4.57.4' 'huggingface_hub==0.36.0'
python -c "from huggingface_hub import snapshot_download; snapshot_download('Qwen/Qwen2.5-0.5B-Instruct', revision='7ae557604adf67be50417f59c2c2f167def9a775', local_dir='runs/model-cache/qwen2.5-0.5b-instruct', allow_patterns=['*.json','*.safetensors','merges.txt','LICENSE'])"
python -c "import platform, torch, transformers; print(platform.platform()); print(platform.python_version()); print('torch', torch.__version__, 'transformers', transformers.__version__, 'CUDA', torch.cuda.is_available())" | Set-Content -Encoding utf8 "$reviewRoot/model-environment.txt"
python -m promotion chat --local-model $promoModelDir --case E02 --out "$reviewRoot/model-smoke"
```

**通过条件**为 E02 选择 B，`model_calls=5`、`successful_model_calls=5`、`failed_model_calls=0`，且 `total_tokens` 大于 0。记录模型修订、CPU 或 GPU、Python 和依赖版本。

- [ ] **跑完整配对。** 默认先完成一轮，四个案例各跑动态调度和固定轮询，共 **8 条结果**。时间允许时在单独目录扩展为三轮，共 **24 条结果**。报告写明采用哪一次运行和实际轮数。

```powershell
$experimentOut = "$reviewRoot/experiments"
python -m promotion compare --local-model $promoModelDir --repeat 1 --max-turns 9 --out $experimentOut
```

扩展复跑使用以下命令。要检查这组结果，在核对命令前保留这里设置的 `$experimentOut`。

```powershell
$experimentOut = "$reviewRoot/experiments-repeat3"
python -m promotion compare --local-model $promoModelDir --repeat 3 --max-turns 9 --out $experimentOut
```

- [ ] **核对每轮结果和证据。** 两种策略用同一模型、案例、工具、干预时机和 9 回合预算。案例及干预见[案例配置](../promotion/fixtures/cases.json)。

```powershell
$run = Get-ChildItem -LiteralPath $experimentOut -Directory -Filter 'experiment-*' |
    Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1
if (-not $run) { throw '未找到配对复跑目录' }
$report = Import-Csv -LiteralPath (Join-Path $run.FullName 'report.csv')
$report | Format-Table iteration, case, strategy, passed, model_verified, turns, model_calls, total_tokens
$report | Group-Object iteration, case | Format-Table Name, Count
$report | Where-Object { $_.passed -ne 'True' -or $_.model_verified -ne 'True' } |
    Select-Object iteration, case, strategy, failures, failed_model_calls, trace
foreach ($row in $report) {
    if (-not (Test-Path -LiteralPath (Join-Path $run.FullName $row.trace))) {
        throw "缺少日志 $($row.trace)"
    }
}
$example = $report | Where-Object { $_.case -eq 'E03' -and $_.strategy -eq 'dynamic' } | Select-Object -First 1
python -m promotion trace (Join-Path $run.FullName $example.trace) $example.final_record
```

**通过条件**为每个 `iteration + case` 都有 `dynamic` 和 `round-robin` 各一条。逐例确认 `passed=True`、`model_verified=True`、`evidence_valid=evidence_total`，输入与输出 Token 均有值，日志文件可读。E01、E02、E03 的预期终稿依次是 A、B、A，均限量 200 件。E03 应有两项主张被处置，且 `error_propagated=False`。E04 应阻塞发布，已知库存上限 150 件，E 库存仍待核实。复跑命令返回非零或有断言失败时，保留该次完整目录，记录失败原因和后续复跑目录。

## 三、写报告并交接

- [ ] **独立验收记录 `verification.md`。** 每个角色记录实际输入、预期、实际输出、是否通过及证据路径。附克隆版本、网页演练结果和发现的问题。
- [ ] **实验报告 `experiment-report.md`。** 写明实验问题、模型修订、运行环境、案例和干预、停止预算、实际执行轮数以及通过标准。逐例列出两种策略的结果、证据覆盖、纠偏效果、调度回合、模型调用和输入／输出 Token。每一行附运行 ID 和原始日志路径。
- [ ] **分析结果和局限。** [首轮报告](../evidence/real-model/comparison/report.csv)中，两组各 18 次模型调用、5,492 Token，动态调度少 3 个空转回合。用本次实测数据说明是否复现，区分调度回合与真实模型调用。写明模拟数据、样本范围、失败情况及其影响。
- [ ] **交完整归档。** 将两份 Markdown 写入本次 `$reviewRoot`。保留三个独立产物与原始日志、网页演练记录、版本和环境记录、实际实验目录及其中的 `report.csv`、`report.json` 和 `traces/`。向主讲人交接时保留原有目录层级。
- [ ] **彩排实验段。** 按[十分钟答辩脚本](defense-demo.md)负责 07:10–09:00 的实验部分，能够说明公平对照口径，并现场打开 E03 的结论、纠偏和证据。

归档命令会生成一个包含本次复现材料的 ZIP。模型缓存位于独立目录。

```powershell
Compress-Archive -Path "$reviewRoot/*" -DestinationPath "$reviewRoot.zip"
```
