"""Typed, evidence-bearing result model and display helpers."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .i18n import tr


@dataclass(frozen=True)
class Evidence:
    line: int
    quote: str

    def to_dict(self) -> dict[str, Any]:
        return {"line": self.line, "quote": self.quote}


@dataclass
class DiscussionItem:
    text: str
    evidence: list[Evidence]

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "evidence": [e.to_dict() for e in self.evidence]}


@dataclass
class Decision:
    text: str
    evidence: list[Evidence]

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "evidence": [e.to_dict() for e in self.evidence]}


@dataclass
class TodoItem:
    task: str
    owner: str | None
    owner_status: str  # confirmed | pending | conflict
    owner_note: str | None
    due_date: str | None  # ISO date only when explicit/inferred
    due_status: str  # explicit | inferred | missing | unresolved | conflict
    due_source_text: str | None
    due_note: str | None
    evidence: list[Evidence]

    def owner_display(self, language: str = "zh") -> str:
        if self.owner and self.owner_status == "confirmed":
            return self.owner
        return tr(language, "owner_pending")

    def due_display(self, language: str = "zh") -> str:
        if self.due_status == "explicit" and self.due_date:
            return self.due_date
        if self.due_status == "inferred" and self.due_date:
            return f"{self.due_date}{tr(language, 'due_inferred_suffix')}"
        if self.due_status == "conflict":
            return tr(language, "due_conflict")
        if self.due_status == "unresolved" and self.due_source_text:
            return tr(language, "due_unresolved", source=self.due_source_text)
        return tr(language, "due_missing")

    def to_dict(self, language: str = "zh") -> dict[str, Any]:
        return {
            "task": self.task,
            "owner": self.owner,
            "owner_status": self.owner_status,
            "owner_display": self.owner_display(language),
            "owner_note": self.owner_note,
            "due_date": self.due_date,
            "due_status": self.due_status,
            "due_source_text": self.due_source_text,
            "due_display": self.due_display(language),
            "due_note": self.due_note,
            "status": tr(language, "status_not_started"),
            "evidence": [e.to_dict() for e in self.evidence],
        }


@dataclass
class ReviewNote:
    description: str
    evidence: list[Evidence]

    def to_dict(self) -> dict[str, Any]:
        return {
            "description": self.description,
            "evidence": [e.to_dict() for e in self.evidence],
        }


@dataclass
class UnparsedItem:
    line: int
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"line": self.line, "reason": self.reason}


@dataclass
class MinutesData:
    discussion_items: list[DiscussionItem]
    decisions: list[Decision]
    todos: list[TodoItem]
    review_notes: list[ReviewNote]
    unparsed_items: list[UnparsedItem]

    def to_model_dict(self) -> dict[str, Any]:
        """The schema shape accepted back from / sent to the model."""

        return {
            "discussion_items": [i.to_dict() for i in self.discussion_items],
            "decisions": [d.to_dict() for d in self.decisions],
            "todos": [
                {
                    "task": t.task,
                    "owner": t.owner,
                    "owner_status": t.owner_status,
                    "owner_note": t.owner_note,
                    "due_date": t.due_date,
                    "due_status": t.due_status,
                    "due_source_text": t.due_source_text,
                    "due_note": t.due_note,
                    "evidence": [e.to_dict() for e in t.evidence],
                }
                for t in self.todos
            ],
            "review_notes": [n.to_dict() for n in self.review_notes],
            "unparsed_items": [u.to_dict() for u in self.unparsed_items],
        }

    def to_dict(self, language: str = "zh", lines: list[str] | None = None) -> dict[str, Any]:
        unparsed = []
        for item in self.unparsed_items:
            payload = item.to_dict()
            if lines and 1 <= item.line <= len(lines):
                payload["text"] = lines[item.line - 1]
            unparsed.append(payload)
        return {
            "discussion_items": [i.to_dict() for i in self.discussion_items],
            "decisions": [d.to_dict() for d in self.decisions],
            "todos": [t.to_dict(language) for t in self.todos],
            "review_notes": [n.to_dict() for n in self.review_notes],
            "unparsed_items": unparsed,
        }

    def counts(self) -> dict[str, int]:
        return {
            "discussion": len(self.discussion_items),
            "decisions": len(self.decisions),
            "todos": len(self.todos),
            "owner_pending": sum(1 for t in self.todos if not (t.owner and t.owner_status == "confirmed")),
            "due_unclear": sum(
                1 for t in self.todos if t.due_status in {"missing", "unresolved", "conflict"}
            ),
            "due_inferred": sum(1 for t in self.todos if t.due_status == "inferred"),
            "review_notes": len(self.review_notes),
            "unparsed": len(self.unparsed_items),
        }
