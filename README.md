# 电商促销决策系统

三个智能体共同决定一次单品促销能否发布、选择哪个 SKU、券额和限量。角色可独立运行，群聊默认使用动态调度，也可选择固定轮询或带历史复用的动态调度。模拟数据和实验问题都存放在本项目内。

- [调度优化前后对比、纠偏核验和逐例日志](evidence/scheduling/README.md)
- [两人后续工作分工](docs/work-plan.md)
- [组员执行清单](docs/teammate-checklist.md)
- [三个智能体现场抽测](docs/agent-spot-checks.md)
- [十分钟答辩演示脚本](docs/defense-demo.md)
- [首轮真实模型实验与复现记录](evidence/real-model/README.md)
- [提交版设计与实验报告 PDF](output/pdf/experiment-report.pdf) · [可编辑报告](docs/experiment-report.md) · [原版实测](evidence/final-submission/README.md) · [优化版实测](evidence/scheduling/input-review/README.md)
- [评分项答辩证据](docs/defense-evidence-map.md) · [连续变更与预算边界补充验证](evidence/boundary-validation/README.md)

## 从仓库克隆到启动

需要 Git 和 Python 3.10 或更高版本。在 Windows PowerShell 中进入准备存放项目的目录，然后执行以下命令。离线运行只需要 Python 标准库。

```powershell
git clone https://github.com/Kallen-Dis/yunjisuan.git
Set-Location yunjisuan
python --version
python -m unittest discover -s tests -v
python -m promotion chat --offline --case E02
```

启动成功时，E02 先选 A，再因优惠券从 20 元提高到 35 元改选 B。最终输出应包含 `status=ready`、`sku=B`、`quantity=200` 和 `margin=2100`，即单件利润 21 元。终端会展示调度与角色发言，并给出结论 ID 和 `runs/chat/` 下的日志路径。

如果 Git 提示本地代理连接失败，而且当前网络可直连 GitHub，可用 `git -c http.proxy= clone https://github.com/Kallen-Dis/yunjisuan.git` 重试。此设置只适用于同一条命令。

## 网页答辩 Demo

在仓库根目录启动本地工作台。离线模式同样运行实际的智能体、调度与证据逻辑。

```powershell
python -m promotion.web --offline
```

浏览器打开 `http://127.0.0.1:8765`。左侧是会话和独立抽测记录，中间是群聊和操作，右侧可切换证据链与真实模型对照结果。如果端口已被占用，可在命令末尾追加 `--port 8766`，然后打开终端显示的地址。

第一次使用时，直接点击顶部**答辩主线**中蓝色的步骤。绿色对勾表示本次群聊已经完成该步。左下角可按角色**快捷抽测**，左上角可按标题、日期或券额搜索历史会话。要从头开始，点**新建会话**或定稿后的**重新演练**。

离线群聊里的库存、利润数字和纠偏结果都能点开查证。右侧**本轮看点**会说明条件变化、哪些结果沿用、哪些重新计算以及纠偏结论。窄屏下，点左上角侧栏按钮打开历史，点右上角侧栏按钮打开证据与对照。回看长对话时，点输入区上方的向下箭头回到最新消息。

![促销决策工作台的初稿、商品库存和利润依据](docs/demo-workspace.png)

1. 点击右上**智能体抽测**，任选角色运行。库存、定价和策划分别预填答辩文档中的边界样例：B／华南、D／20.01 元券、211 件；抽测后可点**返回刚才的群聊**。初始方案选中 A。
2. 点击高亮的**改券重调度**并确认 35 元。右栏会显示 `A → B`、券额变化、库存产物沿用以及定价和策划重新签发。
3. 点击**库存纠偏**，系统会对当前方案的商品发出两条演示主张。右栏看点应显示两条均已拒绝，500 件库存与 400 件限量均不成立。
4. 点击**提交方案**。在右栏点开库存依据、纠偏依据或最终结论，再点关联的原始记录。
5. 在右栏切换到**策略对照**，默认显示[提交版优化复测](evidence/scheduling/input-review/README.md)，其中的**答辩口径**提示同版本与跨版本两组数字的区别；可点**切回首轮归档（原版）**核对旧记录。两版均可逐例查看证据。
6. 在右上**设置**保存**动态调度＋历史复用**，新建会话后先改到 35 元，再恢复为 20 元。顶部导览会切换为**改券试复用**，右栏看点会列出历史复用次数和原产物编号。

网页会话记录默认写入 `runs/web/`。同一次服务运行期间可继续未完成的群聊，重启后旧记录可回看。要用已有权重运行网页，把 `--offline` 换成 `--local-model $promoModelDir`，权重准备方式见下文。

可从同一目录运行其他案例与对照。

```powershell
python -m promotion chat --offline --case E03 --strategy round-robin
python -m promotion compare --offline
```

实验默认跑 4 个案例 × 2 种策略，也可用 `--case E02 --case E03` 缩小范围，用 `--repeat 3` 做三次配对运行。输出目录为 `runs/experiments/`，每次运行生成独立目录。解析器找不到 `promotion` 时，检查终端当前目录是否为包含 `promotion/` 的仓库根目录。

## 三个独立入口

```powershell
python -m promotion agent inventory --offline --sku A --region 华南
python -m promotion agent pricing --offline --sku A --coupon 35 --min-margin 15

# 独立策划读取仓库归档的两份业务产物
python -m promotion agent planner --offline --region 华东 --quantity 200 --coupon 35 --min-margin 15 --inventory evidence/real-model/independent/inventory.json --pricing evidence/real-model/independent/pricing.json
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

普通消息支持「A 有 500 件」「A 库存 500 件」等简单的库存表达。其他形式可用显式主张命令，例如 `/claim stock A 500`、`/claim quantity A 400`、`/claim margin A 6.00`。粘贴多行库存时，可用“华南仓：”或“华东库存：”标注分组，标题也可与第一条库存同一行。下一标题切换分组，空行恢复活动地区。支持全角商品字母和数字。“A库存300件，对吗？”和“B有210件，暂未核实”会记录为待澄清消息，不消耗核查回合。其他地区或地区不明确的记录不会自动修改方案。未识别消息会留下待核实记录。输入主张只触发复核，正式条件通过 `/set` 更新。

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

首轮实测使用公开权重 [Qwen2.5-0.5B-Instruct](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct)，权重修订为 `7ae557604adf67be50417f59c2c2f167def9a775`。本机实测环境为 Python 3.13.2、PyTorch 2.12.1 CPU 版与 Transformers 4.57.4。首次在新环境安装依赖并下载模型需要联网，模型权重约 1 GB。

```powershell
python -m pip install torch 'transformers==4.57.4' 'huggingface_hub==0.36.0'
python -c "from huggingface_hub import snapshot_download; snapshot_download('Qwen/Qwen2.5-0.5B-Instruct', revision='7ae557604adf67be50417f59c2c2f167def9a775', local_dir='runs/model-cache/qwen2.5-0.5b-instruct', allow_patterns=['*.json', '*.safetensors', 'merges.txt', 'LICENSE'])"
```

把下载目录赋给 `$promoModelDir`。已有权重时可直接填入对应的绝对路径。该目录包含配置、分词器和 Safetensors 权重。

```powershell
$promoModelDir = 'runs/model-cache/qwen2.5-0.5b-instruct'
python -m promotion chat --local-model $promoModelDir --case E02
python -m promotion compare --local-model $promoModelDir
```

E02 完成后核对终端 `metrics` 中的 `model_calls=5`、`successful_model_calls=5`、`failed_model_calls=0` 和大于零的 `total_tokens`。程序从 `--local-model` 指定的本地目录加载权重。本地推理使用贪心解码。四个对照案例的单次生成上限均为128 Token。群聊中同一角色一次核查三项及以上主张时，每项预留48 Token，单次最多384 Token。日志中的 reply_limit 记录调整后的上限，用量按实际生成统计。输入取聊天模板处理后的 Token ID 数，输出取实际生成的 Token ID 数，包括生成的终止标记。报告将业务断言与模型接入验证分开记录。原报告的模型接入验证检查调用成功和 Token 数据。当前版本的 `model_verified` 还要求每次发言完整说明业务结果并引用对应证据。模型返回内容有遗漏时计入 `incomplete_model_calls`，调用或校验失败而采用规则说明时计入 `failed_model_calls`，两项均不能通过模型核验。离线模式不评价模型。详见[换输入复测与核验口径](evidence/scheduling/input-review/README.md)。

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
