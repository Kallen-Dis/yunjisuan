# 连续变更与预算边界补充验证

采用本地 Qwen2.5-0.5B-Instruct 和 SIM-001 模拟数据。模型修订为 `7ae557604adf67be50417f59c2c2f167def9a775`。同一案例的两种策略共享模型、工具、事件顺序和回合预算。主实验的四案例逐例报告见[逐例记录](../scheduling/input-review/comparison/report.csv)。

- **X01** 使用 15 回合预算。依次改券、插入缺少库存来源的 E 主张、插入跑题消息、切换区域。检查产物复用和刷新顺序、待核实状态及其证据、跑题消息零调度、当前区域的阻塞结论，以及历史主张未进入新地区结论。
- **X02** 使用 3 回合预算。初稿生成后改券，检查旧定价与策划失效、终稿标为预算耗尽，以及原库存产物仍能追溯。

## 实测结果

| 案例 | 策略 | 回合 | 模型调用 | 输入 Token | 输出 Token | 总 Token | 原始日志 | 终稿 ID |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- | --- |
| X01 | 动态调度 | 9 | 9 | 1851 | 765 | 2616 | [0518b763825a](traces/0518b763825a/trace.jsonl) | r0111 |
| X01 | 固定轮询 | 12 | 9 | 1851 | 765 | 2616 | [638d893a4aa1](traces/638d893a4aa1/trace.jsonl) | r0117 |
| X02 | 动态调度 | 3 | 3 | 656 | 253 | 909 | [0209730d8dc2](traces/0209730d8dc2/trace.jsonl) | r0050 |
| X02 | 固定轮询 | 3 | 3 | 656 | 253 | 909 | [2544996da32a](traces/2544996da32a/trace.jsonl) | r0050 |

四次运行均通过业务断言和模型调用验收，共核验 46 项逐步断言。[结构化报告](report.json)保留每个事件的输入、约束版本、调度、产物 ID、实际与预期；[原始日志校验值](trace-checksums.json)用于核对归档文件。

## 复现

```powershell
$promoModelDir = 'runs/model-cache/qwen2.5-0.5b-instruct'
python -m promotion.boundary --local-model $promoModelDir
```

离线核查业务断言可执行 `python -m promotion.boundary --offline`。逐条追溯使用 `python -m promotion trace <原始日志> <记录 ID>`。
