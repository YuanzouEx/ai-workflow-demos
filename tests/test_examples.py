from __future__ import annotations

import json
import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from meeting_minutes.chunking import plan_chunks
from meeting_minutes.demo_data import load_demo_response_text, load_demo_sample_text
from meeting_minutes.service import GenerationRequest, MinutesService
from meeting_minutes.text_utils import extract_attendees, normalize_transcript
from meeting_minutes.validation import validate_extraction
from tests.helpers import ScriptedProvider, raw_json

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
FIXTURES = Path(__file__).resolve().parent / "fixtures"


class ExampleAndFixtureTests(unittest.TestCase):
    def test_required_example_inputs_exist(self):
        for name in (
            "sample_meeting.txt",
            "sample_mixed_format.txt",
            "sample_zh_ja.txt",
            "sample_long.txt",
            "sample_annual_festival_review.txt",
        ):
            with self.subTest(name=name):
                path = EXAMPLES / name
                self.assertTrue(path.is_file())
                self.assertGreater(len(path.read_text(encoding="utf-8").strip()), 50)

    def test_mixed_format_example_really_mixes_bullets_and_dialogue(self):
        text = (EXAMPLES / "sample_mixed_format.txt").read_text(encoding="utf-8")
        self.assertTrue(any(line.startswith("- ") for line in text.splitlines()))
        self.assertIn("王敏：", text)
        self.assertNotIn("会议日期：", text)
        self.assertEqual(extract_attendees(text), ["王敏", "赵倩", "李强"])

    def test_ja_mixed_example_contains_japanese_and_extracts_roster(self):
        text = (EXAMPLES / "sample_zh_ja.txt").read_text(encoding="utf-8")
        self.assertIn("ミーティング", text)
        self.assertIn("用語集", text)
        self.assertEqual(extract_attendees(text), ["王磊", "佐藤", "高桥"])

    def test_long_example_exceeds_threshold_and_has_planned_features(self):
        raw = (EXAMPLES / "sample_long.txt").read_text(encoding="utf-8")
        text = normalize_transcript(raw)
        self.assertGreaterEqual(len(text), 4001)
        chunks = plan_chunks(text, 4000)
        self.assertGreaterEqual(len(chunks), 2)
        self.assertIn("下周三前", text)
        self.assertIn("下周四前", text)
        self.assertIn("负责人仍有不同说法", text)
        self.assertIn("不重复创建两条待办", text)
        self.assertIn("最后做一次收尾复述", text)
        # The recap (and hence repeated commitments) falls after the first chunk boundary.
        self.assertTrue(any(s.line >= 140 for c in chunks[1:] for s in c.segments))

    def test_bundled_demo_response_is_valid_for_bundled_sample(self):
        text = load_demo_sample_text()
        lines = text.split("\n")
        data = validate_extraction(
            load_demo_response_text(),
            lines=lines,
            allowed_names=extract_attendees(text),
            meeting_date=date(2026, 12, 15),
            language="zh",
        )
        self.assertEqual(data.counts()["todos"], 6)
        self.assertEqual(data.counts()["review_notes"], 1)

    def test_handcrafted_japanese_fixture_validates(self):
        text = (EXAMPLES / "sample_zh_ja.txt").read_text(encoding="utf-8")
        lines = text.split("\n")
        payload = json.loads((FIXTURES / "zh_ja_response.json").read_text(encoding="utf-8"))
        data = validate_extraction(
            payload,
            lines=lines,
            allowed_names=extract_attendees(text),
            meeting_date=date(2026, 12, 18),
            language="ja",
        )
        self.assertEqual(len(data.todos), 5)
        self.assertEqual(data.decisions[0].text, "リリース判断は2026年12月26日に実施する")
        self.assertEqual(data.todos[0].owner, "王磊")
        self.assertEqual(data.todos[0].due_display("ja"), "2026-12-25（推定）")
        self.assertEqual(data.todos[0].to_dict("ja")["status"], "未開始")

    def test_ja_fixture_through_service_and_scripted_provider(self):
        text = (EXAMPLES / "sample_zh_ja.txt").read_text(encoding="utf-8")
        fixture = (FIXTURES / "zh_ja_response.json").read_text(encoding="utf-8")
        provider = ScriptedProvider([fixture])
        outcome = MinutesService(provider).generate(
            GenerationRequest(text=text, meeting_date=date(2026, 12, 18), language="ja")
        )
        self.assertEqual(outcome.meta.language, "ja")
        self.assertEqual(outcome.meta.attendees, ["王磊", "佐藤", "高桥"])
        self.assertEqual(outcome.meta.title, "開発定例ミーティング")
        self.assertEqual(outcome.counts()["todos"], 5)
        self.assertEqual(outcome.counts()["due_inferred"], 5)
        self.assertIn("日语", provider.calls[0]["system"])
        self.assertIn("高桥", provider.calls[0]["user"])
        self.assertEqual(outcome.data.decisions[0].text, "リリース判断は2026年12月26日に実施する")

    def test_long_example_actually_drives_map_reduce_with_default_limits(self):
        text = normalize_transcript(
            (EXAMPLES / "sample_long.txt").read_text(encoding="utf-8")
        )
        chunks = plan_chunks(text, 4000)
        self.assertGreaterEqual(len(chunks), 2)
        partials = []
        for chunk in chunks:
            seg = chunk.segments[0]
            partials.append(
                raw_json(
                    discussion_items=[
                        {
                            "text": f"长稿讨论候选 {chunk.index + 1}",
                            "evidence": [{"line": seg.line, "quote": seg.text}],
                        }
                    ]
                )
            )
        first = chunks[0].segments[0]
        final = raw_json(
            discussion_items=[
                {
                    "text": "归并后的长稿讨论",
                    "evidence": [{"line": first.line, "quote": first.text}],
                }
            ]
        )
        provider = ScriptedProvider([*partials, final])
        outcome = MinutesService(provider).generate(
            GenerationRequest(text=text, meeting_date=date(2026, 12, 15))
        )
        self.assertEqual(outcome.chunk_count, len(chunks))
        self.assertEqual(outcome.planned_model_calls, len(chunks) + 1)
        self.assertEqual(len(provider.calls), len(chunks) + 1)
        self.assertIn("归并器", provider.calls[-1]["system"])
        self.assertEqual(outcome.meta.title, "年度数据平台迁移研讨会文字稿")
        self.assertEqual(len(outcome.meta.attendees), 8)

    def test_checked_in_example_outputs_are_present_and_labeled(self):
        out_dir = EXAMPLES / "demo_output"
        for name in (
            "minutes_demo.docx",
            "minutes_demo.txt",
            "minutes_demo.json",
            "ja_fixture_minutes.docx",
            "ja_fixture_minutes.txt",
            "ja_fixture_minutes.json",
        ):
            with self.subTest(name=name):
                self.assertTrue((out_dir / name).is_file(), name)
        self.assertIn(
            "演示模式｜使用预置示例响应，非真实 AI 整理",
            (out_dir / "minutes_demo.txt").read_text(encoding="utf-8"),
        )
        ja_payload = json.loads(
            (out_dir / "ja_fixture_minutes.json").read_text(encoding="utf-8")
        )
        self.assertTrue(ja_payload["demo"])
        self.assertEqual(ja_payload["language"], "ja")
        ja_txt = (out_dir / "ja_fixture_minutes.txt").read_text(encoding="utf-8")
        self.assertIn("デモモード", ja_txt)
        zh_payload = json.loads(
            (out_dir / "minutes_demo.json").read_text(encoding="utf-8")
        )
        self.assertTrue(zh_payload["demo"])


if __name__ == "__main__":
    unittest.main()
