# 会议纪要自动整理工具（Meeting Minutes Generator）

> 把会议文字稿整理成结构化、可核对、可导出的会议纪要 — 不是让模型自由发挥写一篇“看起来像纪要”的文章。

这是一个可复现的 AI 工作流作品集项目：把行政 / 业务助理反复做的“听会 → 提炼讨论 → 找决议 → 拆待办 → 问负责人和日期 → 套 Word 模板”流程，转化成 **证据优先的 AI 抽取 + 确定性模板渲染**。输入原始文字稿，输出带原文依据的 Word 纪要、待办清单、决议事项和备注；支持 Tkinter 中文桌面 GUI 与命令行两种入口。

需求来源：求职工具需求规格中的「工具9-会议纪要整理」。规格里“Claude API + python-docx + Word 导出 + 待办清单 + 负责人分配”的原始设想，在本项目里被推进为可测试、可审计、可交付的完整工具。

| 首次启动：明确显示未配置 API，给出两个可行动作 | 演示模式：内置样例 + 预置响应，结果与告警一目了然 |
| --- | --- |
| ![主界面](assets/gui_main.png) | ![演示模式生成完成](assets/gui_demo_result.png) |

> 截图为真实 Tkinter 窗口在 Windows 桌面运行时的抓取。演示模式不是实际 AI 调用，界面和产物均已明确标注。

## 快速上手

在 Windows 仓库根目录打开 PowerShell，依次执行下面 3 行即可跑起来（先用内置样例，无需 API Key）：

```powershell
py -3 -m pip install -r requirements.txt --quiet
py -3 minutes.py --demo --input examples/sample_meeting.txt --output minutes_demo.docx
py -3 minutes_gui.py
```

- 第 1 行安装唯一第三方依赖 `python-docx`；第 2 行用内置样例 + 预置响应生成演示 Word `minutes_demo.docx`（不需要网络或 API Key）；第 3 行打开桌面 GUI。
- 进入 GUI 后点击“用内置样例演示”可直接看演示模式；要调用真实模型，点“API 设置”填写自己的提供方/模型/Key。需要原文依据附录时，在第 2 行末尾加 `--evidence`。
- 如果机器上没有 `py -3`，把命令中的 `py -3` 换成 `python` 即可。

![终端实测：安装依赖并用演示模式生成 Word](assets/terminal_demo.png)

> 终端截图为 Windows 上实际执行前两行命令的输出；第三条命令启动 Tkinter 桌面 GUI。

## 真实验证状态

**截至交付，当前环境没有可用的模型 API Key，因此真实 Anthropic / OpenAI 兼容端点尚未完成实跑联调。**

- 已通过离线测试：请求 URL/头/负载形状、响应解析、HTTP 错误分类、重试与耗尽、证据校验、确定性渲染、降级 Word、CLI 退出码、Tk 界面冒烟与 fake 后端流程。
- 真实模式的 HTTP 层由 mock `urlopen` 测试覆盖，不把 mock 当真实调用证据。
- 已验证的“AI 产物”是 `--demo` 的内置预置响应（在界面与文档中显著标注“演示模式，非真实 AI 整理”）。它用于展示排版与约束，不代表模型质量。
- 你配置好自己的端点后，按 [真实 API 配置](#真实-api-配置) 运行一次即可补上联调；请按实际结果更新本节。

## 它解决什么问题

行政、AI 业务产品、综合事务岗位每天都在处理会议记录：原始转写稿冗长、决议和待办混在对话里、负责人和截止日期容易张冠李戴，手工整理耗时且格式不统一。通用聊天模型能写纪要，但常见风险是“顺手编一个负责人/日期”和“排版每次不一样”。

本工具的处理原则：

1. **证据优先**：讨论、决议、待办、需确认事项的每个条目都必须带原文行号和逐字引文；校验器会检查引文是否真的存在于对应原行，归并阶段不得新增候选之外的证据。
2. **宁缺毋错**：负责人只来自明确的与会人白名单（用户给定，或从“参会人：/说话人：”等明确标签识别）；没有明确负责人就“待定”，没有截止日期就“未明确”，冲突就回退为不确定值并写入“需人工确认”，绝不猜。
3. **一次 AI 抽取 + 代码排版**：模型只输出结构化 JSON（和正式措辞），Word 排版、表格样式、页码、AI 声明全部由 python-docx 确定性渲染；不存在第二次生成偷偷改数字/人名的风险。
4. **长稿不硬拼**：超过阈值按说话轮次边界分段并带尾行重叠，每段抽取带原文引用的候选；最后做全局去重/归并/冲突标记。归并阶段的证据必须是候选证据的子集。
5. **失败也可用**：重试耗尽或输出不合规时仍输出一份含**完整原始文字稿**的降级 Word，并在开头写明“AI 整理失败，请人工处理”；不会把半份 AI 纪要冒充成品。
6. **软上限而非机械截断**：≤30/20/40 字、≤8 条是压缩目标，不是截断命令。没有代码会悄悄切掉半句话或删除独立事实。

## 功能清单

- 中文桌面 GUI（Tkinter/ttk，标准库）：单窗口完成输入 → 会议信息 → 选项 → 生成 → 打开成品。
- CLI：`minutes.py --input … --output minutes.docx`；支持 `--clipboard`（Windows 优先，标准库 `ctypes` 读取 Unicode 剪贴板）。
- 三种模型提供方适配：`anthropic`（默认，Messages API）、`openai-compatible`（Chat Completions 兼容端点）、`demo`（内置样例 + 预置响应，不联网）。
- 证据驱动的结构化输出：核心讨论、决议、待办（负责人/截止日期/状态）、需确认事项、未解析原文。
- Word `.docx`：A4 正式纪要版式、五列待办表（序号/待办事项/负责人/截止日期/状态，状态默认“未开始”）、页脚页码；`--evidence` 追加《原文依据对照》附录。
- 可选确定性纯文本版（`--summary PATH`）与结构化 JSON（`--json PATH`），都由同一份事实源渲染。
- 中文/日文（`--lang zh|ja`）输出；日本语用日文正式体及日文字体配置，证据引文始终保留原文。
- 失败降级 Word + 明确退出码；只对超时 / HTTP 429 / 5xx 做最多 3 次额外重试（1s/2s/4s 退避）。
- **OpenAI 兼容适配层不强制发送 `temperature`（默认也不发 `max_tokens`）**，兼容 GPT‑6.1 Sol 等只接受默认温度的推理模型；Base URL 只填域名时自动补 `/v1` 再拼 `/chat/completions`。
- 输出文件被 Word/WPS 等程序占用时：GUI 在调用模型前自动改存为同目录的 `_2.docx` 等可用文件名并提示；CLI 提前报错提示关闭占用程序或更换 `--output`，不会抛出“未预期错误”。
- 输入大小与模型调用次数保护；GUI 的 API Key 默认保存到 **Windows 凭据管理器**（可取消勾选改为仅本次会话），**绝不写入 settings.json、日志或输出文件**。
- 136 个 `unittest` 测试（无网络依赖）覆盖文本/分块/配置/校验/提供方/重试/服务编排/渲染/CLI/GUI 冒烟/凭据存储/样例夹具。

## 详细安装（可选虚拟环境）

如果上面的“快速上手”已跑通，本节可以跳过；想把依赖隔离在项目虚拟环境里时使用下面的方式。

环境要求：Windows 10/11；**Python 3.11+**（[python.org](https://www.python.org/) 的 Windows 安装包自带 Tkinter）；运行期唯一第三方依赖是 `python-docx`。

```powershell
cd D:\Antigravity\ai-workflow-demos
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe minutes_gui.py
```

也可以双击 `启动会议纪要工具.bat`（会优先用 `py -3` 启动；它假定依赖已安装）。

首次启动没有 API 配置时会看到：

- 顶部状态“未配置模型 API”和黄色提示条；
- 两个动作：“配置 API” → 填入提供方/模型/Base URL/API Key；“用内置样例演示” → 进入显式标注的演示模式。

**不会自动进入演示模式。** 选择演示后会载入内置样例、预置元数据并锁定会议信息字段，仅输出路径仍可修改；取消勾选“演示模式”会恢复你之前的草稿。

## 三步上手：GUI 演示模式

1. 启动 GUI，点击黄色提示条里的“用内置样例演示”（或勾选“更多选项 → 演示模式”）。
2. 右侧“输出 Word 路径”选一个可写位置；可勾选“同时生成纯文本版 / 保存结构化 JSON / 在 Word 末尾附原文依据”。
3. 点击“生成纪要”。完成后底部显示待定/未明确数量，出现“打开 Word”“打开文件夹”；样例产物：
   - [演示 Word（含原文依据附录）](examples/demo_output/minutes_demo.docx)
   - [演示纯文本版](examples/demo_output/minutes_demo.txt)
   - [演示结构化 JSON](examples/demo_output/minutes_demo.json)

同样的演示也可以命令行重建：

```powershell
python minutes.py --demo --input examples/sample_meeting.txt `
  --output examples/demo_output/minutes_demo.docx `
  --summary examples/demo_output/minutes_demo.txt `
  --json examples/demo_output/minutes_demo.json --evidence
```

演示模式的事实边界（诚实标注）：

- 只接受与 `examples/sample_meeting.txt` 逐字一致（忽略换行/首尾空白归一化）的内置输入；其他输入直接报错，不编造演示结果。
- 只提供中文预置响应；`--lang ja` 演示会提示改用真实模型模式。
- 预置元数据：会议日期 `2026-12-15`、地点“三楼第一会议室”、与会人从样例“参会人：”行识别。`--date`/`--location` 与预置值不同会报错；`--attendees` 只能与样例名单一致。
- 绝不联网，也绝不把 demo 当作真实 AI 调用的证据。真实模式失败后也不会静默切到 demo。

## 真实 API 配置

### GUI：API 设置

点击右上角“API 设置”打开对话框：

- 提供方：`Anthropic` / `OpenAI 兼容端点` / `演示模式（仅内置样例，非真实 AI）`。
- 模型 ID、Base URL（OpenAI 兼容必填；只填域名会自动补 `/v1`；Anthropic 可留空使用 `https://api.anthropic.com`）。
- API Key：密码掩码输入，默认勾选 **“记住 API Key（Windows 凭据管理器；下次启动无需重输）”**。保存后，Key 作为 Windows 通用凭据存于当前 Windows 用户下（目标名 `MeetingMinutes:api-key:<provider>`），重启 GUI 会自动读取并直接显示“已配置”；**不写入 settings.json、日志、文档或任何普通文本文件**。取消勾选并保存会删除已记住的 Key（本次会话内存里仍可用，下次启动不加载）。
- Key 输入框留空时：优先复用该提供方已记住的凭据；没有则使用环境变量或本次会话已有密钥。非敏感设置仍保存到 `%APPDATA%\MeetingMinutes\settings.json`，其中只有 `version/provider/model/base_url`，绝不包含 API Key。

### CLI / 环境变量

| 环境变量 | 说明 | 默认 |
| --- | --- | --- |
| `MEETING_MINUTES_PROVIDER` | `anthropic` 或 `openai-compatible` | `anthropic` |
| `MEETING_MINUTES_MODEL` | 模型 ID（真实模式必填） | 无 |
| `MEETING_MINUTES_BASE_URL` | Anthropic 可留空；OpenAI 兼容必填 | Anthropic 官方地址 |
| `ANTHROPIC_API_KEY` | Anthropic 的 Key | 无 |
| `OPENAI_API_KEY` | OpenAI 兼容端点的 Key | 无 |
| `MEETING_MINUTES_API_KEY` | 通用覆盖 Key（优先于上面的专用 Key） | 无 |
| `MEETING_MINUTES_TIMEOUT` | 单次请求超时（秒） | `60` |
| `MEETING_MINUTES_MAX_RETRIES` | 额外重试次数（仅超时/429/5xx） | `3` |
| `MEETING_MINUTES_BACKOFF_SECONDS` | 退避基数（依次乘 1/2/4） | `1.0` |
| `MEETING_MINUTES_CHUNK_THRESHOLD` | 触发分段的字符阈值 | `4000` |
| `MEETING_MINUTES_MAX_INPUT_CHARS` | 输入保护上限（字符） | `60000` |
| `MEETING_MINUTES_MAX_MODEL_CALLS` | 计划模型调用数上限（含归并） | `16` |

Anthropic 示例（PowerShell）：

```powershell
$env:MEETING_MINUTES_PROVIDER = "anthropic"
$env:MEETING_MINUTES_MODEL = "claude-sonnet-4-5"   # 仅为示例：请换成你账号当前可用的模型 ID
$env:ANTHROPIC_API_KEY = "<your-key>"
python minutes.py --input examples/sample_meeting.txt --output out.docx --summary out.txt --json out.json
```

`sample_meeting.txt` 里的“会议日期：2026-12-15”和“地点：三楼第一会议室”会被自动识别，不必重复传 `--date`/`--location`；显式传参仍然优先。

OpenAI 兼容端点示例（以 DeepSeek 开放平台为例；这是兼容端点示例，不是本项目已验证的提供方）：

```powershell
$env:MEETING_MINUTES_PROVIDER = "openai-compatible"
$env:MEETING_MINUTES_MODEL = "deepseek-chat"
$env:MEETING_MINUTES_BASE_URL = "https://api.deepseek.com/v1"
$env:OPENAI_API_KEY = "<your-key>"
python minutes.py --input examples/sample_meeting.txt --output out.docx
```

模型 ID 不写死在代码里；上面的模型名称只是配置示例，具体以你账号和控制台的可用模型为准。`--provider`、`--model`、`--base-url`、`--api-key` 可临时覆盖环境变量。**不建议**在命令行传 `--api-key`（会留在 shell 历史/进程列表）；优先用环境变量或 GUI 会话输入。

OpenAI 兼容请求只发送 `model`、`messages`、`stream: false`（可选 `max_tokens` 仅当调用方显式提供）；**不发送 `temperature`**。这一点对 GPT‑6.1 Sol 等推理模型很关键：它们只接受默认温度，显式 `temperature: 0` 会被拒绝，而部分中转网关会把上游的这类拒绝包装成笼统的 `HTTP 502 Upstream service temporarily unavailable`。若 Base URL 只填了 `https://api.example.com`，适配层会自动请求 `https://api.example.com/v1/chat/completions`。

## 命令行参考

```text
python minutes.py --input meeting_notes.txt --output minutes.docx
python minutes.py --clipboard --output minutes.docx
```

| 参数 | 说明 |
| --- | --- |
| `--input PATH` | UTF-8 文字稿 `.txt`（接受 UTF-8 BOM）；与 `--clipboard` 二选一 |
| `--clipboard` | 从 Windows 剪贴板读取 Unicode 文本；其他平台明确报错 |
| `--output DOCX`、`-o` | **必填**，`.docx` 输出路径 |
| `--title` | 会议标题；省略时用保守首行规则，否则用“会议纪要”（日文“議事録”） |
| `--date YYYY-MM-DD` | 会议日期，用于换算“下周三/明天”等相对截止日期。省略时从文字稿的“会议日期/会议时间/日期/日時：”等明确标注行识别完整年月日；仍没有则“未提供”且不换算；多个冲突值会报错 |
| `--attendees "张三,李四"` | 与会人白名单，逗号/顿号分隔；省略时只从明确标签识别 |
| `--lang zh|ja` | 纪要输出语言，默认 `zh`；证据引用仍保持原文 |
| `--location` | 会议地点；省略时从“地点/会议地点/会場：”等明确标注行识别，仍没有则“未提供” |
| `--summary PATH` | 同时输出确定性纯文本版 |
| `--json PATH` | 同时输出结构化 JSON（含证据） |
| `--evidence` | 在 Word 末尾追加《原文依据对照》附录（不是默认） |
| `--demo` | 演示模式：仅内置样例 + 预置响应，不联网；不能与真实提供方参数同用 |
| `--provider` / `--model` / `--base-url` / `--api-key` | 真实模式临时覆盖配置（Key 不建议走 CLI） |

退出码：

| 退出码 | 含义 |
| --- | --- |
| `0` | 成功生成 Word（及显式要求的附加产物） |
| `1` | 输入/配置/参数错误，或无法写文件；**不生成**输出文件 |
| `2` | AI 整理失败：仍写出含完整原文的降级 Word，需人工处理 |

### 标题、日期、地点、与会人的确定性规则

- **标题**：`--title` 优先。否则取首个非空行，当且仅当它长度 2–40、像标题、不是列表/元数据/说话人句、也不以句号/问号等结尾；否则用“会议纪要”。首行无论是否当标题都仍参与内容抽取。
- **会议日期**：显式 `--date` 优先。未传时只从文字稿中带明确标签的行读取完整年月日（如“会议日期：2026-12-22”“会议时间：2026年12月22日 14:00—15:20”“日時：2026年12月18日”），找到后在封面标“（从文字稿识别）”，并把它作为相对日期的换算锚点；**不会扫描对话正文里的活动日期**。如果多处标注互相矛盾会报错并要求显式指定日期。确实找不到日期时显示“未提供”，相对时间不换算，模型若仍返回 inferred 日期，校验器会回退为“待确认（原文：…）”。有日期后，“下周三前”等会换算成 `YYYY-MM-DD` 并显示“（推定）”后缀；完整明确的日期显示为原日期。
- **与会人**：显式 `--attendees` 是权威名单。省略时只从 `参会人：` 等名单行或 `姓名：` 说话人标签提取，并在封面标“（从文字稿识别）”；不会从正文叙述里猜名字。名单里的姓名是唯一允许的 owner 来源；名单为空时任何 owner 都只能是“待定”。
- **地点**：显式 `--location` 优先；省略时从“地点：”“会议地点：”“会場：”等明确标注行读取，并标“（从文字稿识别）”；不会从对话正文猜地点，多处标注矛盾会报错要求显式指定。仍找不到则显示“未提供”（演示模式使用预置地点）。

## 输出产物

### Word 文档

版式（按约定 Q17）：

- A4 纵向，不单独做封面页；标题居中加粗 18pt；其下左对齐会议日期、地点、与会人员、纪要整理时间；
- 四个章节标题 14pt 加粗深蓝并带细下边线；
- 一、核心讨论事项：项目符号无序列表；二、决议事项：编号列表且整体加粗；无决议固定写“本次会议无明确决议”；
- 三、待办事项：**5 列** Word 表格（序号 / 待办事项 / 负责人 / 截止日期 / 状态），带边框、表头深蓝 `#305496` 底白字加粗居中、跨页重复表头；状态固定“未开始”；无待办固定写“本次会议无待办事项”；
- 四、备注：需人工确认项（冲突原文用行号+引文列出）、未能解析的原文、末尾固定 AI 声明“本纪要由 AI 辅助整理，请与会人员确认后签字”；
- 页脚 PAGE 页码；中文用宋体/黑体，日文用游明朝/游ゴシック并正确设置 `w:eastAsia` 字体；
- 演示模式在文档首段与页眉都标注“演示模式｜使用预置示例响应，非真实 AI 整理”；`--evidence` 时在第 4 节后分页追加《原文依据对照》三列表格。

想看版式可直接打开 [演示 Word](examples/demo_output/minutes_demo.docx)；示例截图见上。

### 纯文本（`--summary PATH`）

由同一份 JSON 确定性渲染，不额外调用模型。包含标题、会议信息、三个正文区块、备注；待办每条一行（事项｜负责人｜截止日期｜状态）；需确认事项带原文依据；同样会带演示标记与固定 AI 声明。

### JSON（`--json PATH`）

顶层字段：`schema_version`、`generated_at`、`demo`、`language`、`meeting`（title/meeting_date/location/attendees/attendee_source）、`chunk_count`、`planned_model_calls`，以及 `discussion_items`、`decisions`、`todos`、`review_notes`、`unparsed_items`。

每条事实带证据，例如：

```json
{
  "task": "补齐支付回调的两个异常场景测试用例",
  "owner": "林晓",
  "owner_status": "confirmed",
  "owner_display": "林晓",
  "due_date": "2026-12-23",
  "due_status": "inferred",
  "due_source_text": "下周三前",
  "due_display": "2026-12-23（推定）",
  "status": "未开始",
  "evidence": [{"line": 9, "quote": "我下周三前补齐这两个用例"}]
}
```

`owner_status`：`confirmed` / `pending`（无人认领）/ `conflict`（名单外或说法冲突）。`due_status`：`explicit` / `inferred` / `missing` / `unresolved` / `conflict`。`owner_note`/`due_note` 与 `review_notes` 会进入 Word 的“需人工确认”。完整结构可看 [演示 JSON](examples/demo_output/minutes_demo.json)。

> JSON（以及启用时 Word 附录）包含原文引文，可能敏感；只在需要审计时生成，按你的数据策略保管。

## 证据优先的设计与边界

### 规则落到哪里

| 约束 | 实现位置 |
| --- | --- |
| 每条必须有引文；引文必须逐字来自该行（容忍空白差异与唯一匹配的错位行号） | `meeting_minutes/validation.py` |
| 负责人必须在白名单；名单外姓名自动回退“待定（冲突）”并生成说明 | `validation.py::_owner` |
| 会议日期/地点：显式参数优先；否则只解析明确标注的元数据行，冲突则报错；仍无日期时不允许 inferred 具体日期 | `text_utils.py::extract_meeting_date/extract_location`、`service.py`、`validation.py::_due` |
| 归并阶段不得新增候选之外的 evidence | `validation.py` + `service.py` 传入 `allowed_evidence` |
| ≤30/20/40 字、≤8 条是软目标，不截断、不删信息 | `prompts.py`；校验/渲染不做长度截断 |
| 超 4,000 字按说话轮次切段 + 尾行重叠 + 说话人边界回溯 | `chunking.py` |
| 单次抽取（长稿则多段抽取 + 一次归并）与一次事实源 | `service.py` |
| 失败重试仅超时/429/5xx；重试耗尽/校验失败 → 降级 | `providers.py::RetryingProvider`、`service.py`、`render_docx.py::render_failure_docx` |
| 输入/调用量上限在调用前拦截 | `service.py`（默认 60,000 字符、16 次调用） |

### 模型无法保证的部分（请人工复核）

校验器能保证“引文确实存在于原文”“负责人姓名在允许名单里”“归并没加新证据”“失败不产出半成品”；它**不能**代替人判断模型是否漏掉某个讨论、把建议误分类为决议、或对同一事实做了错误摘要。尤其真实 API 尚未实测，摘要语义质量、日文正式度与相对日期换算正确率需要在你自己的样本上评估。Word 永远带“请与会人员确认后签字”的声明；请把“待定 / 未明确 / 推定 / 需人工确认”当作需要人看的信号，而不是装饰。

### 隐私与数据流

- **真实模式会把文字稿全文发送给你配置的第三方模型提供方**（Anthropic 或你所配置的 OpenAI 兼容端点）。v1 不自动脱敏。不要输入你无权发送给该提供方的涉密/个人敏感内容。
- 本工具自身不记录文字稿日志，不写数据库；除你显式要求的 Word、TXT、JSON 文件外不落盘中间材料。
- API Key：环境变量、GUI 本次会话内存，或默认由 GUI 通过标准库 `ctypes` 保存到 **Windows 凭据管理器**的通用凭据（仅当前 Windows 用户可读；目标名 `MeetingMinutes:api-key:anthropic` / `MeetingMinutes:api-key:openai-compatible`）。可用对话框取消“记住 API Key”后保存来删除，也可在 Windows 控制面板的凭据管理器中手动移除；不会写入 `settings.json`、日志、输出或错误信息（HTTP 错误详情中若包含 Key 会被擦除）。
- GUI 非敏感设置写入 `%APPDATA%\MeetingMinutes\settings.json`，其中只有 `version/provider/model/base_url`。
- 演示模式完全离线。

### 非目标（v1 不做）

音视频转写、录音、OCR、PDF/Word/Excel 输入、说话人分离、数据库、自动脱敏、日历/邮件集成、任意语种互译、拖拽文件、富文本编辑、草稿历史、打包 exe。只把 UTF-8 纯文本 / 剪贴板 / GUI 粘贴编辑做深做对。

## 错误处理与降级

- 空输入 / 空白输入：CLI 退出 1 不写文件；GUI 在原位提示“请先输入或粘贴会议文字稿”。
- 未配置模型/Key：CLI 退出 1 不写文件并给出明确配置提示；GUI 显示提示条和“配置 API / 用内置样例演示”。
- 输出 `.docx`/`.txt`/`.json` 正被 Word、WPS、记事本等程序占用或设为只读：GUI 在调用模型前自动改存为同目录的 `原名_2.docx`（已存在则继续 `_3`、`_4`…；纯文本/JSON 同规则跟随），并更新输出路径字段与完成状态提示，**不会覆盖或删除被占用的旧文件**；CLI 在模型调用前退出 1，提示“请关闭占用该文件的程序（例如 Word），或更换输出路径”。写入瞬间仍遇到 `PermissionError` 时也会转成同样的可操作中文提示，而不是原始 `未预期错误：PermissionError`。
- 只重试：请求超时、HTTP 429、HTTP 5xx。首次之外最多 3 次，退避 `1s, 2s, 4s`（可配置）。401/403 鉴权失败、400 参数错误、DNS/连接失败等立即失败，不重试。
- 模型输出不是合法 JSON、缺字段、引文不在原文、负责人不在名单且无法归一、归并新增证据：该次生成作为 AI 失败处理，不偷偷重试出另一份。
- 任一模型调用最终失败，或多段处理中任一段失败：**不输出半份 AI 纪要**。CLI 在 `--output` 写降级 `.docx`：开头“AI 整理失败，请人工处理”+原因，随后完整原始文字稿；退出码 2。GUI 弹出说明并同样生成降级 Word，可打开。
- 重试耗尽时的 GUI 失败提示属于真实失败路径，不伪装成功；`--summary` / `--json` 只在 AI 成功后写出。

### 遇到 HTTP 502 `Upstream service temporarily unavailable` 怎么判断

- **能收到上游的 502 说明请求已经通过了 API Key 鉴权**；Key 错/无权限通常直接是 401/403（本工具会显示“鉴权失败”）。所以这不是“Key 填错了”的典型表现。
- 若 502 的正文是 `Upstream access forbidden, please contact administrator`：这是**网关的上游账号/模型分组权限被拒绝**。工具会把它识别为不可重试的永久错误，提示“你的 API Key 已通过网关鉴权，但网关用于此模型的上游账号无权访问”，不会再无意义重试；请换网关控制台里可用的模型或联系网关管理员。
- 本工具此前对 OpenAI 兼容请求强制发送 `temperature: 0`。GPT‑6.1 Sol 是推理模型，官方支持 Chat Completions，但不接受自定义温度（只接受默认值）；部分中转网关会把这类上游拒绝包装成 502。现已移除该参数（也不默认发送 `max_tokens`）。参考 [OpenAI《Using GPT-6》](https://developers.openai.com/api/docs/guides/latest-model)。
- 如果更新重启后仍持续 502：说明当前网关/当前模型的**上游渠道**暂时不可用。请换用该网关控制台里显示可用的其他模型、稍后重试，或换用官方端点/其他提供方；这已不是本工具请求格式能单独解决的了。也可以在 API 设置里检查 Base URL 是否为正确的 `/v1` 地址（只填域名时新版会自动补 `/v1`）。
- 现在 GUI 的失败弹窗属于**降级产物提示**：原始会议稿没有被丢弃；底部状态区仍可打开该 Word，或重试生成。

## 架构与代码结构

```mermaid
flowchart LR
    GUI["Tkinter GUI<br/>minutes_gui.py"] --> S[MinutesService]
    CLI["CLI<br/>minutes.py"] --> S
    S --> CH["chunking.py<br/>轮次边界 + 重叠"]
    S --> PR["providers.py<br/>Anthropic / OpenAI 兼容 / Demo"]
    PR --> RT["RetryingProvider<br/>超时·429·5xx"]
    S --> V["validation.py<br/>证据·白名单·日期·归并约束"]
    V --> D["MinutesData<br/>唯一事实源"]
    D --> W["render_docx.py → .docx"]
    D --> T["render_text.py → .txt / .json"]
    S -. "任一调用失败" .-> F["render_docx.py::render_failure_docx<br/>降级 Word + 原文 + exit 2"]
```

```text
ai-workflow-demos/                  # GitHub 仓库根目录就是项目根目录
├─ minutes.py                     # CLI 入口
├─ minutes_gui.py                 # GUI 入口
├─ 启动会议纪要工具.bat
├─ meeting_minutes/
│  ├─ gui.py                      # Tkinter 窗口、设置、后台线程
│  ├─ service.py                  # 元数据解析、map→reduce 编排、GenerationOutcome
│  ├─ validation.py               # 严格 JSON 校验、证据追查、白名单/日期回退
│  ├─ models.py                   # Evidence / Decision / Todo / MinutesData
│  ├─ chunking.py                 # 4,000 字阈值、说话人边界、尾行重叠
│  ├─ prompts.py                  # 分段抽取/全局归并提示词（中/日输出）
│  ├─ providers.py                # 纯 urllib 适配层、错误分类、重试包装
│  ├─ config.py                   # 环境变量/限制/安全 GUI 设置
│  ├─ render_docx.py              # 版式、5 列表格、证据附录、降级 Word
│  ├─ render_text.py              # 纯文本与 JSON
│  ├─ outputs.py                  # 产物路径与写出
│  ├─ clipboard.py                # Windows Unicode 剪贴板（ctypes）
│  ├─ secrets.py                  # API Key 安全持久化（Windows 凭据管理器 ctypes）
│  ├─ text_utils.py               # 归一化、名单/标题/日期规则
│  ├─ i18n.py                     # zh/ja 标签
│  ├─ demo_data.py + data/demo_response.json   # 内置演示样例与预置响应
├─ examples/                      # 合成输入 + 已生成演示产物（见 examples/README.md）
├─ assets/                        # 真实 Windows GUI 截图
├─ tests/                         # unittest + fake 后端 + 夹具
├─ scripts/                       # 长稿生成、日语夹具渲染、截图启动、维护脚本
├─ requirements.txt               # 仅 python-docx
├─ LICENSE (MIT)
└─ README.md
```

核心分层：`gui.py` / `minutes.py` 只是薄入口；`MinutesService` 负责编排；模型只能产出受 `validation.py` 约束的 JSON；`render_*` 不调用网络。测试时可注入 `ScriptedProvider` / `RetryingProvider` 完全不联网。

### 长稿调用量

设分段数为 `N`：`N=1` 时 1 次模型调用（抽取）；`N>1` 时 `N` 次分段抽取 + 1 次全局归并 = `N+1` 次。默认 `CHUNK_THRESHOLD=4000`、`MAX_MODEL_CALLS=16`，所以约超过 15 段（~60,000 字符上限内）会在调用前被拦截并提示调整上限，而不是静默花更多费用。示例 `sample_long.txt` 为 4,462 字符 → 2 段 → 预计 3 次调用。

## 测试

```powershell
python -m unittest discover -s tests -t . -v
```

当前结果：**136 tests OK**（Python 3.12，Windows，无网络调用）。

覆盖重点：

- `test_text_utils.py` / `test_chunking.py`：标题/日期/名单/与会人启发式，会议日期/地点的元数据行解析与冲突报错；长稿覆盖、重叠、说话人边界、单超长行窗口；
- `test_validation.py`：合法/非法 JSON、虚构引文、错位行号修复、名单外负责人回退、多负责人、日期状态、无日期时禁止 inferred、归并证据子集、超 30 字文本不被截断；
- `test_providers.py`：Anthropic/OpenAI 请求形状、OpenAI 不发送 `temperature`、仅域名补 `/v1`、URL 归一、401/403/400/429/5xx/超时分类、502 `Upstream access forbidden` 判为永久且不重试、Key 不出现在 repr/错误、重试退避与耗尽、build_provider；
- `test_service.py`：单段抽取、分段 map→reduce 调用数、归并新增证据被拒、部分分段失败、超时重试、会议日期/地点从文字稿元数据自动识别（显式参数优先、矛盾值报错）、元数据缺失回退、输入/调用保护、demo 只接受内置样例；
- `test_render.py`：Word 版式/表格样式/页眉演示标记/页码/证据附录/空区块/日文标签与字体/降级文档/纯文本/JSON/路径冲突，以及占用文件检测、自动改名候选与 `PermissionError` 中文化；
- `test_cli.py`：demo 端到端、各参数/退出码、剪贴板注入、不可达真实端点的降级 Word 与退出码 2、输出被占用时提前报错不改旧文件、`--help` 隐私警示；
- `test_gui_smoke.py`：真实 Tk 窗口创建、未配置提示与两个动作、输入只计数不联网、空输入原位提示、演示模式锁定/恢复草稿/生成三件产物、使用注入 fake 后端的真实模式处理器、日期/地点字段留空时从文字稿元数据回填到成品、输出被占用时自动改存 `_2.docx` 并提示、设置文件不含 Key、重启后自动复用已记住 Key、取消“记住”会删除；
- `test_secrets.py`：内存凭据存储的隔离/删除；Windows Credential Manager 真实读写/覆盖/删除/多提供方隔离（使用随机临时命名空间，不碰真实 Key）；
- `test_examples.py`：五份样例特征（混排、中日、4,462 字长稿、年货节手动测试稿）、demo 响应合法性、日语手写夹具、长稿真的触发默认分段、已提交演示产物带标记；
- `test_config.py`：环境变量、数值校验、校验信息、GUI 设置不含 Key；
- `test_gui_smoke.py` 在无桌面会话时会自动 skip；当前 Windows 桌面实跑通过。

生成示例产物的维护脚本（可选）：

```powershell
python scripts/make_long_example.py       # 重建 examples/sample_long.txt
python scripts/render_ja_fixture.py      # 重建日语夹具演示产物（非真实模型）
python scripts/screenshot_session.py --state demo_result   # 打开真实 GUI 供截图
powershell -ExecutionPolicy Bypass -File scripts/terminal_demo_session.ps1   # 在终端窗口复现 README 的 CLI 实测
```

## 已知限制与后续可做

- **真实 API 尚未实跑**：拿到 Key 后先跑一次联调，记录模型、日期、结果；如真实模型在 JSON 服从性上需要更多修复轮次，可在不改契约的前提下给 `RetryingProvider` 增加只对“输出格式不合规”的修复策略，但目前严格遵循“只重试超时/429/5xx”。
- 相对日期换算由模型按提示词完成，校验器只约束状态与不变量（无日期禁 inferred），不独立重算“下周三”。真实上线前建议增加独立日历校验。
- 语义级漏项/误分类无法被机械校验器完全识别；当前靠提示词、证据要求与“请确认后签字”的人工复核。
- 演示样例只覆盖中文；日语版式示例是手写夹具渲染，不是模型输出。
- v1 只支持 UTF-8 文本；不接音频转写或办公文件解析，不自动脱敏。
- GUI 为 Windows 优先的 Tkinter 界面（未打包 exe）；CLI 核心逻辑跨平台，但剪贴板仅 Windows。

## License

[MIT](LICENSE)
