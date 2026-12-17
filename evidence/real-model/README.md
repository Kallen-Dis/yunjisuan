# 首轮真实模型实测

本目录保存本地 Qwen2.5-0.5B-Instruct 在 CPU 上的真实推理记录。模型版本、环境和运行方式见[项目说明](../../README.md)。数据来自项目内的模拟商品和案例。

- [独立验证记录](independent/verification.json)包含三个角色的输入产物、业务校验结果、模型调用及原始日志。
- [对照报告 CSV](comparison/report.csv)和[对照报告 JSON](comparison/report.json)对应同一轮配对实测。四个案例分别运行动态调度和固定轮询，八轮均通过。
- 两种策略各完成 18 次模型调用，输入 3,893 Token，输出 1,599 Token。动态策略合计 18 回合，固定轮询合计 21 回合。

从仓库根目录运行以下命令，可回查错误库存案例的最终方案和所用证据。逐例日志路径见对照报告中的 `trace` 字段。

```powershell
python -m promotion trace 'evidence/real-model/comparison/traces/1e93caa59e1d/trace.jsonl'
```
