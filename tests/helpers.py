"""Shared, network-free test helpers."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class ScriptedProvider:
    def __init__(self, actions: list[Any], kind: str = "fake") -> None:
        self.actions = list(actions)
        self.calls: list[dict[str, str]] = []
        self.kind = kind

    def complete(self, *, system: str, user: str) -> str:
        self.calls.append({"system": system, "user": user})
        if not self.actions:
            raise AssertionError("ScriptedProvider ran out of actions")
        action = self.actions.pop(0)
        if isinstance(action, Exception):
            raise action
        if callable(action):
            return action(system, user)
        return action


def empty_raw(**overrides: Any) -> dict[str, Any]:
    raw: dict[str, Any] = {
        "discussion_items": [],
        "decisions": [],
        "todos": [],
        "review_notes": [],
        "unparsed_items": [],
    }
    raw.update(overrides)
    return raw


def raw_json(**overrides: Any) -> str:
    return json.dumps(empty_raw(**overrides), ensure_ascii=False)


def todo_raw(**overrides: Any) -> dict[str, Any]:
    base = {
        "task": "完成报告",
        "owner": "张三",
        "owner_status": "confirmed",
        "owner_note": None,
        "due_date": "2027-01-08",
        "due_status": "explicit",
        "due_source_text": "2027年1月8日",
        "due_note": None,
        "evidence": [{"line": 2, "quote": "我来负责整理附件，截止2027年1月8日"}],
    }
    base.update(overrides)
    return base
