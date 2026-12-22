from __future__ import annotations

import json
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH

from meeting_minutes.demo_data import load_demo_sample_text
from meeting_minutes.errors import InputError
from meeting_minutes.models import MinutesData, UnparsedItem
from meeting_minutes.outputs import (
    derive_sidecar_paths,
    ensure_docx_path,
    ensure_output_targets_writable,
    find_writable_output_path,
    write_outputs,
)
from meeting_minutes.providers import DemoProvider
from meeting_minutes.render_docx import render_failure_docx, render_minutes_docx
from meeting_minutes.render_text import (
    collect_review_entries,
    render_json_text,
    render_plain_text,
)
from meeting_minutes.service import GenerationRequest, MinutesService


def demo_outcome():
    return MinutesService(DemoProvider()).generate(
        GenerationRequest(
            text=load_demo_sample_text(),
            generated_at=datetime(2026, 12, 22, 17, 0, tzinfo=timezone(timedelta(hours=8))),
        )
    )


class RenderDocxTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.outcome = demo_outcome()

    def _doc_text(self, doc):
        return "\n".join(p.text for p in doc.paragraphs)

    def test_chinese_docx_structure_and_styles(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "minutes.docx"
            returned = render_minutes_docx(self.outcome, path)
            self.assertEqual(returned, path)
            doc = Document(str(path))
        self.assertAlmostEqual(doc.sections[0].page_width.cm, 21.0, places=1)
        self.assertAlmostEqual(doc.sections[0].page_height.cm, 29.7, places=1)
        self.assertEqual(doc.core_properties.title, "产品周会会议记录")

        texts = [p.text for p in doc.paragraphs]
        full = "\n".join(texts)
        # Demo appears in the body cover AND in the repeating page header.
        self.assertIn("演示模式", texts[0])
        self.assertIn("演示模式", doc.sections[0].header.paragraphs[0].text)
        self.assertIn("产品周会会议记录", texts)
        title = next(p for p in doc.paragraphs if p.text == "产品周会会议记录")
        self.assertEqual(title.alignment, WD_ALIGN_PARAGRAPH.CENTER)
        self.assertTrue(title.runs[0].bold)
        self.assertEqual(title.runs[0].font.size.pt, 18)
        self.assertIn('w:eastAsia="黑体"', title.runs[0]._element.xml)

        for heading in ("一、核心讨论事项", "二、决议事项", "三、待办事项", "四、备注"):
            self.assertIn(heading, texts)
        self.assertNotIn("附录：原文依据对照", full)
        self.assertIn("纪要整理时间：2026-12-22 17:00", texts)
        self.assertIn("会议日期：2026-12-15", texts)
        self.assertIn("地点：三楼第一会议室", texts)
        self.assertIn("与会人员：陈晨、林晓、周宁、许安（从文字稿识别）", texts)

        bullets = [p.text for p in doc.paragraphs if p.style.name == "List Bullet"]
        self.assertEqual(len(bullets), 6)
        self.assertEqual(bullets[0], "核心流程已跑通，但支付回调异常场景仍有两个用例未覆盖")
        dec = next(p for p in doc.paragraphs if p.text == "1. 新版本定于2027年1月8日上线")
        self.assertTrue(dec.runs[0].bold)

        self.assertEqual(len(doc.tables), 1)
        table = doc.tables[0]
        self.assertEqual(table.style.name, "Table Grid")
        self.assertEqual(len(table.rows), 7)
        self.assertEqual(len(table.columns), 5)
        self.assertEqual(
            [c.text for c in table.rows[0].cells],
            ["序号", "待办事项", "负责人", "截止日期", "状态"],
        )
        self.assertIn('w:fill="305496"', table.rows[0].cells[0]._tc.xml)
        header_run = table.rows[0].cells[0].paragraphs[0].runs[0]
        self.assertTrue(header_run.bold)
        self.assertEqual(str(header_run.font.color.rgb), "FFFFFF")
        rows = [[c.text for c in row.cells] for row in table.rows[1:]]
        self.assertEqual(rows[0][1], "补齐支付回调的两个异常场景测试用例")
        self.assertEqual(rows[0][2:], ["林晓", "2026-12-23（推定）", "未开始"])
        self.assertEqual(rows[4][2:], ["许安", "未明确", "未开始"])
        self.assertEqual(rows[5][2:], ["待定", "未明确", "未开始"])
        self.assertTrue(all(r[4] == "未开始" for r in rows))

        self.assertIn("需人工确认", full)
        self.assertIn("我记得上次说是林晓", full)  # conflict original quotes in notes even without appendix
        self.assertIn("原文：第 20 行", full)
        self.assertEqual(doc.paragraphs[-1].text, "本纪要由 AI 辅助整理，请与会人员确认后签字")
        self.assertIn("PAGE", doc.sections[0].footer._element.xml)
        self.assertIn('w:eastAsia="宋体"', doc.styles["Normal"].element.xml)
        self.assertEqual(doc.styles["Normal"].font.size.pt, 11)

    def test_evidence_appendix_and_page_break(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "with_evidence.docx"
            render_minutes_docx(self.outcome, path, include_evidence=True)
            doc = Document(str(path))
        full = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("附录：原文依据对照", full)
        self.assertEqual(len(doc.tables), 2)
        appendix = doc.tables[1]
        self.assertEqual(
            [c.text for c in appendix.rows[0].cells], ["对应内容", "原文行号", "原文引文"]
        )
        data = self.outcome.data
        expected_rows = sum(
            len(item.evidence) for item in (*data.discussion_items, *data.decisions, *data.todos)
        ) + sum(len(ev) for _, ev in collect_review_entries(data))
        self.assertEqual(len(appendix.rows) - 1, expected_rows)
        some = [[c.text for c in r.cells] for r in appendix.rows[1:]]
        self.assertIn(["9", "核心流程已经跑通，但支付回调的异常场景还有两个用例没有覆盖"], [r[1:] for r in some])
        self.assertIn('w:type="page"', doc.element.body.xml)
        self.assertIn('w:fill="305496"', appendix.rows[0].cells[0]._tc.xml)

    def test_empty_sections_use_fixed_messages_no_tables(self):
        empty = replace(
            self.outcome,
            data=MinutesData([], [], [], [], []),
            demo=False,
        )
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "empty.docx"
            render_minutes_docx(empty, path)
            doc = Document(str(path))
        texts = [p.text for p in doc.paragraphs]
        full = "\n".join(texts)
        self.assertIn("本次会议无明确决议", texts)
        self.assertIn("本次会议无待办事项", texts)
        self.assertIn("本次会议记录未包含可整理的讨论事项。", texts)
        self.assertEqual(len(doc.tables), 0)
        self.assertEqual(texts[-1], "本纪要由 AI 辅助整理，请与会人员确认后签字")
        self.assertNotIn("演示模式", full)
        self.assertEqual(doc.sections[0].header.paragraphs[0].text, "")

    def test_unparsed_items_are_quoted_with_reason_and_original_line(self):
        data = replace(
            self.outcome.data,
            unparsed_items=[UnparsedItem(line=24, reason="无法归类")],
        )
        outcome = replace(self.outcome, data=data, demo=False)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "unparsed.docx"
            render_minutes_docx(outcome, path)
            doc = Document(str(path))
        text = "\n".join(p.text for p in doc.paragraphs)
        self.assertIn("未能解析的原文", text)
        self.assertIn("第 24 行：陈晨：今天的茶歇在走廊尽头，大家自取。（无法归类）", text)
        plain = render_plain_text(outcome)
        self.assertIn("第 24 行：陈晨：今天的茶歇在走廊尽头，大家自取。（无法归类）", plain)
        self.assertTrue(plain.endswith("本纪要由 AI 辅助整理，请与会人员确认后签字\n"))

    def test_japanese_document_labels_and_fonts(self):
        ja_meta = replace(self.outcome.meta, language="ja", title="議事録")
        ja = replace(self.outcome, meta=ja_meta, demo=False)
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "ja.docx"
            render_minutes_docx(ja, path)
            doc = Document(str(path))
        texts = [p.text for p in doc.paragraphs]
        full = "\n".join(texts)
        for heading in ("一、主な協議事項", "二、決定事項", "三、ToDo事項", "四、備考"):
            self.assertIn(heading, texts)
        self.assertIn("開催日：2026-12-15", texts)
        self.assertIn("議事録作成日時：2026-12-22 17:00", texts)
        self.assertNotIn("演示模式", full)
        self.assertEqual(
            [c.text for c in doc.tables[0].rows[0].cells],
            ["No.", "ToDo事項", "担当者", "期限", "ステータス"],
        )
        self.assertEqual(doc.tables[0].rows[1].cells[4].text, "未開始")
        self.assertEqual(doc.tables[0].rows[6].cells[2].text, "未定")
        self.assertIn("本議事録は AI の補助により作成されました", texts[-1])
        self.assertIn('w:eastAsia="游明朝"', doc.element.body.xml)
        self.assertIn('w:eastAsia="游ゴシック"', doc.element.body.xml)
        self.assertEqual(doc.styles["Normal"].font.size.pt, 11)

    def test_failure_fallback_preserves_full_transcript(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "failed.docx"
            original = load_demo_sample_text()
            render_failure_docx(
                path,
                metadata=self.outcome.meta,
                original_text=original,
                reason="模拟失败（HTTP 500）",
            )
            doc = Document(str(path))
        texts = [p.text for p in doc.paragraphs]
        full = "\n".join(texts)
        self.assertIn("AI 整理失败，请人工处理", texts[0])
        self.assertIn("原因：模拟失败（HTTP 500）", full)
        self.assertIn("原始文字稿", texts)
        nonempty = [line for line in original.split("\n") if line]
        for line in nonempty:
            self.assertIn(line, texts)
        self.assertIn("陈晨：今天的茶歇在走廊尽头，大家自取。", texts)
        self.assertEqual(texts[-1], nonempty[-1])
        self.assertIn("PAGE", doc.sections[0].footer._element.xml)


class PlainAndJsonTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.outcome = demo_outcome()

    def test_plain_text_is_deterministic_and_contains_agreed_sections(self):
        text1 = render_plain_text(self.outcome)
        text2 = render_plain_text(self.outcome)
        self.assertEqual(text1, text2)
        self.assertTrue(text1.startswith("演示模式｜使用预置示例响应，非真实 AI 整理\n"))
        for line in (
            "产品周会会议记录",
            "会议日期：2026-12-15",
            "地点：三楼第一会议室",
            "与会人员：陈晨、林晓、周宁、许安（从文字稿识别）",
            "一、核心讨论事项",
            "二、决议事项",
            "三、待办事项",
            "四、备注",
        ):
            self.assertIn(line, text1)
        self.assertEqual(sum(1 for l in text1.splitlines() if l.startswith("• ")), 6)
        todo_lines = [l for l in text1.splitlines() if "｜状态：" in l]
        self.assertEqual(len(todo_lines), 6)
        self.assertIn("｜负责人：林晓｜截止日期：2026-12-23（推定）｜状态：未开始", todo_lines[0])
        self.assertIn("｜负责人：待定｜截止日期：未明确｜状态：未开始", todo_lines[-1])
        self.assertIn("需人工确认", text1)
        self.assertIn("原文：第 20 行", text1)
        self.assertNotIn("附录", text1)
        self.assertTrue(text1.endswith("本纪要由 AI 辅助整理，请与会人员确认后签字\n"))

    def test_plain_text_ja_labels(self):
        ja = replace(
            self.outcome,
            demo=False,
            meta=replace(self.outcome.meta, language="ja", title="議事録"),
        )
        text = render_plain_text(ja)
        self.assertIn("一、主な協議事項", text)
        self.assertIn("担当者：", text)
        self.assertIn("未開始", text)
        self.assertIn("本議事録は AI の補助により作成されました", text)
        self.assertNotIn("演示模式", text)

    def test_json_has_all_fields_and_evidence(self):
        raw = render_json_text(self.outcome)
        payload = json.loads(raw)
        self.assertEqual(payload["schema_version"], "1.0")
        self.assertTrue(payload["demo"])
        self.assertEqual(payload["language"], "zh")
        self.assertEqual(payload["generated_at"], "2026-12-22T17:00:00+08:00")
        self.assertEqual(payload["meeting"]["attendee_source"], "transcript")
        self.assertEqual(payload["meeting"]["meeting_date_source"], "preset")
        self.assertEqual(payload["meeting"]["location_source"], "preset")
        self.assertEqual(payload["planned_model_calls"], 1)
        self.assertEqual(len(payload["discussion_items"]), 6)
        self.assertEqual(len(payload["decisions"]), 4)
        self.assertEqual(len(payload["todos"]), 6)
        self.assertEqual(len(payload["review_notes"]), 1)
        for group in ("discussion_items", "decisions", "todos"):
            for item in payload[group]:
                self.assertTrue(item["evidence"])
                self.assertIsInstance(item["evidence"][0]["line"], int)
        todo = payload["todos"][0]
        self.assertEqual(todo["status"], "未开始")
        self.assertEqual(todo["owner_display"], "林晓")
        self.assertEqual(todo["due_display"], "2026-12-23（推定）")
        self.assertEqual(todo["due_status"], "inferred")
        self.assertEqual(payload["todos"][-1]["owner_status"], "conflict")
        self.assertEqual(payload["todos"][-1]["owner_display"], "待定")
        self.assertTrue(raw.endswith("\n"))


class OutputsTests(unittest.TestCase):
    def test_write_outputs_all_three(self):
        outcome = demo_outcome()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            paths = write_outputs(
                outcome,
                root / "minutes.docx",
                summary_path=root / "minutes.txt",
                json_path=root / "minutes.json",
                include_evidence=True,
            )
            self.assertTrue(paths.docx.exists())
            self.assertTrue(paths.summary.exists())
            self.assertTrue(paths.json.exists())
            self.assertIn("演示模式", paths.summary.read_text(encoding="utf-8"))
            self.assertTrue(json.loads(paths.json.read_text(encoding="utf-8"))["demo"])
            doc = Document(str(paths.docx))
            self.assertEqual(len(doc.tables), 2)
            txt, js = derive_sidecar_paths(root / "minutes.docx")
            self.assertEqual(txt, root / "minutes.txt")
            self.assertEqual(js, root / "minutes.json")

    def test_path_validation_and_collision(self):
        outcome = demo_outcome()
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            with self.assertRaises(InputError):
                ensure_docx_path(root / "minutes.txt")
            with self.assertRaises(InputError):
                write_outputs(outcome, root / "a.docx", summary_path=root / "a.docx")
            with self.assertRaises(InputError):
                write_outputs(outcome, root / "b.docx", summary_path=root / "b.docx")
            self.assertFalse((root / "a.docx").exists())
            self.assertFalse((root / "b.docx").exists())
            with self.assertRaises(InputError):
                write_outputs(outcome, root / "c.docx", summary_path=root / "c.DOCX")

    def test_locked_existing_output_is_detected_with_actionable_message(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            locked = root / "minutes.docx"
            locked.write_bytes(b"existing locked minutes")
            with mock.patch(
                "meeting_minutes.outputs._can_write_existing",
                side_effect=lambda p: Path(p) != locked,
            ):
                with self.assertRaises(InputError) as ctx:
                    ensure_output_targets_writable(locked)
            message = str(ctx.exception)
            self.assertIn("占用或不可写", message)
            self.assertIn("Word", message)
            self.assertIn("minutes.docx", message)
            self.assertEqual(locked.read_bytes(), b"existing locked minutes")

    def test_find_writable_output_path_chooses_free_numbered_sibling(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            locked = root / "minutes.docx"
            locked.write_bytes(b"old")
            summary = root / "minutes.txt"
            json_out = root / "minutes.json"
            with mock.patch(
                "meeting_minutes.outputs._can_write_existing",
                side_effect=lambda p: Path(p) != locked,
            ):
                alternate = find_writable_output_path(
                    locked, summary_path=summary, json_path=json_out
                )
            self.assertEqual(alternate, root / "minutes_2.docx")
            # A pre-existing _2 sidecar pushes the next candidate to _3.
            (root / "minutes_2.txt").write_text("already here", encoding="utf-8")
            with mock.patch(
                "meeting_minutes.outputs._can_write_existing",
                side_effect=lambda p: Path(p) != locked,
            ):
                alternate3 = find_writable_output_path(
                    locked, summary_path=summary, json_path=json_out
                )
            self.assertEqual(alternate3, root / "minutes_3.docx")
            # With no lock, the normal target is returned unchanged.
            with mock.patch(
                "meeting_minutes.outputs._can_write_existing", return_value=True
            ):
                self.assertEqual(
                    find_writable_output_path(
                        locked, summary_path=summary, json_path=json_out
                    ),
                    locked,
                )
            # Missing file with writable parent is ready without any probe.
            self.assertEqual(
                find_writable_output_path(root / "brand_new.docx"),
                root / "brand_new.docx",
            )

    def test_permission_error_during_write_becomes_friendly_input_error(self):
        outcome = demo_outcome()
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "minutes.docx"
            err = PermissionError(13, "Permission denied", str(out))
            with mock.patch(
                "meeting_minutes.outputs.render_minutes_docx", side_effect=err
            ):
                with self.assertRaises(InputError) as ctx:
                    write_outputs(outcome, out)
            message = str(ctx.exception)
            self.assertIn("正在被其他程序占用或没有写入权限", message)
            self.assertIn("Word", message)
            self.assertIn(out.name, message)


if __name__ == "__main__":
    unittest.main()
