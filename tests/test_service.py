from __future__ import annotations

import json
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from meeting_minutes.chunking import plan_chunks
from meeting_minutes.config import Limits
from meeting_minutes.demo_data import (
    DEMO_ATTENDEES,
    DEMO_LOCATION,
    DEMO_MEETING_DATE,
    load_demo_sample_text,
)
from meeting_minutes.errors import (
    AIFailure,
    InputError,
    PermanentProviderError,
    TransientProviderError,
)
from meeting_minutes.providers import DemoProvider, RetryingProvider
from meeting_minutes.service import GenerationRequest, MinutesService
from tests.helpers import ScriptedProvider, empty_raw, raw_json

TEXT = (
    "张三：我们下周三前完成报告。\n"
    "李四：我来负责整理附件，截止2027年1月8日。\n"
    "张三：定下来了，周五发版。"
)


def valid_single_raw():
    return raw_json(
        discussion_items=[
            {
                "text": "完成报告并整理附件",
                "evidence": [{"line": 1, "quote": "我们下周三前完成报告"}],
            }
        ],
        decisions=[
            {"text": "周五发版", "evidence": [{"line": 3, "quote": "定下来了，周五发版"}]}
        ],
        todos=[
            {
                "task": "完成报告",
                "owner": "张三",
                "owner_status": "confirmed",
                "owner_note": None,
                "due_date": "2026-12-23",
                "due_status": "inferred",
                "due_source_text": "下周三前",
                "due_note": None,
                "evidence": [{"line": 1, "quote": "我们下周三前完成报告"}],
            },
            {
                "task": "整理附件",
                "owner": "李四",
                "owner_status": "confirmed",
                "owner_note": None,
                "due_date": "2027-01-08",
                "due_status": "explicit",
                "due_source_text": "2027年1月8日",
                "due_note": None,
                "evidence": [{"line": 2, "quote": "我来负责整理附件，截止2027年1月8日"}],
            },
        ],
    )


class ServiceTests(unittest.TestCase):
    def test_single_chunk_generation(self):
        provider = ScriptedProvider([valid_single_raw()])
        service = MinutesService(provider)
        outcome = service.generate(
            GenerationRequest(
                text=TEXT,
                meeting_date=date(2026, 12, 15),
                generated_at=datetime(2026, 12, 22, 17, 0, tzinfo=timezone(timedelta(hours=8))),
            )
        )
        self.assertEqual(len(provider.calls), 1)
        self.assertFalse(outcome.demo)
        self.assertEqual(outcome.chunk_count, 1)
        self.assertEqual(outcome.planned_model_calls, 1)
        self.assertEqual(outcome.meta.title, "会议纪要")  # first line is a speaker line
        self.assertEqual(outcome.meta.attendees, ["张三", "李四"])
        self.assertEqual(outcome.meta.attendee_source, "transcript")
        self.assertEqual(outcome.meta.meeting_date, date(2026, 12, 15))
        self.assertEqual(outcome.meta.location, None)
        self.assertEqual(outcome.meta.location_display(), "未提供")
        self.assertEqual(outcome.counts()["todos"], 2)
        self.assertEqual(outcome.counts()["due_inferred"], 1)
        self.assertEqual(outcome.counts()["owner_pending"], 0)
        self.assertEqual(outcome.data.todos[0].due_display("zh"), "2026-12-23（推定）")
        self.assertIn("你是严谨的会议纪要抽取器", provider.calls[0]["system"])
        self.assertIn("[L0001] 张三：我们下周三前完成报告。", provider.calls[0]["user"])
        self.assertIn("2026-12-15（星期二）", provider.calls[0]["user"])
        self.assertIn("张三、李四", provider.calls[0]["user"])
        self.assertIn("简体中文", provider.calls[0]["system"])

    def test_metadata_request_overrides(self):
        provider = ScriptedProvider([raw_json()])
        service = MinutesService(provider)
        outcome = service.generate(
            GenerationRequest(
                text="内部标题\n张三：内容。",
                title="  自定义\n标题 ",
                meeting_date=date(2026, 12, 15),
                attendees=["李四", "王五"],
                location="二楼会议室",
                language="ja",
            )
        )
        self.assertEqual(outcome.meta.title, "自定义 标题")
        self.assertEqual(outcome.meta.attendees, ["李四", "王五"])
        self.assertEqual(outcome.meta.attendee_source, "provided")
        self.assertEqual(outcome.meta.location_display(), "二楼会议室")
        self.assertEqual(outcome.meta.language, "ja")
        self.assertIn("日语", provider.calls[0]["system"])
        self.assertEqual(outcome.data.counts()["todos"], 0)

    def test_meeting_date_and_location_are_read_from_explicit_transcript_metadata(self):
        text = (
            "数据评审会\n"
            "会议日期：2026-12-22\n"
            "地点：公司三楼大会议室\n"
            "张三：我明天前发接口清单。"
        )
        raw = raw_json(
            todos=[
                {
                    "task": "发接口清单",
                    "owner": "张三",
                    "owner_status": "confirmed",
                    "owner_note": None,
                    "due_date": "2026-12-23",
                    "due_status": "inferred",
                    "due_source_text": "明天前",
                    "due_note": None,
                    "evidence": [{"line": 4, "quote": "我明天前发接口清单"}],
                }
            ]
        )
        provider = ScriptedProvider([raw])
        outcome = MinutesService(provider).generate(GenerationRequest(text=text))
        self.assertEqual(outcome.meta.meeting_date, date(2026, 12, 22))
        self.assertEqual(outcome.meta.meeting_date_source, "transcript")
        self.assertEqual(outcome.meta.location, "公司三楼大会议室")
        self.assertEqual(outcome.meta.location_source, "transcript")
        self.assertEqual(
            outcome.meta.meeting_date_display(), "2026-12-22（从文字稿识别）"
        )
        self.assertEqual(
            outcome.meta.location_display(), "公司三楼大会议室（从文字稿识别）"
        )
        # The extracted date is now a real anchor, so a relative deadline is allowed.
        self.assertEqual(outcome.data.todos[0].due_date, "2026-12-23")
        self.assertEqual(outcome.data.todos[0].due_status, "inferred")
        self.assertIn("2026-12-22（星期二）", provider.calls[0]["user"])
        payload = outcome.to_json_dict()
        self.assertEqual(payload["meeting"]["meeting_date"], "2026-12-22")
        self.assertEqual(payload["meeting"]["meeting_date_source"], "transcript")
        self.assertEqual(payload["meeting"]["location"], "公司三楼大会议室")
        self.assertEqual(payload["meeting"]["location_source"], "transcript")

    def test_explicit_cli_values_override_transcript_metadata(self):
        text = (
            "数据评审会\n"
            "会议日期：2026-12-22\n"
            "地点：公司三楼大会议室\n"
            "张三：我明天前发接口清单。"
        )
        provider = ScriptedProvider([raw_json()])
        outcome = MinutesService(provider).generate(
            GenerationRequest(
                text=text,
                meeting_date=date(2027, 1, 5),
                location="线上会议",
            )
        )
        self.assertEqual(outcome.meta.meeting_date, date(2027, 1, 5))
        self.assertEqual(outcome.meta.meeting_date_source, "provided")
        self.assertEqual(outcome.meta.location, "线上会议")
        self.assertEqual(outcome.meta.location_source, "provided")
        self.assertEqual(outcome.meta.meeting_date_display(), "2027-01-05")
        self.assertEqual(outcome.meta.location_display(), "线上会议")
        self.assertIn("2027-01-05（星期二）", provider.calls[0]["user"])

    def test_conflicting_transcript_metadata_fails_before_model_call(self):
        text = (
            "数据评审会\n"
            "会议日期：2026-12-22\n"
            "会议时间：2026年12月23日 09:00\n"
            "地点：公司三楼大会议室\n"
            "张三：我明天前发接口清单。"
        )
        provider = ScriptedProvider([])
        with self.assertRaises(InputError) as ctx:
            MinutesService(provider).generate(GenerationRequest(text=text))
        self.assertIn("--date", str(ctx.exception))
        self.assertEqual(provider.calls, [])

    def test_no_meeting_date_leaves_relative_due_unresolved(self):
        raw = raw_json(
            todos=[
                {
                    "task": "完成报告",
                    "owner": "张三",
                    "owner_status": "confirmed",
                    "due_date": "2026-12-23",
                    "due_status": "inferred",
                    "due_source_text": "下周三前",
                    "evidence": [{"line": 1, "quote": "我们下周三前完成报告"}],
                }
            ]
        )
        outcome = MinutesService(ScriptedProvider([raw])).generate(GenerationRequest(text=TEXT))
        self.assertIsNone(outcome.meta.meeting_date)
        todo = outcome.data.todos[0]
        self.assertIsNone(todo.due_date)
        self.assertEqual(todo.due_status, "unresolved")
        self.assertEqual(todo.due_display("zh"), "待确认（原文：下周三前）")
        self.assertEqual(outcome.meta.meeting_date_display(), "未提供")

    def test_invalid_schema_fails_with_metadata(self):
        bad = raw_json(
            decisions=[
                {"text": "周五发版", "evidence": [{"line": 3, "quote": "完全编造的引文"}]}
            ]
        )
        provider = ScriptedProvider([bad])
        with self.assertRaises(AIFailure) as ctx:
            MinutesService(provider).generate(
                GenerationRequest(text=TEXT, meeting_date=date(2026, 12, 15))
            )
        self.assertIsNotNone(ctx.exception.metadata)
        self.assertEqual(ctx.exception.metadata.attendees, ["张三", "李四"])
        self.assertIn("模型输出未通过校验", str(ctx.exception))
        self.assertEqual(len(provider.calls), 1)

    def test_transient_provider_is_retried_by_wrapper(self):
        inner = ScriptedProvider(
            [TransientProviderError("429"), TransientProviderError("503"), valid_single_raw()]
        )
        sleeps = []
        provider = RetryingProvider(inner, max_retries=3, backoff_base=1.0, sleep=sleeps.append)
        outcome = MinutesService(provider).generate(
            GenerationRequest(text=TEXT, meeting_date=date(2026, 12, 15))
        )
        self.assertEqual(len(inner.calls), 3)
        self.assertEqual(sleeps, [1.0, 2.0])
        self.assertEqual(outcome.counts()["todos"], 2)

    def test_transient_exhaustion_preserves_metadata_for_fallback(self):
        inner = ScriptedProvider([TransientProviderError("down")] * 4)
        sleeps = []
        provider = RetryingProvider(inner, max_retries=3, sleep=sleeps.append)
        with self.assertRaises(AIFailure) as ctx:
            MinutesService(provider).generate(
                GenerationRequest(text=TEXT, meeting_date=date(2026, 12, 15))
            )
        self.assertEqual(len(inner.calls), 4)
        self.assertEqual(sleeps, [1.0, 2.0, 4.0])
        self.assertEqual(ctx.exception.metadata.meeting_date, date(2026, 12, 15))
        self.assertIn("模型抽取", str(ctx.exception))

    def test_permanent_error_not_retried(self):
        inner = ScriptedProvider([PermanentProviderError("401")])
        provider = RetryingProvider(inner, max_retries=3, sleep=lambda _: None)
        with self.assertRaises(AIFailure):
            MinutesService(provider).generate(GenerationRequest(text=TEXT))
        self.assertEqual(len(inner.calls), 1)

    def test_empty_input_never_calls_model(self):
        provider = ScriptedProvider([])
        with self.assertRaises(InputError):
            MinutesService(provider).generate(GenerationRequest(text="  \n\t "))
        self.assertEqual(provider.calls, [])

    def test_max_input_chars_guard_happens_before_model(self):
        provider = ScriptedProvider([])
        service = MinutesService(provider, limits=Limits(max_input_chars=10))
        with self.assertRaises(InputError) as ctx:
            service.generate(GenerationRequest(text="张三：" + "很长的内容" * 10))
        self.assertIn("MEETING_MINUTES_MAX_INPUT_CHARS", str(ctx.exception))
        self.assertEqual(provider.calls, [])

    def test_max_calls_guard_happens_before_model(self):
        text = "\n".join(
            f"张三：第{i:02d}项讨论，需要跟踪风险和进展，继续及时汇报。" for i in range(1, 10)
        )
        self.assertGreater(len(plan_chunks(text, 80)), 1)
        provider = ScriptedProvider([])
        service = MinutesService(
            provider,
            limits=Limits(chunk_threshold=80, max_model_calls=1),
        )
        with self.assertRaises(InputError) as ctx:
            service.generate(GenerationRequest(text=text))
        self.assertIn("MEETING_MINUTES_MAX_MODEL_CALLS", str(ctx.exception))
        self.assertEqual(provider.calls, [])

    def test_multi_chunk_map_reduce_calls_and_evidence(self):
        lines = [
            f"张三：讨论事项第{i:02d}项，进展正常，仍需继续跟踪并按时汇报给项目组，确保风险可控。"
            for i in range(1, 13)
        ]
        text = "\n".join(lines)
        chunks = plan_chunks(text, threshold=140)
        self.assertGreater(len(chunks), 2)

        partials = []
        for chunk in chunks:
            seg = chunk.segments[0]
            partials.append(
                raw_json(
                    discussion_items=[
                        {
                            "text": f"讨论事项进展（候选{chunk.index + 1}）",
                            "evidence": [{"line": seg.line, "quote": seg.text}],
                        }
                    ]
                )
            )
        first_seg = chunks[0].segments[0]
        final = raw_json(
            discussion_items=[
                {
                    "text": "各项讨论进展正常，需继续跟踪并汇报",
                    "evidence": [{"line": first_seg.line, "quote": first_seg.text}],
                }
            ]
        )
        provider = ScriptedProvider([*partials, final])
        outcome = MinutesService(provider, limits=Limits(chunk_threshold=140)).generate(
            GenerationRequest(text=text, meeting_date=date(2026, 12, 15))
        )
        self.assertEqual(len(provider.calls), len(chunks) + 1)
        self.assertEqual(outcome.chunk_count, len(chunks))
        self.assertEqual(outcome.planned_model_calls, len(chunks) + 1)
        self.assertEqual(len(outcome.data.discussion_items), 1)
        self.assertIn("抽取器", provider.calls[0]["system"])
        self.assertIn("归并器", provider.calls[-1]["system"])
        self.assertIn("候选结果开始", provider.calls[-1]["user"])
        self.assertIn(f"第 1/{len(chunks)} 段", provider.calls[0]["user"])
        self.assertIn("重复项由后续归并处理", provider.calls[0]["user"])
        self.assertNotIn("重复项由后续归并处理", provider.calls[-1]["user"])

    def test_reduce_cannot_add_new_evidence(self):
        lines = [f"张三：第{i:02d}项讨论，继续跟踪风险与进展，确保按期完成并汇报。" for i in range(1, 9)]
        text = "\n".join(lines)
        chunks = plan_chunks(text, threshold=100)
        self.assertGreater(len(chunks), 1)
        partials = [raw_json() for _ in chunks]
        final = raw_json(
            discussion_items=[
                {"text": "新增依据", "evidence": [{"line": 8, "quote": lines[-1]}]}
            ]
        )
        provider = ScriptedProvider([*partials, final])
        with self.assertRaises(AIFailure) as ctx:
            MinutesService(provider, limits=Limits(chunk_threshold=100)).generate(
                GenerationRequest(text=text)
            )
        self.assertIn("不得新增候选之外的证据", str(ctx.exception))

    def test_multi_chunk_failure_stops_without_partial_result(self):
        lines = [f"张三：第{i:02d}项讨论，继续跟踪风险与进展，确保按期完成并汇报。" for i in range(1, 9)]
        text = "\n".join(lines)
        chunks = plan_chunks(text, threshold=100)
        self.assertGreater(len(chunks), 1)
        provider = ScriptedProvider([raw_json(), PermanentProviderError("500 permanent")])
        with self.assertRaises(AIFailure) as ctx:
            MinutesService(provider, limits=Limits(chunk_threshold=100)).generate(
                GenerationRequest(text=text, meeting_date=date(2026, 12, 15))
            )
        self.assertIn("分段 2/", str(ctx.exception))
        self.assertEqual(ctx.exception.metadata.attendees, ["张三"])


class DemoServiceTests(unittest.TestCase):
    def test_demo_sample_produces_preset_structured_result(self):
        provider = DemoProvider()
        outcome = MinutesService(provider).generate(
            GenerationRequest(
                text=load_demo_sample_text(),
                generated_at=datetime(2026, 12, 22, 17, 0, tzinfo=timezone(timedelta(hours=8))),
            )
        )
        self.assertTrue(outcome.demo)
        self.assertEqual(outcome.meta.meeting_date, DEMO_MEETING_DATE)
        self.assertEqual(outcome.meta.location, DEMO_LOCATION)
        self.assertEqual(outcome.meta.attendees, DEMO_ATTENDEES)
        self.assertEqual(outcome.meta.attendee_source, "transcript")
        self.assertEqual(outcome.meta.meeting_date_source, "preset")
        self.assertEqual(outcome.meta.location_source, "preset")
        self.assertEqual(outcome.counts(), {
            "discussion": 6,
            "decisions": 4,
            "todos": 6,
            "owner_pending": 1,
            "due_unclear": 2,
            "due_inferred": 4,
            "review_notes": 1,
            "unparsed": 0,
        })
        self.assertEqual(outcome.data.todos[0].due_date, "2026-12-23")
        self.assertEqual(outcome.meta.generated_at.isoformat(), "2026-12-22T17:00:00+08:00")
        payload = outcome.to_json_dict()
        self.assertTrue(payload["demo"])
        self.assertEqual(payload["meeting"]["meeting_date"], "2026-12-15")
        self.assertEqual(payload["todos"][0]["status"], "未开始")
        for key in ("discussion_items", "decisions", "todos"):
            for item in payload[key]:
                self.assertTrue(item["evidence"])
                self.assertEqual(set(item["evidence"][0]), {"line", "quote"})

    def test_demo_rejects_other_text(self):
        with self.assertRaises(InputError) as ctx:
            MinutesService(DemoProvider()).generate(GenerationRequest(text="张三：测试。"))
        self.assertIn("内置样例", str(ctx.exception))

    def test_demo_rejects_other_language(self):
        with self.assertRaises(InputError):
            MinutesService(DemoProvider()).generate(
                GenerationRequest(text=load_demo_sample_text(), language="ja")
            )

    def test_demo_rejects_conflicting_metadata(self):
        with self.assertRaises(InputError):
            MinutesService(DemoProvider()).generate(
                GenerationRequest(
                    text=load_demo_sample_text(), meeting_date=date(2026, 12, 16)
                )
            )
        with self.assertRaises(InputError):
            MinutesService(DemoProvider()).generate(
                GenerationRequest(text=load_demo_sample_text(), location="别处")
            )
        with self.assertRaises(InputError):
            MinutesService(DemoProvider()).generate(
                GenerationRequest(text=load_demo_sample_text(), attendees=["张三"])
            )

    def test_demo_accepts_explicit_matching_attendees(self):
        outcome = MinutesService(DemoProvider()).generate(
            GenerationRequest(text=load_demo_sample_text(), attendees=list(DEMO_ATTENDEES))
        )
        self.assertEqual(outcome.meta.attendee_source, "provided")
        self.assertEqual(outcome.meta.attendees_display(), "陈晨、林晓、周宁、许安")

    def test_demo_ignores_env_chunk_threshold_by_still_using_preset(self):
        # Demo is a single recorded response; even a tiny threshold must not fan out.
        service = MinutesService(DemoProvider(), limits=Limits(chunk_threshold=10))
        outcome = service.generate(GenerationRequest(text=load_demo_sample_text()))
        self.assertTrue(outcome.demo)
        self.assertEqual(outcome.chunk_count, 1)


if __name__ == "__main__":
    unittest.main()
