from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import minutes
from docx import Document
from meeting_minutes.demo_data import load_demo_sample_text

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "examples" / "sample_meeting.txt"


class CLITests(unittest.TestCase):
    def _run(self, argv, **kwargs):
        out, err = io.StringIO(), io.StringIO()
        rc = minutes.run(argv, env=kwargs.pop("env", {}), stdout=out, stderr=err, **kwargs)
        return rc, out.getvalue(), err.getvalue()

    def test_help_includes_privacy_warning_and_all_agreed_flags(self):
        help_text = minutes.build_parser().format_help()
        self.assertIn("隐私", help_text)
        self.assertIn("第三方模型", help_text)
        self.assertIn("不自动脱敏", help_text)
        for flag in (
            "--input",
            "--clipboard",
            "--output",
            "--title",
            "--date",
            "--attendees",
            "--lang",
            "--location",
            "--summary",
            "--json",
            "--evidence",
            "--demo",
        ):
            self.assertIn(flag, help_text)

    def test_demo_end_to_end_with_all_sidecars(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out = root / "demo.docx"
            txt = root / "demo.txt"
            js = root / "demo.json"
            rc, stdout, stderr = self._run(
                [
                    "--demo",
                    "--input",
                    str(SAMPLE),
                    "--output",
                    str(out),
                    "--summary",
                    str(txt),
                    "--json",
                    str(js),
                    "--evidence",
                ]
            )
            self.assertEqual(rc, 0, stderr)
            self.assertEqual(stderr, "")
            self.assertIn("演示模式｜使用预置示例响应，非真实 AI 整理", stdout)
            self.assertIn("核心讨论 6 条｜决议 4 条｜待办 6 条", stdout)
            for path in (out, txt, js):
                self.assertTrue(path.exists(), path)
            doc = Document(str(out))
            self.assertIn("演示模式", doc.paragraphs[0].text)
            self.assertEqual(len(doc.tables), 2)
            self.assertIn("原文依据对照", "\n".join(p.text for p in doc.paragraphs))
            self.assertIn("演示模式", txt.read_text(encoding="utf-8"))
            payload = json.loads(js.read_text(encoding="utf-8"))
            self.assertTrue(payload["demo"])
            self.assertEqual(payload["meeting"]["meeting_date"], "2026-12-15")

    def test_demo_uses_preset_date_location_even_without_flags(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out.docx"
            rc, stdout, stderr = self._run(
                ["--demo", "--input", str(SAMPLE), "--output", str(out)]
            )
            self.assertEqual(rc, 0, stderr)
            doc = Document(str(out))
            texts = [p.text for p in doc.paragraphs]
            self.assertIn("会议日期：2026-12-15", texts)
            self.assertIn("地点：三楼第一会议室", texts)

    def test_demo_with_other_language_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out.docx"
            rc, stdout, stderr = self._run(
                ["--demo", "--lang", "ja", "--input", str(SAMPLE), "--output", str(out)]
            )
            self.assertEqual(rc, 1)
            self.assertIn("中文预置响应", stderr)
            self.assertFalse(out.exists())

    def test_demo_with_real_provider_flags_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out.docx"
            rc, stdout, stderr = self._run(
                ["--demo", "--model", "x", "--input", str(SAMPLE), "--output", str(out)]
            )
            self.assertEqual(rc, 1)
            self.assertIn("--demo", stderr)
            self.assertFalse(out.exists())

    def test_empty_input_returns_one_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp = root / "empty.txt"
            inp.write_text(" \n\t\n", encoding="utf-8")
            out = root / "out.docx"
            rc, stdout, stderr = self._run(
                ["--demo", "--input", str(inp), "--output", str(out)]
            )
            self.assertEqual(rc, 1)
            self.assertIn("输入为空", stderr)
            self.assertFalse(out.exists())

    def test_missing_api_config_returns_one_without_file(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "out.docx"
            rc, stdout, stderr = self._run(
                ["--input", str(SAMPLE), "--output", str(out)]
            )
            self.assertEqual(rc, 1)
            self.assertIn("未配置模型 ID", stderr)
            self.assertFalse(out.exists())

    def test_invalid_cli_arguments_and_paths(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            out = root / "out.docx"
            cases = [
                [],
                ["--input", str(SAMPLE), "--clipboard", "--output", str(out)],
                ["--input", str(SAMPLE), "--output", str(root / "out.txt")],
                ["--demo", "--input", str(SAMPLE), "--output", str(out), "--date", "2026/12/15"],
                ["--demo", "--input", str(root / "missing.txt"), "--output", str(out)],
            ]
            for argv in cases:
                with self.subTest(argv=argv):
                    rc, _, stderr = self._run(argv)
                    self.assertEqual(rc, 1)
                    self.assertTrue(stderr.strip())
                    self.assertFalse(out.exists())

    def test_invalid_utf8_input_is_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            inp = root / "bad.txt"
            inp.write_bytes(b"\xff\xfe\xfa")
            out = root / "out.docx"
            rc, _, stderr = self._run(
                ["--demo", "--input", str(inp), "--output", str(out)]
            )
            self.assertEqual(rc, 1)
            self.assertIn("UTF-8", stderr)
            self.assertFalse(out.exists())

    def test_clipboard_reader_is_injected_and_honours_utf8_bom(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "clip.docx"
            rc, stdout, stderr = self._run(
                ["--demo", "--clipboard", "--output", str(out)],
                clipboard_reader=lambda: "\ufeff" + load_demo_sample_text(),
            )
            self.assertEqual(rc, 0, stderr)
            self.assertTrue(out.exists())
            self.assertIn("演示模式", stdout)

    def test_unreachable_real_endpoint_writes_fallback_and_returns_two(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "fallback.docx"
            rc, stdout, stderr = self._run(
                [
                    "--provider",
                    "openai-compatible",
                    "--model",
                    "test-model",
                    "--base-url",
                    "http://127.0.0.1:1/v1",
                    "--input",
                    str(SAMPLE),
                    "--output",
                    str(out),
                ],
                env={
                    "OPENAI_API_KEY": "not-a-real-key",
                    "MEETING_MINUTES_TIMEOUT": "1",
                    "MEETING_MINUTES_BACKOFF_SECONDS": "0",
                },
            )
            self.assertEqual(rc, 2, stderr)
            self.assertIn("AI 整理失败", stderr)
            self.assertIn("已生成降级文档", stdout)
            self.assertTrue(out.exists())
            doc = Document(str(out))
            texts = [p.text for p in doc.paragraphs]
            self.assertIn("AI 整理失败，请人工处理", texts[0])
            self.assertIn("原始文字稿", texts)
            self.assertIn("陈晨：最后，客户满意度调研原定这个月完成，现在数据还没收齐，需要延后。"
                          "调研由许安继续跟进，新的截止日期等数据齐了再定。", texts)

    def test_locked_output_file_fails_early_with_actionable_message(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td) / "locked.docx"
            out.write_bytes(b"original bytes")
            with mock.patch(
                "meeting_minutes.outputs._can_write_existing",
                side_effect=lambda p: Path(p) != out,
            ):
                rc, stdout, stderr = self._run(
                    ["--demo", "--input", str(SAMPLE), "--output", str(out)]
                )
            self.assertEqual(rc, 1)
            self.assertIn("占用或不可写", stderr)
            self.assertIn("关闭占用该文件的程序", stderr)
            self.assertIn("locked.docx", stderr)
            self.assertEqual(out.read_bytes(), b"original bytes")


if __name__ == "__main__":
    unittest.main()
