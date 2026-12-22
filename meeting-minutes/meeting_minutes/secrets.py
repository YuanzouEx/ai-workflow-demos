"""Secure API-key persistence via Windows Credential Manager (stdlib ctypes).

The API key is never written to settings.json, logs, documents, or any plain
text file. On Windows it is stored as a generic credential scoped to the
current Windows user; GET/SET/DELETE can be inspected in Credential Manager.
Other platforms get a clearly marked unavailable store (session-only key).
"""

from __future__ import annotations

import os
import sys
from functools import lru_cache
from typing import Protocol

DEFAULT_NAMESPACE = "MeetingMinutes:api-key:"


class SecretStoreError(Exception):
    """The OS credential store could not be read or written."""


class SecretStore(Protocol):
    def get(self, provider: str) -> str | None: ...
    def set(self, provider: str, secret: str) -> None: ...
    def delete(self, provider: str) -> None: ...


class MemorySecretStore:
    """Isolated in-memory store for tests and screenshot harnesses."""

    def __init__(self) -> None:
        self._items: dict[str, str] = {}

    def get(self, provider: str) -> str | None:
        return self._items.get(provider)

    def set(self, provider: str, secret: str) -> None:
        self._items[provider] = secret

    def delete(self, provider: str) -> None:
        self._items.pop(provider, None)


class UnavailableSecretStore:
    def get(self, provider: str) -> str | None:
        return None

    def set(self, provider: str, secret: str) -> None:
        raise SecretStoreError(
            "安全持久化 API Key 目前仅支持 Windows 凭据管理器；本平台只能使用会话级密钥。"
        )

    def delete(self, provider: str) -> None:
        return None


if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    class _CREDENTIALW(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD),
            ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR),
            ("Comment", wintypes.LPWSTR),
            ("LastWritten", wintypes.FILETIME),
            ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
            ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR),
            ("UserName", wintypes.LPWSTR),
        ]

    @lru_cache(maxsize=1)
    def _advapi32():
        api = ctypes.WinDLL("advapi32", use_last_error=True)
        api.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIALW), wintypes.DWORD]
        api.CredWriteW.restype = wintypes.BOOL
        api.CredReadW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.POINTER(_CREDENTIALW)),
        ]
        api.CredReadW.restype = wintypes.BOOL
        api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
        api.CredDeleteW.restype = wintypes.BOOL
        api.CredFree.argtypes = [wintypes.LPVOID]
        api.CredFree.restype = None
        return api

    _ERROR_NOT_FOUND = 1168
    _CRED_TYPE_GENERIC = 1
    _CRED_PERSIST_LOCAL_MACHINE = 2

    class WindowsCredentialStore:
        """Generic credentials stored for the current Windows user."""

        def __init__(self, namespace: str = DEFAULT_NAMESPACE) -> None:
            self.namespace = namespace

        def _target(self, provider: str) -> str:
            return f"{self.namespace}{provider}"

        def get(self, provider: str) -> str | None:
            api = _advapi32()
            credential_ptr = ctypes.POINTER(_CREDENTIALW)()
            ok = api.CredReadW(
                self._target(provider),
                _CRED_TYPE_GENERIC,
                0,
                ctypes.byref(credential_ptr),
            )
            if not ok:
                error = ctypes.get_last_error()
                if error == _ERROR_NOT_FOUND:
                    return None
                raise SecretStoreError(
                    f"无法读取 Windows 凭据管理器（Win32 错误 {error}）。"
                )
            try:
                credential = credential_ptr.contents
                size = int(credential.CredentialBlobSize)
                if size <= 0 or not credential.CredentialBlob:
                    return None
                raw = ctypes.string_at(credential.CredentialBlob, size)
                try:
                    value = raw.decode("utf-16-le").rstrip("\x00")
                except UnicodeDecodeError as exc:
                    raise SecretStoreError("Windows 凭据管理器中的 API Key 数据已损坏。") from exc
                return value or None
            finally:
                api.CredFree(ctypes.cast(credential_ptr, ctypes.c_void_p))

        def set(self, provider: str, secret: str) -> None:
            if not secret:
                raise SecretStoreError("API Key 为空，无法保存到 Windows 凭据管理器。")
            api = _advapi32()
            blob = secret.encode("utf-16-le")
            buffer = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
            credential = _CREDENTIALW()
            credential.Flags = 0
            credential.Type = _CRED_TYPE_GENERIC
            credential.TargetName = self._target(provider)
            credential.Comment = "Meeting Minutes Generator API key"
            credential.CredentialBlobSize = len(blob)
            credential.CredentialBlob = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))
            credential.Persist = _CRED_PERSIST_LOCAL_MACHINE
            credential.UserName = "meeting-minutes"
            ok = api.CredWriteW(ctypes.byref(credential), 0)
            if not ok:
                error = ctypes.get_last_error()
                raise SecretStoreError(
                    f"无法写入 Windows 凭据管理器（Win32 错误 {error}）。"
                    "本次会话仍可使用该 Key，但下次启动不会记住。"
                )

        def delete(self, provider: str) -> None:
            api = _advapi32()
            ok = api.CredDeleteW(self._target(provider), _CRED_TYPE_GENERIC, 0)
            if not ok:
                error = ctypes.get_last_error()
                if error != _ERROR_NOT_FOUND:
                    raise SecretStoreError(
                        f"无法从 Windows 凭据管理器删除已保存的 API Key（Win32 错误 {error}）。"
                    )


def create_secret_store() -> SecretStore:
    """Return the OS-backed store on Windows, a safe no-op elsewhere."""

    if os.name == "nt":
        return WindowsCredentialStore()
    return UnavailableSecretStore()
