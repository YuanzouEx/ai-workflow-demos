"""Windows-first Unicode clipboard reader using only the standard library."""

from __future__ import annotations

import os
import sys

from .errors import ClipboardError


def read_clipboard_text() -> str:
    if os.name != "nt" and sys.platform != "win32":
        raise ClipboardError(
            "剪贴板读取目前仅支持 Windows；请改用 --input meeting_notes.txt。"
        )
    try:
        import ctypes
        from ctypes import wintypes
    except Exception as exc:  # pragma: no cover - platform guard
        raise ClipboardError("当前 Python 无法使用 ctypes 读取剪贴板。") from exc

    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
        user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
        user32.OpenClipboard.argtypes = [wintypes.HWND]
        user32.OpenClipboard.restype = wintypes.BOOL
        user32.CloseClipboard.argtypes = []
        user32.CloseClipboard.restype = wintypes.BOOL
        user32.GetClipboardData.argtypes = [wintypes.UINT]
        user32.GetClipboardData.restype = wintypes.HANDLE
        kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalLock.restype = wintypes.LPVOID
        kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
        kernel32.GlobalUnlock.restype = wintypes.BOOL

        cf_unicode_text = 13
        if not user32.IsClipboardFormatAvailable(cf_unicode_text):
            raise ClipboardError("剪贴板中没有可读取的文本，请先复制会议文字稿。")
        if not user32.OpenClipboard(None):
            raise ClipboardError("无法打开剪贴板，请稍后重试或检查桌面会话。")
        try:
            handle = user32.GetClipboardData(cf_unicode_text)
            if not handle:
                raise ClipboardError("读取剪贴板文本失败。")
            pointer = kernel32.GlobalLock(handle)
            if not pointer:
                raise ClipboardError("无法访问剪贴板中的文本。")
            try:
                return ctypes.wstring_at(pointer)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()
    except ClipboardError:
        raise
    except Exception as exc:
        raise ClipboardError(f"读取剪贴板失败：{exc}") from exc
