# 电商促销决策系统 · 单品促销

[设计与实验报告 PDF](output/pdf/experiment-report.pdf) · [报告源稿](docs/experiment-report.md) · [智能体单测](docs/agent-spot-checks.md)

主实验的[逐例结果](evidence/scheduling/input-review/comparison/report.csv)对应报告第 4 节。在网页右栏进入“策略对照”，默认显示主实验。若已切到早期记录，点击“查看主实验”即可返回。

## 启动

解压后进入包含本说明和 promotion 目录的项目根目录。离线演示使用 Python 3.10 或更高版本的标准库。请直接运行解压出的代码。离线模式验证调度、核查和分配逻辑，真实模型的配置见下文“接入大模型”。

```powershell
python --version
python -B -m promotion.web --offline --port 8766
```

在浏览器打开 http://127.0.0.1:8766/ 。停止服务可在终端按 Ctrl+C。改用已下载的模型时，将 `--offline` 替换为 `--local-model "模型目录"`。

## 复点与限量核查

在基础五款场景新建会话，使用华东仓、限量 200 件、最低单件利润 15 元和 24 回合。将优惠券由 20 元调到 35 元，选品应从 A 变为 B。

1. 发送“华东仓刚盘点完，商品 B 只剩 100 件。”此时暂停发布。保留当前会话，先不要点“结束并保存”。
2. 在暂停提示下核对华东仓和商品 B，填入 205，点击“确认复点”。也可以发送“华东仓商品 B 复点后可售 205 件。”两种操作都由库存助手核查。此时 200 件的方案恢复可提交，库存表仍为 210 件。
3. 将限量提高到 206 件，核对缺口为 1 件。再改为 211 件，确认备选限量为 205 件。批准缩量并提交，重新打开归档核对结果。

仅填写已经核实的可售件数。输入数量不足时继续暂停，超过账面上限时先核对库存记录。回合耗尽后需保存并新建会话。

## 测试与运行记录

```powershell
python -B -m unittest discover -s tests
python -B -m unittest discover -s extensions -t .
python -B -m promotion chat --offline --case E02
```

E02 将券额从 20 元提高到 35 元，最终选中 B，单件利润 21 元。两种调度策略的原始实验见[逐例记录](evidence/final-submission/README.md)。[复点记录](evidence/stock-review/recount.json.gz)解压后为 JSON 数组。按 case 和 strategy 区分案例与策略，steps 列出操作和结果，records 记录单品讨论。

## 三个独立入口

```powershell
python -m promotion agent inventory --offline --sku A --region 华南
python -m promotion agent pricing --offline --sku A --coupon 35 --min-margin 15

# 独立策划读取仓库归档的两份业务产物
python -m promotion agent planner --offline --region 华东 --quantity 200 --coupon 35 --min-margin 15 --inventory evidence/real-model/independent/inventory.json --pricing evidence/real-model/independent/pricing.json
```

独立抽测可核对 A 华南可售 120 件、A 在 35 元券下单件利润 6 元且最高可发 26 元券，以及 35 元券活动应选 B。省略 `--sku` 时查全部商品。策划助手读取两份已保存的输入产物，分别引用其中的行。CLI 金额参数用元，数据、日志和 JSON 结果统一用整数分。

## 接入大模型

默认可完全离线跑通。可使用已下载的本地指令模型。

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

E02 完成后核对终端 `metrics` 中的 `model_calls=5`、`successful_model_calls=5`、`failed_model_calls=0` 和大于零的 `total_tokens`。程序从 `--local-model` 指定的本地目录加载权重。本地推理使用贪心解码。四个对照案例的单次生成上限均为128 Token。群聊中同一角色一次核查三项及以上主张时，每项预留48 Token，单次最多384 Token。日志中的 reply_limit 记录调整后的上限，用量按实际生成统计。输入取聊天模板处理后的 Token ID 数，输出取实际生成的 Token ID 数，包括生成的终止标记。报告将业务断言与模型接入验证分开记录。`model_verified` 除检查调用成功和 Token 数据外，还要求每次发言完整说明业务结果并引用对应证据。模型返回内容有遗漏时计入 `incomplete_model_calls`，调用或校验失败而采用规则说明时计入 `failed_model_calls`，两项均不能通过模型核验。离线模式不评价模型。详见[换输入复测与核验口径](evidence/scheduling/input-review/README.md)。
