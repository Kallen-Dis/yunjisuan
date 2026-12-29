# 独立抽测原始记录与早期四案例对照

[设计与实验报告](../../output/pdf/experiment-report.pdf)第 3.2 节采用[工作台独立抽测](../scheduling/independent/README.md)，共用 337 Token。

本目录 `independent/` 保存早期的三次抽测，业务断言均通过，模型调用均成功，共用 663 Token。库存日志 [14d4d9dd4b72](independent/traces/14d4d9dd4b72/trace.jsonl) 的 `r0011` 记录了华南 B 可售 150 件，但 `r0012` 的模型发言只有“核验结论”，按当前标准缺少商品、地区和件数。相同输入下，另一次[三个角色的模型说明核验](../scheduling/final-check/README.md)均通过，原始记录见 [after](../scheduling/final-check/after/)。

本目录 `comparison/` 保存早期四案例对照，每种策略各用 5,492 Token。[报告第 4 节的逐例记录](../scheduling/input-review/comparison/report.csv)来自另一组实测，每种策略各用 4,212 Token。两组实验中，动态调度和固定轮询的模型用量在各自版本内相同。

- [独立验收索引](independent/verification.json)列出预期、实际、通过状态、模型用量和对应日志。单项产物为[库存](independent/inventory.json)、[定价](independent/pricing.json)和[策划](independent/planner.json)。
- [对照 CSV](comparison/report.csv)与[对照 JSON](comparison/report.json)列出逐例回合、调用数、Token、证据覆盖和纠偏。按其中的 `trace` 路径从 `comparison/` 找到原始日志，用 `final_record` 定位结论。
- [原始日志校验值](trace-checksums.json)列出 11 个 JSONL 文件的 SHA-256。文件内容与实际运行生成的日志一致。
- [本目录运行环境](environment.json) · [早期实测](../real-model/README.md) · [组员异机验收](https://github.com/Kallen-Dis/yunjisuan/pull/1) · [报告源稿](../../docs/experiment-report.md)

从仓库根目录可按以下命令，以相同输入重新抽测三个角色。当前代码会核查模型说明是否完整，模型原文和用量可能与早期记录不同。权重安装方法与固定模型修订见[项目说明](../../README.md)。

```powershell
$promoModelDir = 'runs/model-cache/qwen2.5-0.5b-instruct'
$inputs = 'evidence/real-model/independent'
python -m promotion agent inventory --local-model $promoModelDir --sku B --region 华南
python -m promotion agent pricing --local-model $promoModelDir --sku D --coupon 20.01 --min-margin 15
python -m promotion agent planner --local-model $promoModelDir --region 华东 --coupon 35 --min-margin 15 --quantity 211 --inventory "$inputs/inventory.json" --pricing "$inputs/pricing.json"
```

实际生成的独立产物路径和日志在终端输出。要单独复跑四案例配对，可执行 `python -m promotion compare --local-model $promoModelDir --repeat 1 --max-turns 9`。
