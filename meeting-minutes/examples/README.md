# 示例与演示产物

这里的输入全部是合成样例，不含真实会议或个人信息。

| 文件 | 用途 |
| --- | --- |
| `sample_meeting.txt` | 内置演示样例；标准中文多说话人对话，含明确指派、相对日期和负责人冲突。`--demo` 只接受这一份输入。 |
| `sample_mixed_format.txt` | 手写要点 + 对话混排；遗漏负责人、没有会议日期，用于练习“待定 / 未明确”。 |
| `sample_zh_ja.txt` | 中日混排输入；配合 `--lang ja` 使用，建议 `--date 2026-12-18`。 |
| `sample_long.txt` | 4,462 字符的合成压测长稿；含多处相对日期、未决负责人冲突和收尾重复承诺，用于触发默认 4,000 字符分段与归并。可由 `scripts/make_long_example.py` 重建。 |
| `sample_annual_festival_review.txt` | 手动测试稿“年货节活动上线评审会”（2026-12-22）：含会前要点 + 对话混排、明确决议、误当决议的提议、相对日期、名单外指派与负责人冲突。会议日期和地点可留空，工具会从“会议时间：…/地点：…”明确标注行自动识别；也可显式填 `2026-12-22` 与“公司三楼大会议室”。 |

`demo_output/` 中的产物全部带“演示模式 / デモモード”标记，使用的是**预置响应**，不是实际模型调用：

- `minutes_demo.docx` / `.txt` / `.json`：运行 `minutes.py --demo --input examples/sample_meeting.txt ...` 生成的中文演示产物（含原文依据附录）。
- `gui_demo_result.*`：由 GUI 演示模式生成，对应 [演示模式截图](../assets/gui_demo_result.png)。
- `ja_fixture_minutes.*`：用手写日语夹具 `tests/fixtures/zh_ja_response.json` 走完真实校验/渲染流程得到的日文版式示例，由 `scripts/render_ja_fixture.py` 生成；它不是模型输出，也不是真实 API 联调证据。

**真实模型 API 尚未实跑验证。** 详见项目主 [README](../README.md#真实验证状态)。
