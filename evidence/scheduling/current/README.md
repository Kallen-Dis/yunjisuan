# 连续改券与历史复用

报告第 5.4 节的四个场景均使用 SIM-001 和本地 Qwen2.5-0.5B-Instruct。每种策略各运行一次，上限 15 回合。固定轮询和动态调度均不复用已被替换的产物。第三组允许在同一会话内找回条件匹配的历史产物。表中点击用量可查看各次的原始日志。

| 案例 | 固定轮询 Token | 动态调度 Token | 启用复用的动态调度 Token | 动态调度调用次数（停用 → 启用） |
| --- | ---: | ---: | ---: | ---: |
| R01 恢复原券额 | [1629](round-robin/590e71a0b6ed/trace.jsonl) | [1629](dynamic/03bb7265384d/trace.jsonl) | [1357](reuse/f7457a70cf7d/trace.jsonl) | 7 → 6 |
| R03 同时恢复地区和券额 | [2207](round-robin/4e30c7e01e18/trace.jsonl) | [2207](dynamic/65d8fb9ad44b/trace.jsonl) | [1634](reuse/9cf46d1981c7/trace.jsonl) | 9 → 7 |
| R04 不同商品的相同限量 | [1088](round-robin/6f3c0d1ea3e6/trace.jsonl) | [1088](dynamic/f1dc8766a0e7/trace.jsonl) | [1088](reuse/c7430d62be3c/trace.jsonl) | 5 → 5 |
| R05 恢复券额并提高利润底线 | [1633](round-robin/3de7692cf890/trace.jsonl) | [1633](dynamic/a32d1d2610ca/trace.jsonl) | [1633](reuse/ad6925586962/trace.jsonl) | 7 → 7 |
| 合计 | 6557 | 6557 | 5712 | 28 → 25 |

R01 恢复原券额时复用定价，少调用一次模型，节省 272 Token。R03 同时恢复地区与券额，复用库存和定价，少调用两次，节省 573 Token。R04 核查不同商品，R05 的最低利润由 15 元升至 22 元，都不满足复用条件。四例合计节省 845 Token，降幅为 12.9%。

[逐例结果](results.csv)中的 passed 表示业务判断和纠偏结果符合预期。R03 恢复华东配送时，固定轮询和未启用复用的动态调度各有一次库存说明未通过校验。两份日志的 `r0096` 记录校验失败，`r0098` 为系统根据库存记录生成的说明。每次请求的 203 个输入和 98 个输出 Token 均计入成本。三组均先选 A，改为华南配送并提高券额后暂停，恢复原条件后重选 A。

| 策略 | 回合 | 模型调用 | 说明未通过校验 | 输入 Token | 输出 Token |
| --- | ---: | ---: | ---: | ---: | ---: |
| 固定轮询 | 33 | 28 | 1 | 4389 | 2168 |
| 动态调度 | 28 | 28 | 1 | 4389 | 2168 |
| 动态调度与历史复用 | 25 | 25 | 0 | 3848 | 1864 |

## 按日志核算

在项目根目录运行以下命令。第一条检查已有记录。第二条加载本地模型，在新目录生成三组原始记录，第三条核对这次运行。模型路径按实际安装位置填写，输出目录须为新目录。

```powershell
python -B -m promotion.score evidence/scheduling/current round-robin dynamic reuse
python -B -m promotion.trials --local-model runs/model-cache/qwen2.5-0.5b-instruct --out runs/history-check/model
python -B -m promotion.score runs/history-check model
```
