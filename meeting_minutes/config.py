"""Environment/CLI configuration, limits, and safe GUI preference storage."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

from .errors import ConfigError

PROVIDER_ANTHROPIC = "anthropic"
PROVIDER_OPENAI = "openai-compatible"
PROVIDER_DEMO = "demo"
PROVIDERS = (PROVIDER_ANTHROPIC, PROVIDER_OPENAI, PROVIDER_DEMO)
_PROVIDER_ALIASES = {
    "anthropic": PROVIDER_ANTHROPIC,
    "claude": PROVIDER_ANTHROPIC,
    "openai": PROVIDER_OPENAI,
    "openai-compatible": PROVIDER_OPENAI,
    "openai_compatible": PROVIDER_OPENAI,
    "demo": PROVIDER_DEMO,
}


@dataclass
class Limits:
    chunk_threshold: int = 4000
    max_input_chars: int = 60000
    max_model_calls: int = 16


@dataclass
class RuntimeConfig:
    provider: str = PROVIDER_ANTHROPIC
    model: str = ""
    base_url: str = ""
    api_key: str = field(default="", repr=False)
    timeout: float = 60.0
    max_retries: int = 3
    backoff_base: float = 1.0
    limits: Limits = field(default_factory=Limits)


@dataclass
class GuiSettings:
    """Only non-secret preferences. API keys are deliberately not a field."""

    provider: str = PROVIDER_ANTHROPIC
    model: str = ""
    base_url: str = ""


def _env_int(env: Mapping[str, str], name: str, default: int, *, minimum: int) -> int:
    raw = env.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        value = int(str(raw).strip())
    except ValueError as exc:
        raise ConfigError(f"环境变量 {name} 必须是整数，当前为：{raw!r}") from exc
    if value < minimum:
        raise ConfigError(f"环境变量 {name} 不能小于 {minimum}，当前为：{value}")
    return value


def _env_float(env: Mapping[str, str], name: str, default: float, *, minimum: float) -> float:
    raw = env.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        value = float(str(raw).strip())
    except ValueError as exc:
        raise ConfigError(f"环境变量 {name} 必须是数字，当前为：{raw!r}") from exc
    if value < minimum:
        raise ConfigError(f"环境变量 {name} 不能小于 {minimum}，当前为：{value}")
    return value


def normalize_provider(raw: str) -> str:
    normalized = str(raw).strip().lower()
    if normalized not in _PROVIDER_ALIASES:
        raise ConfigError(
            f"不支持的模型提供方：{raw!r}。可选：anthropic、openai-compatible、demo"
        )
    return _PROVIDER_ALIASES[normalized]


def limits_from_env(env: Mapping[str, str]) -> Limits:
    return Limits(
        chunk_threshold=_env_int(env, "MEETING_MINUTES_CHUNK_THRESHOLD", 4000, minimum=1),
        max_input_chars=_env_int(env, "MEETING_MINUTES_MAX_INPUT_CHARS", 60000, minimum=1),
        max_model_calls=_env_int(env, "MEETING_MINUTES_MAX_MODEL_CALLS", 16, minimum=1),
    )


def load_runtime_config(
    env: Mapping[str, str] | None = None,
    *,
    provider: str | None = None,
    model: str | None = None,
    base_url: str | None = None,
    api_key: str | None = None,
) -> RuntimeConfig:
    """Resolve runtime settings from explicit overrides and environment.

    Raises ConfigError for malformed numeric settings. Missing required fields
    are checked by validate_runtime_config() so callers can show a focused
    message.
    """

    env = os.environ if env is None else env
    raw_provider = provider if provider is not None and str(provider).strip() else env.get(
        "MEETING_MINUTES_PROVIDER", PROVIDER_ANTHROPIC
    )
    resolved_provider = normalize_provider(str(raw_provider))

    resolved_model = (model if model is not None else env.get("MEETING_MINUTES_MODEL", "")).strip()
    resolved_base = (
        base_url if base_url is not None else env.get("MEETING_MINUTES_BASE_URL", "")
    ).strip()
    if resolved_provider == PROVIDER_ANTHROPIC and not resolved_base:
        resolved_base = "https://api.anthropic.com"

    key_from_override = api_key.strip() if isinstance(api_key, str) and api_key.strip() else ""
    if key_from_override:
        resolved_key = key_from_override
    else:
        resolved_key = (env.get("MEETING_MINUTES_API_KEY") or "").strip()
        if not resolved_key:
            if resolved_provider == PROVIDER_ANTHROPIC:
                resolved_key = (env.get("ANTHROPIC_API_KEY") or "").strip()
            elif resolved_provider == PROVIDER_OPENAI:
                resolved_key = (env.get("OPENAI_API_KEY") or "").strip()

    limits = limits_from_env(env)
    return RuntimeConfig(
        provider=resolved_provider,
        model=resolved_model,
        base_url=resolved_base,
        api_key=resolved_key,
        timeout=_env_float(env, "MEETING_MINUTES_TIMEOUT", 60.0, minimum=1.0),
        max_retries=_env_int(env, "MEETING_MINUTES_MAX_RETRIES", 3, minimum=0),
        backoff_base=_env_float(env, "MEETING_MINUTES_BACKOFF_SECONDS", 1.0, minimum=0.0),
        limits=limits,
    )


def validate_runtime_config(config: RuntimeConfig) -> None:
    """Raise a focused ConfigError when required real-provider fields are missing."""

    if config.provider == PROVIDER_DEMO:
        return
    if config.provider == PROVIDER_ANTHROPIC:
        if not config.model:
            raise ConfigError(
                "未配置模型 ID：请设置环境变量 MEETING_MINUTES_MODEL，或在 GUI 的 API 设置中填写。"
            )
        if not config.api_key:
            raise ConfigError(
                "未配置 Anthropic API Key：请设置 ANTHROPIC_API_KEY（或 MEETING_MINUTES_API_KEY），"
                "或在 GUI 的 API 设置中临时填写。"
            )
        if not config.base_url.startswith(("http://", "https://")):
            raise ConfigError("Anthropic Base URL 必须以 http:// 或 https:// 开头。")
        return
    if config.provider == PROVIDER_OPENAI:
        if not config.model:
            raise ConfigError("未配置模型 ID：请填写 OpenAI 兼容端点的模型名。")
        if not config.base_url:
            raise ConfigError(
                "未配置 OpenAI 兼容端点的 Base URL：请设置 MEETING_MINUTES_BASE_URL，"
                "或在 GUI 的 API 设置中填写。"
            )
        if not config.base_url.startswith(("http://", "https://")):
            raise ConfigError("OpenAI 兼容端点的 Base URL 必须以 http:// 或 https:// 开头。")
        if not config.api_key:
            raise ConfigError(
                "未配置 OpenAI 兼容端点的 API Key：请设置 OPENAI_API_KEY（或 MEETING_MINUTES_API_KEY），"
                "或在 GUI 的 API 设置中临时填写。"
            )
        return
    raise ConfigError(f"不支持的模型提供方：{config.provider!r}")


def default_gui_settings_path(env: Mapping[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    appdata = env.get("APPDATA")
    base = Path(appdata) if appdata else (Path.home() / ".config")
    return base / "MeetingMinutes" / "settings.json"


def load_gui_settings(
    env: Mapping[str, str] | None = None, path: Path | None = None
) -> GuiSettings:
    """Load non-secret GUI settings; explicit environment values take priority."""

    env = os.environ if env is None else env
    settings_path = Path(path) if path is not None else default_gui_settings_path(env)
    saved: dict = {}
    try:
        if settings_path.exists():
            raw = json.loads(settings_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                saved = raw
    except (OSError, ValueError, TypeError):
        saved = {}

    raw_provider = env.get("MEETING_MINUTES_PROVIDER") or saved.get("provider") or PROVIDER_ANTHROPIC
    try:
        provider = normalize_provider(str(raw_provider))
    except ConfigError:
        provider = PROVIDER_ANTHROPIC
    if provider == PROVIDER_DEMO and not saved.get("provider") and env.get(
        "MEETING_MINUTES_PROVIDER"
    ):
        provider = PROVIDER_DEMO
    model = env.get("MEETING_MINUTES_MODEL")
    if model is None:
        model = str(saved.get("model") or "")
    base_url = env.get("MEETING_MINUTES_BASE_URL")
    if base_url is None:
        base_url = str(saved.get("base_url") or "")
    return GuiSettings(provider=provider, model=str(model or ""), base_url=str(base_url or ""))


def save_gui_settings(settings: GuiSettings, path: Path | None = None) -> Path:
    """Persist only provider/model/base_url. Never persist an API key."""

    settings_path = Path(path) if path is not None else default_gui_settings_path()
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": 1,
        "provider": normalize_provider(settings.provider),
        "model": settings.model.strip(),
        "base_url": settings.base_url.strip(),
    }
    settings_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return settings_path
