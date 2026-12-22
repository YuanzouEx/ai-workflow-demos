"""Small, dependency-free UI/doc labels for the two supported output languages."""

from __future__ import annotations

_ZH = {
    "fallback_title": "会议纪要",
    "meeting_date_label": "会议日期",
    "location_label": "地点",
    "attendees_label": "与会人员",
    "generated_at_label": "纪要整理时间",
    "missing_value": "未提供",
    "transcript_source_suffix": "（从文字稿识别）",
    "attendee_transcript_suffix": "（从文字稿识别）",
    "section_discussion": "一、核心讨论事项",
    "section_decisions": "二、决议事项",
    "section_todos": "三、待办事项",
    "section_notes": "四、备注",
    "no_discussion": "本次会议记录未包含可整理的讨论事项。",
    "no_decisions": "本次会议无明确决议",
    "no_todos": "本次会议无待办事项",
    "todo_headers": ["序号", "待办事项", "负责人", "截止日期", "状态"],
    "status_not_started": "未开始",
    "owner_pending": "待定",
    "due_missing": "未明确",
    "due_inferred_suffix": "（推定）",
    "due_unresolved": "待确认（原文：{source}）",
    "due_conflict": "未明确（原文冲突）",
    "ai_statement": "本纪要由 AI 辅助整理，请与会人员确认后签字",
    "review_heading": "需人工确认",
    "unparsed_heading": "未能解析的原文",
    "line_ref": "第 {line} 行：{text}",
    "evidence_inline": "原文：{items}",
    "evidence_item": "第 {line} 行「{quote}」",
    "evidence_join": "；",
    "appendix_title": "附录：原文依据对照",
    "appendix_intro": "以下为 AI 整理所依据的原文片段，仅供核对；引文保持文字稿原样。",
    "appendix_headers": ["对应内容", "原文行号", "原文引文"],
    "label_discussion": "核心讨论 {index}",
    "label_decision": "决议事项 {index}",
    "label_todo": "待办事项 {index}",
    "label_review": "需人工确认 {index}",
    "demo_banner": "演示模式｜使用预置示例响应，非真实 AI 整理",
    "failure_heading": "AI 整理失败，请人工处理",
    "failure_reason_label": "原因",
    "raw_transcript_heading": "原始文字稿",
    "auto_owner_not_in_roster": "被指派者不在与会人名单：{name}",
    "auto_due_invalid": "模型给出的截止日期无法解析，已回退为待确认。",
    "plain_no_decisions": "本次会议无明确决议",
    "todo_meta_separator": "｜",
    "owner_label": "负责人",
    "due_label": "截止日期",
    "status_label": "状态",
}

_JA = {
    "fallback_title": "議事録",
    "meeting_date_label": "開催日",
    "location_label": "開催場所",
    "attendees_label": "出席者",
    "generated_at_label": "議事録作成日時",
    "missing_value": "未提供",
    "transcript_source_suffix": "（文字起こしから抽出）",
    "attendee_transcript_suffix": "（文字起こしから抽出）",
    "section_discussion": "一、主な協議事項",
    "section_decisions": "二、決定事項",
    "section_todos": "三、ToDo事項",
    "section_notes": "四、備考",
    "no_discussion": "今回の文字起こしには整理可能な協議事項がありませんでした。",
    "no_decisions": "本会議では明確な決定事項はありませんでした。",
    "no_todos": "本会議ではToDo事項はありません。",
    "todo_headers": ["No.", "ToDo事項", "担当者", "期限", "ステータス"],
    "status_not_started": "未開始",
    "owner_pending": "未定",
    "due_missing": "未定",
    "due_inferred_suffix": "（推定）",
    "due_unresolved": "要確認（原文：{source}）",
    "due_conflict": "未定（原文に矛盾）",
    "ai_statement": "本議事録は AI の補助により作成されました。出席者の確認と署名をお願いいたします。",
    "review_heading": "要確認事項",
    "unparsed_heading": "解析できなかった原文",
    "line_ref": "第 {line} 行：{text}",
    "evidence_inline": "原文：{items}",
    "evidence_item": "第 {line} 行「{quote}」",
    "evidence_join": "；",
    "appendix_title": "付録：原文根拠対照",
    "appendix_intro": "以下は AI 整理の根拠となった原文の抜粋です。確認用であり、引用は原文のままです。",
    "appendix_headers": ["対応内容", "原文行番号", "原文引用"],
    "label_discussion": "主な協議事項 {index}",
    "label_decision": "決定事項 {index}",
    "label_todo": "ToDo事項 {index}",
    "label_review": "要確認事項 {index}",
    "demo_banner": "デモモード｜事前定義した応答を使用しており、実際の AI 整理ではありません",
    "failure_heading": "AI による整理に失敗しました。手動で処理してください",
    "failure_reason_label": "理由",
    "raw_transcript_heading": "元の文字起こし",
    "auto_owner_not_in_roster": "担当者が出席者名簿にいません：{name}",
    "auto_due_invalid": "モデルが返した期日を解釈できないため、要確認へ戻しました。",
    "plain_no_decisions": "本会議では明確な決定事項はありませんでした。",
    "todo_meta_separator": "｜",
    "owner_label": "担当者",
    "due_label": "期限",
    "status_label": "ステータス",
}


TRANSLATIONS = {"zh": _ZH, "ja": _JA}
SUPPORTED_LANGUAGES = tuple(TRANSLATIONS)


def tr(lang: str, key: str, **kwargs) -> str:
    """Return a translated label. Unknown languages fall back to Chinese."""

    table = TRANSLATIONS.get(lang, _ZH)
    if key not in table:
        table = _ZH
    value = table[key]
    if isinstance(value, str) and kwargs:
        return value.format(**kwargs)
    return value
