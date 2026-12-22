# AI Workflow Demos

面向真实办公场景的 AI 工作流作品集。每个工具都从一份具体的业务需求出发，交付可运行、可测试、可复现的完整项目，而不只是 Prompt 示例。

当前收录：

## 会议纪要自动整理工具（Meeting Minutes Generator）

输入会议文字稿，输出**有原文依据**的结构化纪要、决议事项、待办清单和需人工确认项，导出 Word / 纯文本 / JSON。

![会议纪要整理工具 - 演示模式生成完成](meeting-minutes/assets/gui_demo_result.png)

核心特点：

- **Tkinter 桌面 GUI + CLI**，共用同一套核心逻辑；Windows 优先，运行期唯一第三方依赖是 `python-docx`。
- **证据优先**：每条讨论、决议、待办都带原文行号与逐字引文；负责人只取明确白名单来源，没有就“待定”，没有截止日期就“未明确”，冲突进入“需人工确认”。
- **一次 AI 抽取 + 确定性渲染**：模型输出结构化 JSON，Word 排版、五列待办表、页码、证据附录由代码生成。
- **长稿处理**：超过 4,000 字符按说话轮次分段并保留重叠，再做全局归并；归并不得新增证据。
- **可复核的失败路径**：重试耗尽/输出不合规时生成含完整原文的降级 Word；被 Word 占用的旧输出不会被覆盖，GUI 自动改存 `_2.docx` 并提示。
- **真实 API 配置**：支持 Anthropic Messages API 与 OpenAI 兼容端点；API Key 可安全记住在 Windows 凭据管理器中（不写普通文件）。演示模式使用内置样例 + 预置响应，界面与产物均明确标注“非真实 AI”。

### 快速开始（Windows）

```powershell
cd meeting-minutes
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe minutes_gui.py
```

也可以双击 `meeting-minutes\启动会议纪要工具.bat`。

### 文档与示例

- [完整项目 README](meeting-minutes/README.md)：功能、配置、架构、隐私边界、测试与故障排查
- [示例与演示产物说明](meeting-minutes/examples/README.md)
- [演示模式 Word 纪要（含原文依据附录）](meeting-minutes/examples/demo_output/minutes_demo.docx)
- [手动测试稿：年货节活动上线评审会](meeting-minutes/examples/sample_annual_festival_review.txt)

### 真实验证状态

开发与自动验收环境没有可用的模型 API Key，因此真实 Anthropic / OpenAI 兼容端点的最终联调需要你用自己的 Key 运行验证；自动测试（136 个 `unittest`，无网络依赖）覆盖请求适配、重试与错误分类、证据校验、渲染、CLI、GUI 与 Windows 凭据存储。真实模式会把文字稿全文发送给你配置的模型提供方，v1 不自动脱敏；涉密内容请勿输入。

## License

[MIT](meeting-minutes/LICENSE)
