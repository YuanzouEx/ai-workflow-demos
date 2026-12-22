from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from meeting_minutes.config import (
    PROVIDER_ANTHROPIC,
    PROVIDER_DEMO,
    PROVIDER_OPENAI,
    GuiSettings,
    Limits,
    RuntimeConfig,
    default_gui_settings_path,
    load_gui_settings,
    load_runtime_config,
    save_gui_settings,
    validate_runtime_config,
)
from meeting_minutes.errors import ConfigError


class ConfigTests(unittest.TestCase):
    def test_defaults(self):
        cfg = load_runtime_config({})
        self.assertEqual(cfg.provider, PROVIDER_ANTHROPIC)
        self.assertEqual(cfg.base_url, "https://api.anthropic.com")
        self.assertEqual(cfg.model, "")
        self.assertEqual(cfg.api_key, "")
        self.assertEqual(cfg.timeout, 60.0)
        self.assertEqual(cfg.max_retries, 3)
        self.assertEqual(cfg.backoff_base, 1.0)
        self.assertEqual(cfg.limits, Limits(4000, 60000, 16))
        self.assertNotIn("api_key", repr(cfg))

    def test_env_and_overrides(self):
        env = {
            "MEETING_MINUTES_PROVIDER": "openai",
            "MEETING_MINUTES_MODEL": "model-from-env",
            "MEETING_MINUTES_BASE_URL": "https://endpoint.example/v1",
            "OPENAI_API_KEY": "openai-env-key",
            "MEETING_MINUTES_TIMEOUT": "12.5",
            "MEETING_MINUTES_MAX_RETRIES": "0",
            "MEETING_MINUTES_BACKOFF_SECONDS": "0.25",
            "MEETING_MINUTES_CHUNK_THRESHOLD": "1800",
            "MEETING_MINUTES_MAX_INPUT_CHARS": "50000",
            "MEETING_MINUTES_MAX_MODEL_CALLS": "8",
        }
        cfg = load_runtime_config(env)
        self.assertEqual(cfg.provider, PROVIDER_OPENAI)
        self.assertEqual(cfg.model, "model-from-env")
        self.assertEqual(cfg.base_url, "https://endpoint.example/v1")
        self.assertEqual(cfg.api_key, "openai-env-key")
        self.assertEqual(cfg.timeout, 12.5)
        self.assertEqual(cfg.max_retries, 0)
        self.assertEqual(cfg.backoff_base, 0.25)
        self.assertEqual(cfg.limits, Limits(1800, 50000, 8))

        cfg2 = load_runtime_config(
            env,
            provider="anthropic",
            model="override-model",
            base_url="https://proxy.example",
            api_key="override-key",
        )
        self.assertEqual(cfg2.provider, PROVIDER_ANTHROPIC)
        self.assertEqual(cfg2.model, "override-model")
        self.assertEqual(cfg2.base_url, "https://proxy.example")
        self.assertEqual(cfg2.api_key, "override-key")

    def test_provider_key_specific_and_general_precedence(self):
        cfg = load_runtime_config(
            {"ANTHROPIC_API_KEY": "anth", "OPENAI_API_KEY": "oai", "MEETING_MINUTES_API_KEY": "gen"}
        )
        self.assertEqual(cfg.api_key, "gen")
        self.assertEqual(
            load_runtime_config({"MEETING_MINUTES_PROVIDER": "openai", "OPENAI_API_KEY": "oai"}).api_key,
            "oai",
        )

    def test_bad_numbers_raise_config_error(self):
        for key, value in [
            ("MEETING_MINUTES_TIMEOUT", "abc"),
            ("MEETING_MINUTES_MAX_RETRIES", "-1"),
            ("MEETING_MINUTES_CHUNK_THRESHOLD", "0"),
            ("MEETING_MINUTES_MAX_MODEL_CALLS", "1.5"),
        ]:
            with self.subTest(key=key):
                with self.assertRaises(ConfigError):
                    load_runtime_config({key: value})

    def test_unknown_provider_raises(self):
        with self.assertRaises(ConfigError):
            load_runtime_config({"MEETING_MINUTES_PROVIDER": "somebody"})

    def test_validation_messages(self):
        with self.assertRaises(ConfigError) as ctx:
            validate_runtime_config(RuntimeConfig())
        self.assertIn("模型 ID", str(ctx.exception))
        with self.assertRaises(ConfigError) as ctx:
            validate_runtime_config(RuntimeConfig(model="m"))
        self.assertIn("API Key", str(ctx.exception))
        with self.assertRaises(ConfigError) as ctx:
            validate_runtime_config(
                RuntimeConfig(provider=PROVIDER_OPENAI, model="m", api_key="k")
            )
        self.assertIn("Base URL", str(ctx.exception))
        with self.assertRaises(ConfigError):
            validate_runtime_config(
                RuntimeConfig(
                    provider=PROVIDER_OPENAI,
                    model="m",
                    api_key="k",
                    base_url="ftp://bad",
                )
            )
        validate_runtime_config(RuntimeConfig(provider=PROVIDER_DEMO))
        validate_runtime_config(
            RuntimeConfig(provider=PROVIDER_OPENAI, model="m", api_key="k", base_url="https://x")
        )

    def test_gui_settings_path_and_round_trip(self):
        env = {"APPDATA": r"C:\Users\demo\AppData\Roaming"}
        self.assertEqual(
            default_gui_settings_path(env),
            Path(r"C:\Users\demo\AppData\Roaming") / "MeetingMinutes" / "settings.json",
        )
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "nested" / "settings.json"
            save_gui_settings(
                GuiSettings(provider=PROVIDER_OPENAI, model="m1", base_url="https://x/v1"), path
            )
            raw = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(
                raw,
                {
                    "version": 1,
                    "provider": PROVIDER_OPENAI,
                    "model": "m1",
                    "base_url": "https://x/v1",
                },
            )
            self.assertNotIn("api_key", path.read_text(encoding="utf-8"))
            self.assertNotIn("secret", path.read_text(encoding="utf-8"))
            loaded = load_gui_settings({}, path)
            self.assertEqual(loaded, GuiSettings(PROVIDER_OPENAI, "m1", "https://x/v1"))
            # Explicit environment values win over persisted non-secret settings.
            loaded_env = load_gui_settings(
                {"MEETING_MINUTES_PROVIDER": "anthropic", "MEETING_MINUTES_MODEL": "env-model"}, path
            )
            self.assertEqual(loaded_env.provider, PROVIDER_ANTHROPIC)
            self.assertEqual(loaded_env.model, "env-model")

    def test_corrupt_gui_settings_fall_back(self):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "settings.json"
            path.write_text("{not-json", encoding="utf-8")
            loaded = load_gui_settings({}, path)
            self.assertEqual(loaded.provider, PROVIDER_ANTHROPIC)


if __name__ == "__main__":
    unittest.main()
