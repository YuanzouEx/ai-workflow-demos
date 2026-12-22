from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import tkinter as tk
except Exception:  # pragma: no cover
    tk = None

from docx import Document

from meeting_minutes.gui import MinutesApp, _SettingsDialog
from meeting_minutes.secrets import MemorySecretStore
from tests.helpers import ScriptedProvider, raw_json
from tests.test_service import TEXT, valid_single_raw


def _button_texts(widget):
    found = []
    for child in widget.winfo_children():
        try:
            text = child.cget("text")
        except Exception:
            text = None
        if text:
            found.append(str(text))
        found.extend(_button_texts(child))
    return found


@unittest.skipIf(tk is None, "tkinter is not available")
class GuiSmokeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        try:
            self.root = tk.Tk()
        except tk.TclError as exc:  # pragma: no cover - display-less CI
            self._tmp.cleanup()
            self.skipTest(f"Tk display unavailable: {exc}")
        self.root.withdraw()
        self.addCleanup(self._tmp.cleanup)

        def destroy():
            try:
                self.root.destroy()
            except tk.TclError:
                pass

        self.addCleanup(destroy)

    def _env(self, **extra):
        env = {"APPDATA": str(self.tmp), "PATH": os.environ.get("PATH", "")}
        env.update(extra)
        return env

    def _app(self, *, env=None, provider_factory=None, secret_store=None):
        return MinutesApp(
            self.root,
            env=self._env() if env is None else env,
            settings_path=self.tmp / "MeetingMinutes" / "settings.json",
            provider_factory=provider_factory,
            secret_store=secret_store if secret_store is not None else MemorySecretStore(),
        )

    def _wait_generation(self, app, timeout=15.0):
        deadline = time.time() + timeout
        while app._generating and time.time() < deadline:
            self.root.update()
            time.sleep(0.02)
        self.root.update()
        self.assertFalse(app._generating, app.status_label.cget("text"))

    def test_first_run_is_unconfigured_with_explicit_actions_no_network(self):
        app = self._app()
        self.assertFalse(app._demo_active)
        self.assertEqual(app.provider_status_label.cget("text"), "未配置模型 API")
        self.assertNotEqual(app.notice_frame.grid_info(), {})
        text = app.notice_frame.winfo_children()[0]
        labels = _button_texts(text)
        self.assertIn("配置 API", labels)
        self.assertIn("用内置样例演示", labels)
        self.assertEqual(app.demo_var.get(), False)
        self.assertEqual(app.char_label.cget("text"), "0 字符")
        self.assertEqual(app.provider_status_label.cget("fg"), "#8A4B08")

        # Typing only updates the counter; it does not submit, call a model or write a file.
        app.text.insert("1.0", "张三：先别发出去，这是一份草稿。")
        self.root.update()
        self.assertEqual(
            app.char_label.cget("text"), f"{len('张三：先别发出去，这是一份草稿。')} 字符"
        )
        self.assertFalse(app._generating)
        self.assertIsNone(app._last_result)
        self.assertEqual(list(self.tmp.glob("*.docx")), [])

        # Empty submit shows an inline warning and writes nothing.
        app.text.delete("1.0", "end")
        out = self.tmp / "never.docx"
        app.output_var.set(str(out))
        app._on_generate()
        self.root.update()
        self.assertIn("请先输入或粘贴会议文字稿", app.status_label.cget("text"))
        self.assertFalse(app._generating)
        self.assertFalse(out.exists())

    def test_invalid_gui_date_and_output_are_inline_errors(self):
        app = self._app()
        app.text.insert("1.0", "张三：内容。")
        app.date_var.set("2026/12/15")
        app.output_var.set(str(self.tmp / "x.docx"))
        app._on_generate()
        self.assertIn("YYYY-MM-DD", app.status_label.cget("text"))
        app.date_var.set("")
        app.output_var.set(str(self.tmp / "x.txt"))
        app._on_generate()
        self.assertIn(".docx", app.status_label.cget("text"))
        self.assertFalse(app._generating)

    def test_demo_mode_loads_sample_locks_fields_and_generates_labeled_files(self):
        app = self._app()
        # Put a draft in place to prove demo entry/exit does not destroy the user's text.
        app.text.insert("1.0", "我的草稿")
        app.title_var.set("我的标题")
        app._refresh_char_counter()
        app.enter_demo_mode()
        self.root.update()
        self.assertTrue(app._demo_active)
        self.assertTrue(app.demo_var.get())
        self.assertEqual(app.date_var.get(), "2026-12-15")
        self.assertEqual(app.location_var.get(), "三楼第一会议室")
        self.assertEqual(app.lang_display_var.get(), "中文（zh）")
        self.assertEqual(str(app.text.cget("state")), "disabled")
        self.assertEqual(str(app.date_entry.cget("state")), "disabled")
        # Output path stays editable (the user chooses where demo output goes).
        self.assertNotEqual(str(app.output_entry.cget("state")), "disabled")
        self.assertEqual(app.provider_status_label.cget("text"), "演示模式｜非真实 AI")
        self.assertIn("演示模式", app.status_label.cget("text"))

        out = self.tmp / "gui_demo.docx"
        app.output_var.set(str(out))
        app.summary_var.set(True)
        app.json_var.set(True)
        app.evidence_var.set(True)
        app.generate_button.invoke()
        self._wait_generation(app)
        self.assertEqual(app._last_result, out)
        self.assertTrue(out.exists())
        self.assertTrue(out.with_suffix(".txt").exists())
        self.assertTrue(out.with_suffix(".json").exists())
        self.assertIn("演示模式", app.status_label.cget("text"))
        self.assertIn("待定负责人 1 项", app.status_label.cget("text"))
        self.assertIn("截止日期未明确 2 项（推定 4 项）", app.status_label.cget("text"))
        self.assertTrue(app.open_word_button.winfo_manager())
        self.assertTrue(app.open_folder_button.winfo_manager())
        doc = Document(str(out))
        self.assertIn("演示模式", doc.paragraphs[0].text)
        self.assertEqual(len(doc.tables), 2)
        self.assertEqual(str(app.generate_button.cget("state")), "normal")

        # Exiting demo restores the draft and unlocks the editor.
        app.exit_demo_mode()
        self.root.update()
        self.assertFalse(app._demo_active)
        self.assertFalse(app.demo_var.get())
        self.assertEqual(app.text.get("1.0", "end-1c"), "我的草稿")
        self.assertEqual(app.title_var.get(), "我的标题")
        self.assertEqual(str(app.text.cget("state")), "normal")
        self.assertEqual(app.provider_status_label.cget("text"), "未配置模型 API")

    def test_real_mode_handler_uses_injected_fake_backend_without_network(self):
        provider = ScriptedProvider([valid_single_raw()])

        def factory(_config):
            return provider

        env = self._env(
            MEETING_MINUTES_PROVIDER="anthropic",
            MEETING_MINUTES_MODEL="fake-model",
            ANTHROPIC_API_KEY="fake-key",
        )
        app = self._app(env=env, provider_factory=factory)
        self.assertIn("已配置：Anthropic · fake-model", app.provider_status_label.cget("text"))
        self.assertEqual(app.notice_frame.grid_info(), {})
        app.text.insert("1.0", TEXT)
        app.date_var.set("2026-12-15")
        out = self.tmp / "real_fake.docx"
        app.output_var.set(str(out))
        app.generate_button.invoke()
        self._wait_generation(app)
        self.assertEqual(len(provider.calls), 1)
        self.assertTrue(out.exists())
        self.assertEqual(app._last_result, out)
        self.assertTrue(app.status_label.cget("text").startswith("已完成：real_fake.docx"))
        self.assertIn("核心讨论 1 · 决议 1 · 待办 2", app.status_label.cget("text"))
        doc = Document(str(out))
        full = "\n".join(p.text for p in doc.paragraphs)
        self.assertNotIn("演示模式", full)
        self.assertIn("周五发版", full)
        self.assertIn("完成报告", full)

    def test_blank_date_and_location_fields_are_filled_from_explicit_transcript_metadata(self):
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
        env = self._env(
            MEETING_MINUTES_PROVIDER="anthropic",
            MEETING_MINUTES_MODEL="fake-model",
            ANTHROPIC_API_KEY="fake-key",
        )
        app = self._app(env=env, provider_factory=lambda _cfg: provider)
        app.text.insert("1.0", text)
        # This is the user-visible bug path: GUI fields are intentionally left blank.
        self.assertEqual(app.date_var.get(), "")
        self.assertEqual(app.location_var.get(), "")
        out = self.tmp / "metadata_from_transcript.docx"
        app.output_var.set(str(out))
        app.generate_button.invoke()
        self._wait_generation(app)
        self.assertEqual(len(provider.calls), 1)
        self.assertTrue(out.exists())
        doc = Document(str(out))
        texts = [p.text for p in doc.paragraphs]
        self.assertIn("会议日期：2026-12-22（从文字稿识别）", texts)
        self.assertIn("地点：公司三楼大会议室（从文字稿识别）", texts)
        rows = [[c.text for c in row.cells] for row in doc.tables[0].rows[1:]]
        self.assertEqual(rows[0][2:], ["张三", "2026-12-23（推定）", "未开始"])
        self.assertEqual(app.date_var.get(), "")
        self.assertEqual(app.location_var.get(), "")

    def test_locked_output_file_is_auto_renamed_to_numbered_sibling(self):
        app = self._app()
        app.enter_demo_mode()
        locked = self.tmp / "年度总结纪要.docx"
        locked.write_bytes(b"previous locked minutes")
        app.output_var.set(str(locked))
        app.summary_var.set(True)
        with mock.patch(
            "meeting_minutes.outputs._can_write_existing",
            side_effect=lambda p: Path(p) != locked,
        ):
            app.generate_button.invoke()
            self._wait_generation(app)
        alternate = self.tmp / "年度总结纪要_2.docx"
        self.assertTrue(alternate.exists())
        self.assertTrue(alternate.with_suffix(".txt").exists())
        self.assertFalse(alternate.with_suffix(".json").exists())
        self.assertEqual(app.output_var.get(), str(alternate))
        self.assertEqual(app._last_result, alternate)
        self.assertEqual(locked.read_bytes(), b"previous locked minutes")
        status = app.status_label.cget("text")
        self.assertIn("原输出文件", status)
        self.assertIn("已自动改用", status)
        self.assertIn("年度总结纪要_2.docx", status)
        self.assertEqual(app.provider_status_label.cget("text"), "演示模式｜非真实 AI")

    def test_settings_remember_key_in_secret_store_and_never_in_settings_file(self):
        store = MemorySecretStore()
        app = self._app(secret_store=store)
        app.apply_settings_from_dialog(
            "anthropic", "claude-test", "", "session-only-secret-123"
        )
        self.root.update()
        self.assertEqual(app.settings.provider, "anthropic")
        self.assertEqual(app.settings.model, "claude-test")
        self.assertIn("已配置：Anthropic · claude-test", app.provider_status_label.cget("text"))
        settings_file = self.tmp / "MeetingMinutes" / "settings.json"
        self.assertTrue(settings_file.exists())
        raw = settings_file.read_text(encoding="utf-8")
        self.assertNotIn("session-only-secret-123", raw)
        self.assertNotIn("api_key", raw)
        self.assertEqual(app._session_key, "session-only-secret-123")
        self.assertEqual(store.get("anthropic"), "session-only-secret-123")
        self.assertTrue(app._secret_key_persisted)
        self.assertIn("Windows 凭据管理器", app.status_label.cget("text"))
        # A different provider does not reuse the Anthropic session key.
        self.assertIsNone(app._session_key_for("openai-compatible"))

    def test_remembered_key_survives_restart_and_unchecking_deletes_it(self):
        store = MemorySecretStore()
        app = self._app(secret_store=store)
        app.apply_settings_from_dialog(
            "anthropic", "claude-test", "", "remembered-secret-456", remember_key=True
        )
        self.root.destroy()
        self.root = tk.Tk()
        self.root.withdraw()
        app2 = self._app(secret_store=store)
        # No API key was typed in this new window; it came from the secure store.
        self.assertEqual(app2._session_key, "remembered-secret-456")
        self.assertEqual(app2._session_key_provider, "anthropic")
        self.assertTrue(app2._secret_key_persisted)
        self.assertEqual(app2.provider_status_label.cget("text"), "已配置：Anthropic · claude-test")
        self.assertEqual(app2.notice_frame.grid_info(), {})
        self.assertEqual(app2._effective_config().api_key, "remembered-secret-456")
        # Unchecking "remember" removes the stored key but keeps this session usable.
        app2.apply_settings_from_dialog(
            "anthropic", "claude-test", "", "", remember_key=False
        )
        self.assertIsNone(store.get("anthropic"))
        self.assertFalse(app2._secret_key_persisted)
        self.assertEqual(app2._session_key_for("anthropic"), "remembered-secret-456")
        self.root.destroy()
        self.root = tk.Tk()
        self.root.withdraw()
        app3 = self._app(secret_store=store)
        self.assertIsNone(app3._session_key)
        self.assertEqual(app3.provider_status_label.cget("text"), "未配置模型 API")

    def test_settings_dialog_defaults_to_remembering_key_securely(self):
        app = self._app()
        dialog = _SettingsDialog(app)
        self.root.update()
        self.assertTrue(dialog.remember_var.get())
        self.assertIn("凭据管理器", dialog.remember_key_check.cget("text"))
        self.assertIn("不写入", dialog.winfo_children()[0].winfo_children()[1].cget("text"))
        dialog.destroy()


if __name__ == "__main__":
    unittest.main()
