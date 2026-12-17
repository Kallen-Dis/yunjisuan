# 电商促销决策系统

三个智能体共同决定一次单品促销能否发布、选择哪个 SKU、券额和限量。角色可独立运行，群聊可选择动态调度或固定轮询。模拟数据和实验问题都存放在本项目内。

- [两人后续工作分工](docs/work-plan.md)
- [首轮真实模型实验与复现记录](evidence/real-model/README.md)

## 运行

需要 Python 3.10 或更高版本。项目只用标准库。在本目录运行以下命令。

```powershell
python -m promotion chat --offline --case E02
python -m promotion chat --offline --case E03 --strategy round-robin
python -m promotion compare --offline
python -m unittest discover -s tests -v
```

群聊输出含每回合的调度和角色发言。结束时给出结论 ID 与日志路径。实验默认跑 4 个案例 × 2 种策略，也可用 `--case E02 --case E03` 缩小范围，用 `--repeat 3` 做三次配对运行。

## 三个独立入口

```powershell
python -m promotion agent inventory --offline --sku A --region 华南
python -m promotion agent pricing --offline --sku A --coupon 35 --min-margin 15

# 为单独运行策划助手准备两份业务产物；保存路径须尚未存在
python -m promotion agent inventory --offline --region 华东 --save inventory-demo.json
python -m promotion agent pricing --offline --coupon 35 --min-margin 15 --save pricing-demo.json
python -m promotion agent planner --offline --region 华东 --quantity 200 --coupon 35 --min-margin 15 --inventory inventory-demo.json --pricing pricing-demo.json
```

独立抽测可核对 A 华南可售 120 件、A 在 35 元券下单件利润 6 元且最高可发 26 元券，以及 35 元券活动应选 B。省略 `--sku` 时查全部商品。策划助手读取两份已保存的输入产物，分别引用其中的行。CLI 金额参数用元，数据、日志和 JSON 结果统一用整数分。

## 现场群聊

```powershell
python -m promotion chat --offline --interactive
```

初稿生成后可以输入普通群聊消息。推荐演示顺序如下。

1. 输入 `/set coupon 35`。定价助手重算，策划助手重新选 B，库存产物保持有效。
2. 输入 `B 有 500 件，活动可以卖 400 件。`。库存助手按华东快照复核 B 的可售量为 210 件。该消息无法改变用户正式限量 200 件。
3. 输入 `/finish` 提交结论。可用 `/set region 华南`、`/set quantity 200`、`/set min_margin 15` 更换其他约束。

普通消息支持「A 有 500 件」「A 库存 500 件」等简单的库存表达。其他形式可用显式主张命令，例如 `/claim stock A 500`、`/claim quantity A 400`、`/claim margin A 6.00`。未识别消息会留下待核实记录。输入主张只触发复核，正式条件通过 `/set` 更新。

## 模拟数据与证据

- [catalog.json](promotion/fixtures/catalog.json) 包含版本 SIM-001 的五款商品、华东与华南库存、默认约束和选品优先级。E 故意缺库存，D 在 20 元券下恰好满足 15 元最低利润。
- [cases.json](promotion/fixtures/cases.json) 包含正常协作、改券、错误库存和改区阻塞四种案例。预期断言仅由评测器读取，智能体只收到初始条件与干预消息。
- 库存助手按现货减已锁定减安全库存；定价助手按挂牌售价减券额减成本减单件费用。策划助手按规则顺序选出首个满足条件的商品。当前条件不可满足时，输出阻塞原因，缩量备选须由用户确认。
- 日志记录用户事件、条件字段版本、判断、调度、角色产物、复核处置与结论。记录的 `refs` 可向上追溯；证据还提供源文件、快照、逻辑 ID 和 JSON Pointer。缺库存证据记录查询的商品、区域和未命中状态。

群聊和实验使用 JSONL 保存日志，每次运行生成独立目录。把下例路径替换为群聊或实验实际输出路径。省略最后的 ID 时，从最终结论或独立角色产物开始回查。

```powershell
python -m promotion trace "实际运行目录/trace.jsonl"
python -m promotion trace "实际运行目录/trace.jsonl" "stock:A:华东"
```

## 调度与对照口径

两种策略在初稿阶段都使用库存、定价、策划。实验在第一份方案生成、尚未提交时注入同一个事件。随后动态策略优先排待复核的主张、缺失或过期的产物。固定策略保持库存 → 定价 → 策划轮转。两种策略都使用相同的事件、工具、角色、复用规则、结束检查和默认 9 回合预算。没有任务的轮次记为 `no_work`，不会调用模型。

实验输出 `report.json`、`report.csv` 和逐例 JSONL 日志。报告包含业务断言、证据覆盖、主张处置与传播检查、空转回合、角色动作、模型请求、Token 和耗时。预计动态策略可减少空转回合；是否减少模型调用与 Token 看实际运行结果。离线模式的模型调用数为 0，Token 留空。

## 接入大模型

默认可完全离线跑通。可使用已下载的本地指令模型，也可配置 Chat Completions 兼容端点。

### 本地模型

本次实测使用公开权重 [Qwen2.5-0.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct)，权重修订为 `7ae557604adf67be50417f59c2c2f167def9a775`。本机实测环境使用 PyTorch 2.12.1 CPU 版与 Transformers 4.57.4。模型目录中需有 Safetensors 权重、配置和分词器。

```powershell
$promoModelDir = 'runs/model-cache/qwen2.5-0.5b-instruct'
python -m promotion chat --local-model $promoModelDir --case E02
python -m promotion compare --local-model $promoModelDir
```

在其他机器复现时，可用 `huggingface_hub.snapshot_download` 按权重修订取回模型文件。程序只从 `--local-model` 指定的目录加载权重。本地推理使用贪心解码，单次生成最多 128 Token；输入取聊天模板处理后的 Token ID 数，输出取实际生成的 Token ID 数，包括生成的终止标记。报告将业务断言与模型接入验证分开记录。后一项要求所有有效角色动作都有成功的模型调用及完整 Token 数据。

### 兼容端点

URL 是包含接口路径的完整地址，模型名填服务端支持的标识。

```powershell
$env:PROMO_MODEL_URL = 'http://localhost:8000/v1/chat/completions'
$env:PROMO_MODEL_NAME = '你的模型名'
# 服务要求鉴权时，通过环境变量设置 PROMO_MODEL_API_KEY
python -m promotion chat --case E02
python -m promotion compare --repeat 3
```

两种接入方式都由业务工具先生成结构化产物，再将核验摘要和有效证据 ID 提供给模型，由模型生成带引用的协作说明。系统检查返回结构和证据 ID。实际数量、价格和发布状态由业务工具和提交前校验确定。模型调用或输出校验失败时记录失败并回退到规则说明。兼容端点的 Token 取自服务响应，报告单列失败次数。提交材料时用环境变量配置密钥。
