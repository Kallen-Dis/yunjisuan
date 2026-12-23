# 本次提交实测与证据

本目录归档本次重新执行的三个独立抽测及四个案例的八次真实模型对照。模型和运行环境见[环境记录](environment.json)，更早的首轮对照见[历史实测](../real-model/README.md)。本次记录来自当前项目环境，组员的异机验收保留在[验收 PR](https://github.com/Kallen-Dis/yunjisuan/pull/1)中。

- [独立验收索引](independent/verification.json)列出预期、实际、通过状态、模型用量和对应日志。单项产物为[库存](independent/inventory.json)、[定价](independent/pricing.json)和[策划](independent/planner.json)。
- [对照 CSV](comparison/report.csv)与[对照 JSON](comparison/report.json)列出逐例回合、调用数、Token、证据覆盖和纠偏。按其中的 `trace` 路径从 `comparison/` 找到原始日志，用 `final_record` 定位结论。
- [原始日志校验值](trace-checksums.json)列出 11 个 JSONL 文件的 SHA-256。文件内容与实际运行生成的日志一致。
- [提交版 PDF](../../output/pdf/experiment-report.pdf)与[可编辑报告](../../docs/experiment-report.md)从上述实测数据汇总。

从仓库根目录可用以下命令复现本次三个独立抽测。权重安装方法与固定模型修订见[项目说明](../../README.md)。

```powershell
$promoModelDir = 'runs/model-cache/qwen2.5-0.5b-instruct'
$inputs = 'evidence/real-model/independent'
python -m promotion agent inventory --local-model $promoModelDir --sku B --region 华南
python -m promotion agent pricing --local-model $promoModelDir --sku D --coupon 20.01 --min-margin 15
python -m promotion agent planner --local-model $promoModelDir --region 华东 --coupon 35 --min-margin 15 --quantity 211 --inventory "$inputs/inventory.json" --pricing "$inputs/pricing.json"
```

实际生成的独立产物路径和日志在终端输出。要单独复跑四案例配对，可执行 `python -m promotion compare --local-model $promoModelDir --repeat 1 --max-turns 9`。
