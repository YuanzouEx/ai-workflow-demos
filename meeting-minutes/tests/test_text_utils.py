from __future__ import annotations

import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from meeting_minutes.errors import InputError
from meeting_minutes.text_utils import (
    derive_title,
    extract_attendees,
    is_probable_speaker_line,
    normalize_transcript,
    parse_meeting_date,
    split_attendees,
    split_speaker_prefix,
)


class TextUtilsTests(unittest.TestCase):
    def test_normalize_bom_newlines_and_outer_noise(self):
        self.assertEqual(normalize_transcript("\ufeff  a\r\nb\rc \n"), "a\nb\nc")
        self.assertEqual(normalize_transcript(None), "")
        self.assertEqual(normalize_transcript("  \n\t"), "")

    def test_split_attendees(self):
        self.assertIsNone(split_attendees(None))
        self.assertIsNone(split_attendees(" ，、； "))
        self.assertEqual(
            split_attendees("张三, 李四、王五；张三"), ["张三", "李四", "王五"]
        )

    def test_extract_attendees_from_sample_roster(self):
        text = Path(__file__).resolve().parents[1].joinpath("examples", "sample_meeting.txt").read_text(
            encoding="utf-8"
        )
        self.assertEqual(extract_attendees(text), ["陈晨", "林晓", "周宁", "许安"])

    def test_extract_attendees_only_from_explicit_labels(self):
        text = "会议日期：2026-12-15\n张三：我负责写报告。\n王小明：好的。"
        self.assertEqual(extract_attendees(text), ["张三", "王小明"])
        # No speaker-label colon and no roster line -> no names guessed from prose.
        self.assertEqual(extract_attendees("张三负责写报告，李四负责复核。"), [])

    def test_extract_attendees_roster_cleans_roles_and_etc(self):
        text = "参会人员：张三（主持）、李四（记录）、王五等3人\n张三：开始吧。"
        self.assertEqual(extract_attendees(text), ["张三", "李四", "王五"])

    def test_bare_sentence_with_colon_is_not_a_speaker(self):
        self.assertFalse(is_probable_speaker_line("会议时间：明天下午"))
        self.assertIsNone(split_speaker_prefix("会议时间：明天下午"))
        self.assertTrue(is_probable_speaker_line("张三：明天下午完成。"))
        self.assertEqual(split_speaker_prefix("张三：明天下午完成。"), "张三")

    def test_derive_title_conservative(self):
        self.assertEqual(derive_title("产品周会会议记录\n正文", None), "产品周会会议记录")
        self.assertEqual(
            derive_title("产品周会会议记录\n正文", "  临时  标题  "), "临时 标题"
        )
        self.assertEqual(derive_title("张三：我们开始吧。\n李四：好。", None), "会议纪要")
        self.assertEqual(derive_title("会议日期：2026-12-15\n正文", None), "会议纪要")
        self.assertEqual(derive_title("- 第一项\n第二项", None), "会议纪要")
        self.assertEqual(derive_title("这是一句很完整的句子。\n下一行", None), "会议纪要")
        self.assertEqual(derive_title("一二三四五六七八九十" * 6, None), "会议纪要")
        self.assertEqual(derive_title("", None, "ja"), "議事録")

    def test_parse_meeting_date(self):
        self.assertIsNone(parse_meeting_date(None))
        self.assertIsNone(parse_meeting_date(" "))
        self.assertEqual(parse_meeting_date("2026-12-15"), date(2026, 12, 15))
        for bad in ("2026/12/15", "2026-2-3", "20260203", "2026-02-30", "明天"):
            with self.subTest(bad=bad):
                with self.assertRaises(InputError):
                    parse_meeting_date(bad)


if __name__ == "__main__":
    unittest.main()
