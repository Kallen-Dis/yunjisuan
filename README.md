# 电商促销决策系统 · 单品与组合促销

[设计与实验报告 PDF](output/pdf/experiment-report.pdf) · [答辩PPT](output/pptx/多智能体电商促销决策系统.pptx) · [PPT预览](output/pdf/defense-slides.pdf) · [报告源稿](docs/experiment-report.md) · [智能体抽测](docs/agent-spot-checks.md) · [十分钟演示](docs/defense-demo.md) · [答辩证据](docs/defense-evidence-map.md)

库存与履约智能体核对可售量，定价与利润智能体核算券后利润，活动策划智能体据此选品。单品活动选择一款库存和利润均达标的商品，组合活动可在库存和券费预算内将活动限量分配给多款商品。

## 启动

在包含 `promotion` 目录的项目根目录打开 PowerShell。离线运行只需 Python 3.10 或更高版本，无需安装第三方库。先运行一个改券案例。

```powershell
python --version
python -B -m promotion chat --offline --case E02
```

初稿选中商品 A。券额从 20 元提高到 35 元后，A 的单件利润降至 6 元，低于 15 元的底线。系统沿用库存记录，重新定价后选 B，限量 200 件，单件利润 21 元。在同一终端启动网页。

```powershell
python -B -m promotion.web --offline --port 8765
```

打开 [本机工作台](http://127.0.0.1:8765/)。端口被占用时可改用 8766，按终端显示的地址访问。按 Ctrl+C 停止服务。运行其他命令时另开终端，目录保持不变。

| 想验证的内容 | 运行入口 |
|---|---|
| 更换输入，单独测试一个角色 | [独立抽测命令与通过条件](docs/agent-spot-checks.md) |
| 核对多要 1 件时为何暂停 | [210 件和 211 件对照](docs/advanced-examples.md#单品临界值) |
| 看库存和定价意见不一致时如何重选 | [400 件组合促销](docs/advanced-examples.md#组合促销中的意见分歧) |
| 比较规则判断与模型建议 | [经营偏好与最终确认](docs/advanced-examples.md#经营偏好与最终确认) |
| 区分节省回合与节省 Token | [连续改券对照](docs/advanced-examples.md#连续改券与历史复用) |
| 重新调用本地模型 | [安装与配置](#接入大模型) |

## 网页答辩 Demo

首次打开工作台，左侧可搜索会话或快捷抽测，中间显示群聊，右侧可切换证据链与策略对照。窄屏下用顶部两侧的按钮展开侧栏。沿着**答辩主线**点击高亮步骤，已完成的步骤会打勾。右栏的**本轮看点**列出条件变化、沿用的产物和重新核查的结果。

![促销决策工作台的初稿、商品库存和利润依据](docs/demo-workspace.png)

1. 点击**智能体抽测**，任选一个角色。库存预填商品 B、华南，定价预填 D、20.01 元券，策划预填 211 件。可修改输入并核对结果。抽测后点**返回刚才的群聊**。
2. 初稿选中 A。点击**调整优惠券**，将面额改为 35 元并确认。核对选品从 A 变为 B，库存产物沿用，定价和策划重新计算。
3. 点击**库存纠偏演示**。系统核对 B 的可售库存为 210 件，拒绝 500 件库存和 400 件限量两项主张。
4. 点击**提交方案**，核对商品 B、限量 200 件和单件利润 21 元。在右栏点开库存依据、纠偏依据或最终结论，再点关联的原始记录。
5. 在右上**设置**保存**动态调度＋历史复用**，点**新建会话**，先把券额改为 35 元，再恢复到 20 元。从右栏的复用记录回查首稿定价产物。
6. 在右栏切换到**策略对照**，核对报告第 4 节的[逐例结果](evidence/scheduling/input-review/comparison/report.csv)。两种策略各用 4,212 Token。展开 E02，点**查看记录**核对改券后的调度顺序。

要演示组合促销，另开基础五款的华东会话，保留 20 元券，在初稿下方点**组合协作**。可按[组合分配复验](#组合分配复验)核对库存变化后的分配。侧栏的**组合试算**单独打开计算页，不会写入群聊。

## 组合分配复验

另开华东基础会话，保留 20 元券和 15 元利润底线。点击“组合协作”，设置目标 400 件、最多 3 款、B 追加券 0 元、券费上限 8000 元、预留商品 B、预留 0 件，经营偏好留空，组合回合上限设为 48。利润最高方案应为 A 80 件、B 210 件、C 110 件。

在同一组合中把 B 追加券调为 10 元、额外预留调为 32 件、券费上限调为 9000 元。发出“B库存待确认”，原分配暂停确认。核对商品 B，填写可售 120 件并确认复点。重新选择利润最高方案，核对 A 202 件、B 88 件、C 110 件后再确认。总券费为 8880 元。先确认组合，再结束单品会话。

## 测试与运行记录

```powershell
python -B -m promotion compare --offline
```

四个案例分别运行动态调度和固定轮询，共 8 次。打开 `runs/experiments/` 下本次生成的目录，查看 `report.csv` 的 `passed` 列。E01 正常选 A，E02 改券后选 B，E03 驳回错误库存后保留 A，E04 换仓后因供货不足暂停。E04 按预期暂停也算通过。

离线模式不调用模型，不能用它测量 Token。网页的策略对照显示[报告第 4 节的四案例实测结果](evidence/scheduling/input-review/comparison/report.csv)。[进阶运行示例](docs/advanced-examples.md)列出了各实验的起始条件、操作、预期结果和原始记录。

## 接入大模型

如需重新测量模型调用和 Token 用量，可使用本地模型或 Chat Completions 兼容端点。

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

E02 的本地实测记录为 5 次模型调用、5 次校验通过，`total_tokens` 大于 0。核对本次运行时同时查看 `failed_model_calls` 和 `incomplete_model_calls`。模型说明不完整时，业务结果仍可能正确，模型校验会单独记录。详见[核验口径](evidence/scheduling/input-review/README.md)。

用本地模型打开工作台时，在设置过 `$promoModelDir` 的终端执行下列命令。若仍有离线服务占用该端口，先停止它。

```powershell
python -B -m promotion.web --local-model $promoModelDir --port 8765
```

### 兼容端点

URL 是包含接口路径的完整地址，模型名填服务端支持的标识。

```powershell
$env:PROMO_MODEL_URL = 'http://localhost:8000/v1/chat/completions'
$env:PROMO_MODEL_NAME = '你的模型名'
# 服务要求鉴权时，通过环境变量设置 PROMO_MODEL_API_KEY
python -m promotion chat --case E02
python -m promotion compare --repeat 3
```

请勿将密钥写入项目或提交包。兼容端点的 Token 用量取自服务响应。

## 自动化测试

```powershell
python -B -m unittest discover -s tests
python -B -m unittest discover -s extensions -t .
```

[模拟商品和库存](promotion/fixtures/catalog.json) · [四个案例的输入与预期结果](promotion/fixtures/cases.json) · [按实验查找核验命令](docs/advanced-examples.md#其他实验与记录)
