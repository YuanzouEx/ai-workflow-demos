from __future__ import annotations

import os
import sys
import unittest
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from meeting_minutes.secrets import (
    MemorySecretStore,
    SecretStoreError,
    UnavailableSecretStore,
    create_secret_store,
)


class MemorySecretStoreTests(unittest.TestCase):
    def test_round_trip_separate_providers_and_delete(self):
        store = MemorySecretStore()
        self.assertIsNone(store.get("anthropic"))
        store.set("anthropic", "key-a")
        store.set("openai-compatible", "key-o")
        self.assertEqual(store.get("anthropic"), "key-a")
        self.assertEqual(store.get("openai-compatible"), "key-o")
        store.delete("anthropic")
        self.assertIsNone(store.get("anthropic"))
        self.assertEqual(store.get("openai-compatible"), "key-o")
        store.delete("never-existed")

    def test_unavailable_store_raises_clear_error(self):
        store = UnavailableSecretStore()
        self.assertIsNone(store.get("anthropic"))
        with self.assertRaises(SecretStoreError) as ctx:
            store.set("anthropic", "x")
        self.assertIn("Windows", str(ctx.exception))
        store.delete("anthropic")


@unittest.skipUnless(os.name == "nt", "Windows Credential Manager is Windows-only")
class WindowsCredentialStoreTests(unittest.TestCase):
    def setUp(self):
        from meeting_minutes.secrets import WindowsCredentialStore

        # A unique namespace isolates the test from any real saved API keys.
        self.namespace = f"MeetingMinutes:selftest:{uuid.uuid4().hex}:"
        self.provider = "anthropic"
        self.store = WindowsCredentialStore(namespace=self.namespace)

    def tearDown(self):
        try:
            self.store.delete(self.provider)
        except Exception:
            pass

    def test_roundtrip_overwrite_delete_and_missing(self):
        self.assertIsNone(self.store.get(self.provider))
        secret = "selftest-secret-中文-abc123"
        self.store.set(self.provider, secret)
        self.assertEqual(self.store.get(self.provider), secret)
        self.store.set(self.provider, "updated-secret")
        self.assertEqual(self.store.get(self.provider), "updated-secret")
        self.store.delete(self.provider)
        self.assertIsNone(self.store.get(self.provider))
        self.store.delete(self.provider)  # deleting a missing credential is fine

    def test_providers_are_isolated(self):
        self.store.set("anthropic", "anthropic-secret")
        try:
            self.store.set("openai-compatible", "openai-secret")
            self.assertEqual(self.store.get("anthropic"), "anthropic-secret")
            self.assertEqual(self.store.get("openai-compatible"), "openai-secret")
        finally:
            self.store.delete("openai-compatible")

    def test_create_secret_store_returns_windows_store(self):
        from meeting_minutes.secrets import WindowsCredentialStore

        if os.name == "nt":
            self.assertIsInstance(create_secret_store(), WindowsCredentialStore)
        else:
            self.assertIsInstance(create_secret_store(), UnavailableSecretStore)


if __name__ == "__main__":
    unittest.main()
