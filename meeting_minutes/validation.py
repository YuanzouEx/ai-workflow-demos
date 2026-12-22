"""Strict parsing and validation of the model's evidence-bearing JSON."""

from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from .errors import ExtractionError
from .i18n import tr
from .models import (
    Decision,
    DiscussionItem,
    Evidence,
    MinutesData,
    ReviewNote,
    TodoItem,
    UnparsedItem,
)
from .text_utils import compact_ws

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_OWNER_PLACEHOLDERS = {"待定", "未定", "待確認", "未指定", "TBD", "tbd", "None", "null", ""}
_OWNER_STATUSES = {"confirmed", "pending", "conflict"}
_DUE_STATUSES = {"explicit", "inferred", "missing", "unresolved", "conflict"}


def _clean_text(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def parse_json_response(raw: str) -> dict[str, Any]:
    """Accept a JSON object, optionally wrapped in a Markdown code fence."""

    if not isinstance(raw, str) or not raw.strip():
        raise ExtractionError("模型没有返回任何内容。")
    text = raw.strip().lstrip("\ufeff")
    if text.startswith("```"):
        lines = text.splitlines()
        if lines:
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        parsed = json.loads(text)
    except (ValueError, TypeError):
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise ExtractionError("模型输出不是合法 JSON，且找不到 JSON 对象。")
        try:
            parsed = json.loads(text[start : end + 1])
        except (ValueError, TypeError) as exc:
            raise ExtractionError(f"模型输出不是合法 JSON：{exc}") from exc
    if not isinstance(parsed, dict):
        raise ExtractionError("模型输出的 JSON 顶层必须是对象。")
    return parsed


def _as_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


class _Validator:
    def __init__(
        self,
        lines: list[str],
        allowed_names: list[str],
        meeting_date: date | None,
        language: str,
        allowed_evidence: set[tuple[int, str]] | None,
    ) -> None:
        self.lines = lines
        self.compact_lines = [compact_ws(line) for line in lines]
        self.allowed_names = list(dict.fromkeys(n for n in allowed_names if n))
        self.allowed_set = set(self.allowed_names)
        self.meeting_date = meeting_date
        self.language = language
        self.allowed_evidence = allowed_evidence

    def _evidence(self, raw: Any, path: str) -> list[Evidence]:
        if not isinstance(raw, list) or not raw:
            raise ExtractionError(f"{path}: evidence 必须是非空数组。")
        result: list[Evidence] = []
        seen: set[tuple[int, str]] = set()
        for idx, entry in enumerate(raw):
            item_path = f"{path}.evidence[{idx}]"
            if not isinstance(entry, dict):
                raise ExtractionError(f"{item_path}: 必须是对象。")
            line = _as_int(entry.get("line"))
            quote = _clean_text(entry.get("quote"))
            if line is None or not (1 <= line <= len(self.lines)):
                raise ExtractionError(f"{item_path}: line 不在文字稿行号范围内。")
            if not quote:
                raise ExtractionError(f"{item_path}: quote 不能为空。")
            qcompact = compact_ws(quote)
            qtry = qcompact.strip("“”\"'「」『』…")
            if not qtry:
                raise ExtractionError(f"{item_path}: quote 不能为空。")
            target = line
            found = bool(qtry) and qtry in self.compact_lines[line - 1]
            if not found:
                matches = [
                    i + 1
                    for i, compact in enumerate(self.compact_lines)
                    if compact and qtry in compact
                ]
                if len(matches) == 1:
                    target = matches[0]
                    found = True
            if not found:
                raise ExtractionError(
                    f"{item_path}: quote 不是第 {line} 行的原文连续片段（模型可能改写或编造了引文）。"
                )
            if self.allowed_evidence is not None and (target, qtry) not in self.allowed_evidence:
                raise ExtractionError(f"{item_path}: 归并阶段不得新增候选之外的证据。")
            key = (target, qtry)
            if key in seen:
                continue
            seen.add(key)
            # Keep the actual substring from the transcript for display fidelity.
            result.append(Evidence(line=target, quote=quote))
        if not result:
            raise ExtractionError(f"{path}: evidence 去重后为空。")
        return result

    def _text_evidence_items(self, raw: Any, key: str) -> list[DiscussionItem] | list[Decision]:
        entries = raw.get(key)
        if not isinstance(entries, list):
            raise ExtractionError(f"{key}: 必须是数组。")
        result = []
        for idx, entry in enumerate(entries):
            path = f"{key}[{idx}]"
            if not isinstance(entry, dict):
                raise ExtractionError(f"{path}: 必须是对象。")
            text = _clean_text(entry.get("text"))
            if not text:
                raise ExtractionError(f"{path}: text 不能为空。")
            evidence = self._evidence(entry.get("evidence"), path)
            if key == "discussion_items":
                result.append(DiscussionItem(text=text, evidence=evidence))
            else:
                result.append(Decision(text=text, evidence=evidence))
        return result

    def _owner(self, entry: dict[str, Any], path: str) -> tuple[str | None, str, str | None]:
        raw_owner = entry.get("owner")
        raw_status = _clean_text(entry.get("owner_status")).lower()
        note = _clean_text(entry.get("owner_note")) or None
        names: list[str] = []
        if isinstance(raw_owner, list):
            names = [_clean_text(n) for n in raw_owner if _clean_text(n)]
        elif isinstance(raw_owner, str) and raw_owner.strip():
            cleaned = raw_owner.strip()
            if cleaned not in _OWNER_PLACEHOLDERS:
                names = [p.strip() for p in re.split(r"[、，,;；]+", cleaned) if p.strip()]
        names = [n for n in names if n not in _OWNER_PLACEHOLDERS]
        if raw_status not in _OWNER_STATUSES:
            raw_status = "confirmed" if names else "pending"
        if raw_status == "confirmed":
            if not names:
                return None, "pending", note
            bad = [n for n in names if n not in self.allowed_set]
            if bad:
                auto = tr(self.language, "auto_owner_not_in_roster", name="、".join(bad))
                note = f"{note}；{auto}" if note else auto
                return None, "conflict", note
            return "、".join(dict.fromkeys(names)), "confirmed", note
        # pending/conflict rows never display a guessed name
        return None, raw_status, note

    def _due(
        self, entry: dict[str, Any], path: str
    ) -> tuple[str | None, str, str | None, str | None]:
        raw_date = entry.get("due_date")
        raw_status = _clean_text(entry.get("due_status")).lower()
        source = _clean_text(entry.get("due_source_text")) or None
        note = _clean_text(entry.get("due_note")) or None
        date_text = _clean_text(raw_date) if raw_date is not None else ""
        if raw_status not in _DUE_STATUSES:
            raw_status = "explicit" if date_text else "missing"

        # Do not allow an inferred date when no meeting-date anchor was supplied.
        if raw_status == "inferred" and self.meeting_date is None:
            source = source or (date_text if date_text else None)
            if source:
                note = f"{note}；{tr(self.language, 'auto_due_invalid')}" if note else tr(
                    self.language, "auto_due_invalid"
                )
                return None, "unresolved", source, note
            return None, "missing", None, note

        if raw_status in {"explicit", "inferred"}:
            valid = bool(date_text) and bool(_ISO_DATE_RE.match(date_text))
            if valid:
                try:
                    date.fromisoformat(date_text)
                except ValueError:
                    valid = False
            if not valid:
                auto = tr(self.language, "auto_due_invalid")
                note = f"{note}；{auto}" if note else auto
                fallback_status = "unresolved" if source else "missing"
                return None, fallback_status, source, note
            if not source:
                source = date_text
            return date_text, raw_status, source, note

        # missing / unresolved / conflict rows must not expose a concrete date
        if raw_status == "unresolved" and not source:
            raw_status = "missing"
        return None, raw_status, source, note

    def _todos(self, raw: Any) -> list[TodoItem]:
        if not isinstance(raw, list):
            raise ExtractionError("todos: 必须是数组。")
        result: list[TodoItem] = []
        for idx, entry in enumerate(raw):
            path = f"todos[{idx}]"
            if not isinstance(entry, dict):
                raise ExtractionError(f"{path}: 必须是对象。")
            task = _clean_text(entry.get("task"))
            if not task:
                raise ExtractionError(f"{path}: task 不能为空。")
            evidence = self._evidence(entry.get("evidence"), path)
            owner, owner_status, owner_note = self._owner(entry, path)
            due_date, due_status, due_source, due_note = self._due(entry, path)
            result.append(
                TodoItem(
                    task=task,
                    owner=owner,
                    owner_status=owner_status,
                    owner_note=owner_note,
                    due_date=due_date,
                    due_status=due_status,
                    due_source_text=due_source,
                    due_note=due_note,
                    evidence=evidence,
                )
            )
        return result

    def _review_notes(self, raw: Any) -> list[ReviewNote]:
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise ExtractionError("review_notes: 必须是数组。")
        result: list[ReviewNote] = []
        for idx, entry in enumerate(raw):
            path = f"review_notes[{idx}]"
            if not isinstance(entry, dict):
                raise ExtractionError(f"{path}: 必须是对象。")
            description = _clean_text(entry.get("description"))
            if not description:
                raise ExtractionError(f"{path}: description 不能为空。")
            evidence = self._evidence(entry.get("evidence"), path)
            result.append(ReviewNote(description=description, evidence=evidence))
        return result

    def _unparsed(self, raw: Any) -> list[UnparsedItem]:
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise ExtractionError("unparsed_items: 必须是数组。")
        result: list[UnparsedItem] = []
        seen: set[int] = set()
        for idx, entry in enumerate(raw):
            path = f"unparsed_items[{idx}]"
            if not isinstance(entry, dict):
                raise ExtractionError(f"{path}: 必须是对象。")
            line = _as_int(entry.get("line"))
            if line is None or not (1 <= line <= len(self.lines)):
                raise ExtractionError(f"{path}: line 不在文字稿行号范围内。")
            if line in seen:
                continue
            seen.add(line)
            result.append(UnparsedItem(line=line, reason=_clean_text(entry.get("reason"))))
        return result

    def run(self, raw: dict[str, Any]) -> MinutesData:
        discussion = self._text_evidence_items(raw, "discussion_items")
        decisions = self._text_evidence_items(raw, "decisions")
        todos = self._todos(raw.get("todos"))
        notes = self._review_notes(raw.get("review_notes"))
        unparsed = self._unparsed(raw.get("unparsed_items"))
        return MinutesData(
            discussion_items=list(discussion),
            decisions=list(decisions),
            todos=todos,
            review_notes=notes,
            unparsed_items=unparsed,
        )


def validate_extraction(
    raw: str | dict[str, Any],
    *,
    lines: list[str],
    allowed_names: list[str],
    meeting_date: date | None,
    language: str = "zh",
    allowed_evidence: set[tuple[int, str]] | None = None,
) -> MinutesData:
    parsed = parse_json_response(raw) if isinstance(raw, str) else raw
    if not isinstance(parsed, dict):
        raise ExtractionError("模型输出必须是一个 JSON 对象。")
    return _Validator(lines, allowed_names, meeting_date, language, allowed_evidence).run(parsed)


def collect_evidence_keys(data: MinutesData) -> set[tuple[int, str]]:
    keys: set[tuple[int, str]] = set()
    for item in [*data.discussion_items, *data.decisions, *data.todos, *data.review_notes]:
        for evidence in item.evidence:
            keys.add((evidence.line, compact_ws(evidence.quote).strip("“”\"'「」『』…")))
    return keys
