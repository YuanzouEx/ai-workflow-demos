"""Prompt builders for chunk extraction and the global evidence-preserving reduce."""

from __future__ import annotations

from datetime import date

from .chunking import Chunk
from .models import MinutesData

SCHEMA_BLOCK = """{
  "discussion_items": [
    {"text": "……", "evidence": [{"line": 3, "quote": "……"}]}
  ],
  "decisions": [
    {"text": "……", "evidence": [{"line": 5, "quote": "……"}]}
  ],
  "todos": [
    {
      "task": "……",
      "owner": null,
      "owner_status": "pending",
      "owner_note": null,
      "due_date": null,
      "due_status": "missing",
      "due_source_text": null,
      "due_note": null,
      "evidence": [{"line": 8, "quote": "……"}]
    }
  ],
  "review_notes": [
    {"description": "……", "evidence": [{"line": 10, "quote": "……"}]}
  ],
  "unparsed_items": [
    {"line": 12, "reason": "……"}
  ]
}"""

_COMMON_RULES = """你是严谨的会议纪要抽取器，只能依据提供的文字稿工作。

不可违反的规则：
1. 不得补写文字稿中没有的事实、动机、负责人、截止日期或决议；宁可少填，绝不猜测。
2. 文字稿每行前的 [L0003] 是行号标记，不是原文内容。evidence.line 要填对应的整数 3（不要写 "L0003"）。
3. evidence.quote 必须是对应原行中逐字连续的一段原文：不要改写、不要概括、不要加省略号、不要跨行拼接，也不要带 [L...] 标记。引文保持原文，不翻译。
4. 每条 discussion_item、decision、todo、review_note 都至少要有 1 条 evidence；没有可靠原文依据就不要生成该条。
5. “与会人白名单”是负责人姓名唯一允许的来源；白名单为空（未提供）时任何 todo 的 owner 都必须是 null。
6. 只输出一个合法 JSON 对象。不要使用 Markdown 代码围栏，不要写任何解释、前言或后记。字段名和结构必须与指定 JSON 一致。
7. 输出语言为 {language_label}：除 evidence.quote、人名、专有名词、日期数字和原文中的固定名称外，text、task、描述、备注、reason 都用{language_label}书写。
8. 所有这里规定的上限都是“压缩目标”，不是删信息的许可：尽量简洁，但语义完整优先，不得机械截断半句话，也不得为了条数删掉彼此独立的真实内容。"""

_FIELD_RULES = """字段规则：
• discussion_items：实际被讨论的实质议题、进展、分歧或背景，不写寒暄和跑题内容。每条尽量 ≤30 字，通常 ≤8 条（可合并同类项，但不得为凑 8 条丢信息）。
• decisions：只收已经明确敲定的结论（如“决定/定了/同意/通过/暂不……”）。建议、选项、问题、个人猜测都不算决议。若没有明确结论，decisions 必须为 []。
• todos：某项具体后续行动。task 尽量 ≤40 字；evidence 同时覆盖任务来源，以及（若在不同行）负责人和截止时间的句子。
  - 负责人：只有原文明示指派、承诺或认领到具体姓名，且该姓名在名单中，才可填 owner 并设 owner_status="confirmed"。原文明确共同负责的多个姓名用“、”连接。带姓名的说话人说“我来/我负责”可视为 confirmed。
  - 没提负责人、只说“我们/大家/团队/相关人员”，或无法确定个人：owner=null，owner_status="pending"，owner_note=null。
  - 原文明示的姓名不在白名单，或同一事项出现互相冲突的人名而无法唯一确认：owner=null，owner_status="conflict"，在 owner_note 简述原因，并另写一条 review_note（引用相关原句）。不得从正文猜名字。
  - 截止日期：只有当原文有明确完整日历日期（含年份或可无歧义直接确定）才设 due_status="explicit" 并把 YYYY-MM-DD 填入 due_date。根据会议日期计算“下周/明天/星期几”，或需要补全年份时，设 due_status="inferred" 并填计算后的 YYYY-MM-DD；due_source_text 写原文的日期/时间表述（如“下周三前”“12月30日前”）。
  - 会议日期为“未提供”时，绝不能把相对时间或不完整日期换算成具体日期：due_date=null，due_status="unresolved"，due_source_text 保留原文时间表述。
  - 原文没有任何截止时间：due_date=null，due_status="missing"，due_source_text=null。原文只有“尽快/回头再说”等不构成日期：due_status="unresolved"，due_source_text 写该原词。截止时间互相矛盾：due_date=null，due_status="conflict"，due_note 说明冲突，并写 review_note。
  - 不要输出 status 字段；状态由程序固定填“未开始/未開始”。
• review_notes：只放真正需要人工确认的事项，例如负责人说法冲突、被指派者不在名单、截止日期互相矛盾。其他没有指派或没有日期的普通情况只用 null 状态表示，不必写 review_note。每条都给出冲突双方的 evidence。
• unparsed_items：只放确实有实质内容、却无法归入以上分类的片段；line 写整数行号，reason 简述原因。程序会自动附上原行文字，不要重抄长原文。寒暄、玩笑、茶歇通知等无实质内容直接略过，不要列进 unparsed_items。{language_label}下同样用{language_label}写 reason。"""

_REDUCE_RULES = """你是严谨的会议纪要归并器。你收到的是同一场会议按分段抽取出的候选结果（JSON 数组）。请把它们归并为一份全局最终结果，仍然只依据这些候选里的信息。

不可违反的规则：
1. 只能使用候选中已有的 text/task/description/reason 与 evidence；不得新增事实、负责人、日期、决议或解释。引文必须从候选的 evidence 中原样沿用，不得新增候选之外的 evidence。
2. 识别并合并跨段重复：同一个讨论点、同一条决议、同一个待办只保留一条，evidence 合并去重。不要因为换个说法就重复列出。
3. 同一个待办在不同候选中负责人或截止日期不一致、又无法从候选原文明确判断谁对：owner=null 且 owner_status="conflict" 或 due_date=null 且 due_status="conflict"，在 owner_note/due_note 简述，并写入 review_notes（引用冲突双方的 evidence）。绝不能随便选一个。
4. 不要为了满足“≤8 条/≤30 字”等目标删掉彼此独立的内容；可合并同类项、尽量简洁，但语义完整优先。
5. 输出必须仍是与候选字段一致的顶层 JSON 对象：discussion_items、decisions、todos、review_notes、unparsed_items，不得再嵌套 chunks。
6. 只输出一个合法 JSON 对象，不要 Markdown 围栏或解释。evidence.line 是原文字稿行号整数。
7. 输出语言为 {language_label}：非引文文字用{language_label}。

顶层 JSON 形状：
"""

_ZH_WEEKDAYS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
_JA_WEEKDAYS = ("月曜日", "火曜日", "水曜日", "木曜日", "金曜日", "土曜日", "日曜日")


def _lang_name(language: str) -> str:
    return "日语" if language == "ja" else "简体中文"


def build_chunk_system_prompt(language: str) -> str:
    lang = _lang_name(language)
    return (
        _COMMON_RULES.replace("{language_label}", lang)
        + "\n\n"
        + _FIELD_RULES.replace("{language_label}", lang)
        + "\n\n必须输出且只输出如下形状的 JSON：\n"
        + SCHEMA_BLOCK
    )


def build_reduce_system_prompt(language: str) -> str:
    return _REDUCE_RULES.replace("{language_label}", _lang_name(language)) + SCHEMA_BLOCK


def _date_context(meeting_date: date | None, language: str) -> str:
    if meeting_date is None:
        return "未提供（不得把相对时间或不完整日期换算成具体日期）"
    weekdays = _JA_WEEKDAYS if language == "ja" else _ZH_WEEKDAYS
    return f"{meeting_date.isoformat()}（{weekdays[meeting_date.weekday()]}）"


def _names_context(names: list[str], language: str) -> str:
    if names:
        return "、".join(names)
    return "未提供（白名单为空，所有 todo 的 owner 必须是 null）" if language == "zh" else (
        "未提供（名簿が空なので、すべての todo の owner は null）"
    )


def build_chunk_user_prompt(
    chunk: Chunk,
    *,
    total_chunks: int,
    lines_count: int,
    meeting_date: date | None,
    allowed_names: list[str],
    language: str,
) -> str:
    speaker_rule = (
        "与会人白名单来自用户提供或从文字稿的行首明确识别。"
        if language == "zh"
        else "出席者名簿はユーザー指定、または文字起こしの行頭から明示的に抽出したものです。"
    )
    if language == "zh":
        segment_note = (
            f"这是第 {chunk.index + 1}/{total_chunks} 段。"
            + (
                "本段包含少量与上一段重叠的行，请照常抽取，重复项由后续归并处理。"
                if total_chunks > 1
                else "本段就是完整文字稿。"
            )
            + f"全文共 {lines_count} 行；只对本段给出的行生成条目。"
        )
    else:
        segment_note = (
            f"これは {chunk.index + 1}/{total_chunks} 番目のセグメントです。"
            + (
                "前のセグメントと少し重複する行があります。重複は後の統合で処理するので通常どおり抽出してください。"
                if total_chunks > 1
                else "このセグメントが全文です。"
            )
            + f"全文は {lines_count} 行です。このセグメントに示された行だけから項目を作ってください。"
        )
    return f"""【任务】从下面的会议文字稿分段中抽取结构化候选。
【分段】{segment_note}
【会议日期】{_date_context(meeting_date, language)}
【与会人白名单】{_names_context(allowed_names, language)}
【白名单说明】{speaker_rule}
【输出语言】{_lang_name(language)}
【注意】形如“会议日期：…/地点：…/参会人：…/主持人：…”的行是元数据，不是讨论内容，不要为它们创建条目。

【文字稿开始】
{chunk.render()}
【文字稿结束】

现在只输出 JSON 对象。"""


def build_reduce_user_prompt(
    partials: list[MinutesData],
    *,
    meeting_date: date | None,
    allowed_names: list[str],
    language: str,
) -> str:
    import json

    payload = json.dumps(
        [p.to_model_dict() for p in partials], ensure_ascii=False, indent=2
    )
    return f"""【任务】把以下 {len(partials)} 个分段的候选结果做一次全局归并，输出最终 JSON。
【会议日期】{_date_context(meeting_date, language)}
【与会人白名单】{_names_context(allowed_names, language)}
【输出语言】{_lang_name(language)}

【候选结果开始】
{payload}
【候选结果结束】

记住：只能沿用候选里的 evidence；新增、改写或编造 evidence 都会导致结果作废。只输出最终 JSON 对象。"""
