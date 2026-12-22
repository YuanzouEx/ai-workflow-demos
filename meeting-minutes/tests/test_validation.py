from __future__ import annotations

import json
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from meeting_minutes.errors import ExtractionError
from meeting_minutes.models import MinutesData
from meeting_minutes.validation import (
    collect_evidence_keys,
    parse_json_response,
    validate_extraction,
)
from tests.helpers import empty_raw, raw_json, todo_raw


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.lines = [
            "张三：我们下周三前完成报告。",
            "李四：我来负责整理附件，截止2027年1月8日。",
            "王五：我先确认口径。",
            "张三：定下来了，周五发版。",
        ]
        self.names = ["张三", "李四"]
        self.meeting_date = date(2026, 12, 15)

    def _validate(self, raw, **kwargs):
        return validate_extraction(
            raw,
            lines=self.lines,
            allowed_names=self.names,
            meeting_date=self.meeting_date,
            language="zh",
            **kwargs,
        )

    def test_empty_lists_are_valid(self):
        data = self._validate(raw_json())
        self.assertEqual(data.discussion_items, [])
        self.assertEqual(data.decisions, [])
        self.assertEqual(data.todos, [])
        self.assertEqual(data.counts()["todos"], 0)

    def test_complete_valid_item(self):
        raw = empty_raw(
            discussion_items=[
                {
                    "text": "讨论附件与报告",
                    "evidence": [
                        {"line": 1, "quote": "我们下周三前完成报告"},
                        {"line": 2, "quote": "我来负责整理附件"},
                    ],
                }
            ],
            decisions=[
                {"text": "周五发版", "evidence": [{"line": 4, "quote": "定下来了，周五发版"}]}
            ],
            todos=[todo_raw()],
            review_notes=[],
        )
        data = self._validate(raw)
        self.assertEqual(len(data.discussion_items), 1)
        self.assertEqual(len(data.discussion_items[0].evidence), 2)
        self.assertEqual(data.decisions[0].text, "周五发版")
        todo = data.todos[0]
        self.assertEqual(todo.owner, "张三")
        self.assertEqual(todo.owner_status, "confirmed")
        self.assertEqual(todo.due_date, "2027-01-08")
        self.assertEqual(todo.due_display("zh"), "2027-01-08")
        self.assertEqual(todo.due_display("ja"), "2027-01-08")
        self.assertEqual(todo.owner_display("zh"), "张三")
        self.assertEqual(data.counts()["due_unclear"], 0)

    def test_json_code_fence_tolerated(self):
        fenced = "```json\n" + raw_json() + "\n```"
        parsed = parse_json_response(fenced)
        self.assertEqual(parsed["todos"], [])
        self.assertIsInstance(self._validate(fenced), MinutesData)
        with self.assertRaises(ExtractionError):
            parse_json_response("不是 JSON")
        with self.assertRaises(ExtractionError):
            parse_json_response("[]")

    def test_evidence_is_whitespace_tolerant_and_off_by_one_is_repaired(self):
        raw = empty_raw(
            decisions=[
                {
                    "text": "周五发版",
                    "evidence": [{"line": 3, "quote": "定下来了， 周五发版"}],
                }
            ]
        )
        data = self._validate(raw)
        ev = data.decisions[0].evidence[0]
        self.assertEqual(ev.line, 4)
        self.assertEqual(ev.quote, "定下来了， 周五发版")

    def test_invented_quote_is_rejected(self):
        raw = empty_raw(
            decisions=[
                {"text": "编造结论", "evidence": [{"line": 4, "quote": "大家一致同意立刻发版"}]}
            ]
        )
        with self.assertRaises(ExtractionError) as ctx:
            self._validate(raw)
        self.assertIn("quote", str(ctx.exception))

    def test_evidence_requires_nonempty_list_in_range(self):
        bad_cases = [
            [],
            [{"line": 0, "quote": "定下来了"}],
            [{"line": 99, "quote": "定下来了"}],
            [{"line": 4, "quote": ""}],
            [{"line": True, "quote": "定下来了"}],
        ]
        for evidence in bad_cases:
            with self.subTest(evidence=evidence):
                raw = empty_raw(decisions=[{"text": "结论", "evidence": evidence}])
                with self.assertRaises(ExtractionError):
                    self._validate(raw)

    def test_missing_required_array_is_rejected(self):
        for key in ("discussion_items", "decisions", "todos"):
            raw = empty_raw()
            del raw[key]
            with self.subTest(key=key):
                with self.assertRaises(ExtractionError):
                    self._validate(raw)

    def test_optional_arrays_may_be_missing(self):
        raw = {"discussion_items": [], "decisions": [], "todos": []}
        data = self._validate(raw)
        self.assertEqual(data.review_notes, [])
        self.assertEqual(data.unparsed_items, [])

    def test_owner_outside_whitelist_becomes_conflict_note(self):
        raw = empty_raw(todos=[todo_raw(owner="王五", owner_status="confirmed")])
        todo = self._validate(raw).todos[0]
        self.assertIsNone(todo.owner)
        self.assertEqual(todo.owner_status, "conflict")
        self.assertEqual(todo.owner_display("zh"), "待定")
        self.assertIn("王五", todo.owner_note)
        self.assertIn("不在与会人名单", todo.owner_note)

    def test_owner_unknown_status_defaults_and_pending_never_displays_name(self):
        todo = self._validate(empty_raw(todos=[todo_raw(owner="李四", owner_status="")])).todos[0]
        self.assertEqual((todo.owner, todo.owner_status), ("李四", "confirmed"))
        todo = self._validate(empty_raw(todos=[todo_raw(owner="李四", owner_status="pending")])).todos[0]
        self.assertIsNone(todo.owner)
        self.assertEqual(todo.owner_display("zh"), "待定")
        todo = self._validate(empty_raw(todos=[todo_raw(owner="待定", owner_status="pending")])).todos[0]
        self.assertIsNone(todo.owner)

    def test_multiple_explicit_owners(self):
        todo = self._validate(
            empty_raw(todos=[todo_raw(owner="张三、李四", owner_status="confirmed")])
        ).todos[0]
        self.assertEqual(todo.owner, "张三、李四")
        self.assertEqual(todo.owner_status, "confirmed")
        todo_bad = self._validate(
            empty_raw(todos=[todo_raw(owner=["张三", "王五"], owner_status="confirmed")])
        ).todos[0]
        self.assertIsNone(todo_bad.owner)
        self.assertEqual(todo_bad.owner_status, "conflict")
        self.assertIn("王五", todo_bad.owner_note)

    def test_no_whitelist_never_confirms_owner(self):
        data = validate_extraction(
            raw_json(todos=[todo_raw(owner="张三", owner_status="confirmed")]),
            lines=self.lines,
            allowed_names=[],
            meeting_date=self.meeting_date,
        )
        self.assertIsNone(data.todos[0].owner)
        self.assertEqual(data.todos[0].owner_status, "conflict")

    def test_due_status_rendering(self):
        cases = [
            (todo_raw(due_status="explicit", due_date="2027-01-08"), "2027-01-08", "explicit"),
            (
                todo_raw(
                    due_status="inferred",
                    due_date="2026-12-23",
                    due_source_text="下周三前",
                ),
                "2026-12-23（推定）",
                "inferred",
            ),
            (
                todo_raw(
                    due_status="unresolved",
                    due_date=None,
                    due_source_text="下周三前",
                ),
                "待确认（原文：下周三前）",
                "unresolved",
            ),
            (
                todo_raw(due_status="conflict", due_date=None, due_source_text=None),
                "未明确（原文冲突）",
                "conflict",
            ),
            (
                todo_raw(due_status="missing", due_date=None, due_source_text=None),
                "未明确",
                "missing",
            ),
        ]
        for raw_todo, expected_display, expected_status in cases:
            with self.subTest(expected_status=expected_status):
                todo = self._validate(empty_raw(todos=[raw_todo])).todos[0]
                self.assertEqual(todo.due_status, expected_status)
                self.assertEqual(todo.due_display("zh"), expected_display)

    def test_due_inferred_is_not_accepted_without_meeting_date(self):
        raw = todo_raw(
            due_status="inferred", due_date="2026-12-23", due_source_text="下周三前"
        )
        data = validate_extraction(
            raw_json(todos=[raw]),
            lines=self.lines,
            allowed_names=self.names,
            meeting_date=None,
            language="zh",
        )
        todo = data.todos[0]
        self.assertIsNone(todo.due_date)
        self.assertEqual(todo.due_status, "unresolved")
        self.assertEqual(todo.due_source_text, "下周三前")
        self.assertEqual(todo.due_display("zh"), "待确认（原文：下周三前）")
        self.assertTrue(todo.due_note)

    def test_invalid_due_date_falls_back_with_note(self):
        todo = self._validate(
            empty_raw(todos=[todo_raw(due_status="explicit", due_date="2026-13-40", due_source_text=None)])
        ).todos[0]
        self.assertIsNone(todo.due_date)
        self.assertEqual(todo.due_status, "missing")
        self.assertTrue(todo.due_note)
        todo2 = self._validate(
            empty_raw(todos=[todo_raw(due_status="explicit", due_date="not-a-date", due_source_text="某天")])
        ).todos[0]
        self.assertEqual(todo2.due_status, "unresolved")
        self.assertEqual(todo2.due_source_text, "某天")

    def test_auto_due_note_in_japanese(self):
        todo = validate_extraction(
            raw_json(todos=[todo_raw(owner="王五", owner_status="confirmed")]),
            lines=self.lines,
            allowed_names=self.names,
            meeting_date=self.meeting_date,
            language="ja",
        ).todos[0]
        self.assertIn("出席者名簿", todo.owner_note)

    def test_review_notes_and_unparsed(self):
        raw = empty_raw(
            review_notes=[
                {
                    "description": "负责人冲突",
                    "evidence": [{"line": 2, "quote": "我来负责整理附件"}],
                }
            ],
            unparsed_items=[
                {"line": 3, "reason": "无法归类"},
                {"line": 3, "reason": "重复行"},
            ],
        )
        data = self._validate(raw)
        self.assertEqual(len(data.review_notes), 1)
        self.assertEqual(data.review_notes[0].description, "负责人冲突")
        self.assertEqual(len(data.unparsed_items), 1)
        self.assertEqual(data.unparsed_items[0].line, 3)
        self.assertEqual(data.unparsed_items[0].reason, "无法归类")
        for bad in (
            {"review_notes": [{"description": "x", "evidence": []}]},
            {"unparsed_items": [{"line": 99, "reason": "x"}]},
            {"unparsed_items": [{"line": 0, "reason": "x"}]},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ExtractionError):
                    self._validate(empty_raw(**bad))

    def test_reduce_cannot_introduce_new_evidence(self):
        raw = empty_raw(
            decisions=[{"text": "周五发版", "evidence": [{"line": 4, "quote": "定下来了，周五发版"}]}]
        )
        allowed = {(4, "定下来了，周五发版")}
        data = self._validate(raw, allowed_evidence=allowed)
        self.assertEqual(len(data.decisions), 1)
        allowed_wrong = {(4, "下周三前完成报告")}
        with self.assertRaises(ExtractionError) as ctx:
            self._validate(raw, allowed_evidence=allowed_wrong)
        self.assertIn("不得新增", str(ctx.exception))

    def test_collect_evidence_keys(self):
        raw = empty_raw(
            decisions=[{"text": "周五发版", "evidence": [{"line": 4, "quote": "定下来了，周五发版"}]}]
        )
        keys = collect_evidence_keys(self._validate(raw))
        self.assertIn((4, "定下来了，周五发版"), keys)

    def test_model_dict_round_trip_shape(self):
        todo = self._validate(empty_raw(todos=[todo_raw()])).todos[0]
        d = todo.to_dict("zh")
        self.assertEqual(d["status"], "未开始")
        self.assertEqual(d["owner_display"], "张三")
        self.assertEqual(todo.to_dict("ja")["status"], "未開始")
        self.assertEqual(set(self._validate(raw_json()).to_model_dict()), set(empty_raw()))

    def test_long_item_text_is_never_truncated_by_validation(self):
        long_text = "这是一个刻意写得很长的讨论事项，用来确认软上限不会被代码机械截断，也不会悄悄丢掉后半句的关键信息与依据。"
        self.assertGreater(len(long_text), 30)
        raw = empty_raw(
            discussion_items=[
                {"text": long_text, "evidence": [{"line": 4, "quote": "定下来了，周五发版"}]}
            ]
        )
        data = self._validate(raw)
        self.assertEqual(data.discussion_items[0].text, long_text)
        self.assertFalse(data.discussion_items[0].text.endswith("…"))


if __name__ == "__main__":
    unittest.main()
