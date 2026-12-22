"""Deterministic plain-text rendering of the same structured facts."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from .i18n import tr
from .models import Evidence, MinutesData

if TYPE_CHECKING:  # pragma: no cover
    from .service import GenerationOutcome


def format_evidence_inline(evidence: list[Evidence], language: str = "zh") -> str:
    pieces = [
        tr(language, "evidence_item", line=e.line, quote=e.quote) for e in evidence
    ]
    return tr(language, "evidence_inline", items=tr(language, "evidence_join").join(pieces))


def collect_review_entries(data: MinutesData) -> list[tuple[str, list[Evidence]]]:
    """Review notes plus visible todo-level warnings (without obvious duplicates)."""

    entries: list[tuple[str, list[Evidence]]] = [
        (note.description, list(note.evidence)) for note in data.review_notes
    ]
    existing = " ".join(note.description for note in data.review_notes)
    for todo in data.todos:
        notes = [n for n in (todo.owner_note, todo.due_note) if n]
        uncovered = [n for n in notes if n not in existing]
        if uncovered:
            entries.append((f"{todo.task}：{'；'.join(uncovered)}", list(todo.evidence)))
    return entries


def render_plain_text(outcome: "GenerationOutcome") -> str:
    meta = outcome.meta
    lang = meta.language
    data = outcome.data
    out: list[str] = []
    if outcome.demo:
        out.append(tr(lang, "demo_banner"))
    out.append(meta.title)
    out.append(f"{tr(lang, 'meeting_date_label')}：{meta.meeting_date_display()}")
    out.append(f"{tr(lang, 'location_label')}：{meta.location_display()}")
    out.append(f"{tr(lang, 'attendees_label')}：{meta.attendees_display()}")
    out.append(f"{tr(lang, 'generated_at_label')}：{meta.generated_at_display()}")
    out.append("")

    out.append(tr(lang, "section_discussion"))
    if data.discussion_items:
        for item in data.discussion_items:
            out.append(f"• {item.text}")
    else:
        out.append(tr(lang, "no_discussion"))
    out.append("")

    out.append(tr(lang, "section_decisions"))
    if data.decisions:
        for idx, decision in enumerate(data.decisions, start=1):
            out.append(f"{idx}. {decision.text}")
    else:
        out.append(tr(lang, "no_decisions"))
    out.append("")

    out.append(tr(lang, "section_todos"))
    if data.todos:
        for idx, todo in enumerate(data.todos, start=1):
            separator = tr(lang, "todo_meta_separator")
            out.append(
                f"{idx}. {todo.task}{separator}"
                f"{tr(lang, 'owner_label')}：{todo.owner_display(lang)}{separator}"
                f"{tr(lang, 'due_label')}：{todo.due_display(lang)}{separator}"
                f"{tr(lang, 'status_label')}：{tr(lang, 'status_not_started')}"
            )
    else:
        out.append(tr(lang, "no_todos"))
    out.append("")

    out.append(tr(lang, "section_notes"))
    review_entries = collect_review_entries(data)
    if review_entries:
        out.append(f"{tr(lang, 'review_heading')}：")
        for idx, (description, evidence) in enumerate(review_entries, start=1):
            out.append(f"{idx}. {description}")
            if evidence:
                out.append(f"   {format_evidence_inline(evidence, lang)}")
    if data.unparsed_items:
        out.append(f"{tr(lang, 'unparsed_heading')}：")
        for item in data.unparsed_items:
            text = ""
            if 1 <= item.line <= len(outcome.lines):
                text = outcome.lines[item.line - 1]
            reason = f"（{item.reason}）" if item.reason else ""
            out.append(tr(lang, "line_ref", line=item.line, text=text) + reason)
    out.append(tr(lang, "ai_statement"))
    return "\n".join(out).rstrip() + "\n"


def render_json_text(outcome: "GenerationOutcome") -> str:
    return json.dumps(outcome.to_json_dict(), ensure_ascii=False, indent=2) + "\n"
