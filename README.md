# 促销决策系统 · 单品方案

在项目目录运行 `python -B -m promotion.web --offline --port 8766`，浏览器打开 http://127.0.0.1:8766/ 。本地模型使用 `--local-model 模型目录` 替换 `--offline`。

库存、定价和策划三个角色共同选择一款商品。默认华东仓、200 件、20 元券、单件利润至少 15 元，动态调度，24 回合。先将券额调至 35 元，再发送“华东仓刚盘点完，商品 B 只剩 100 件。”提交时核对库存冲突与发布状态。库存表保持原值。

保留单品纠偏、证据追溯、五种网页调度策略、回合预算、商品追问与扩展目录。此方案不提供组合试算或组合讨论。

单品实验见 [实验记录](docs/experiment-report.md)。运行测试可使用 `python -B -m unittest discover -s tests` 和 `python -B -m unittest discover -s extensions -t .`。
