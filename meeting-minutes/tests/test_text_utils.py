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
    extract_location,
    extract_meeting_date,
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

    def test_extract_meeting_date_from_explicit_metadata_lines(self):
        examples = [
            "会议日期：2026-12-15",
            "会议日期：2026/12/15",
            "会议日期：2026.12.15",
            "日期：2026年12月15日",
            "会议时间：2026年12月22日 14:00—15:20",
            "会议时间：2026-12-22 09:30",
            "日時：2026年12月18日（金）14:00〜15:00",
            "開催日：2026/12/18",
        ]
        for line in examples:
            with self.subTest(line=line):
                text = f"一些会议标题\n{line}\n张三：正文。"
                expected = (12, 18) if "18" in line else ((12, 22) if "22" in line else (12, 15))
                self.assertEqual(
                    extract_meeting_date(text), date(2026, expected[0], expected[1])
                )

    def test_extract_meeting_date_ignores_prose_and_time_only(self):
        self.assertIsNone(extract_meeting_date("林嘉怡：活动上线时间定在2027年1月10日。"))
        self.assertIsNone(extract_meeting_date("会议时间：下午两点到四点"))
        self.assertIsNone(extract_meeting_date("会议日期：2026年13月40日"))
        self.assertIsNone(extract_meeting_date(""))
        # Duplicate identical metadata dates are fine.
        self.assertEqual(
            extract_meeting_date("会议日期：2026-12-15\n会议时间：2026-12-15 14:00"),
            date(2026, 12, 15),
        )

    def test_extract_meeting_date_conflict_requires_explicit_override(self):
        text = "会议日期：2026-12-15\n会议时间：2026年12月16日 09:00\n张三：正文。"
        with self.assertRaises(InputError) as ctx:
            extract_meeting_date(text)
        self.assertIn("--date", str(ctx.exception))

    def test_extract_location_from_explicit_metadata_lines(self):
        cases = {
            "地点：公司三楼大会议室": "公司三楼大会议室",
            "会议地点：三楼第一会议室。": "三楼第一会议室",
            "会場：東京オフィス": "東京オフィス",
            "開催場所：大阪オフィス（会議室A）": "大阪オフィス（会議室A）",
            "会议地点：线上 / 腾讯会议": "线上 / 腾讯会议",
        }
        for line, expected in cases.items():
            with self.subTest(line=line):
                self.assertEqual(extract_location(f"{line}\n张三：正文。"), expected)
        self.assertIsNone(extract_location("林嘉怡：地点改到公司三楼大会议室。"))
        self.assertIsNone(extract_location("地点：\n"))

    def test_extract_location_conflict_requires_explicit_override(self):
        text = "地点：三楼第一会议室\n会议地点：五楼报告厅\n张三：正文。"
        with self.assertRaises(InputError) as ctx:
            extract_location(text)
        self.assertIn("--location", str(ctx.exception))

    def test_manual_transcript_metadata_is_recognized(self):
        text = (
            Path(__file__).resolve().parents[1]
            / "examples"
            / "sample_annual_festival_review.txt"
        ).read_text(encoding="utf-8")
        self.assertEqual(extract_meeting_date(text), date(2026, 12, 22))
        self.assertEqual(extract_location(text), "公司三楼大会议室")


if __name__ == "__main__":
    unittest.main()
