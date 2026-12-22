"""Zero-SDK model adapters: Anthropic Messages, OpenAI-compatible Chat, demo."""

from __future__ import annotations

import json
import os
import socket
import time
import urllib.error
import urllib.request
from typing import Callable, Protocol

from .config import (
    PROVIDER_ANTHROPIC,
    PROVIDER_DEMO,
    PROVIDER_OPENAI,
    RuntimeConfig,
    validate_runtime_config,
)
from .errors import PermanentProviderError, ProviderError, TransientProviderError

ANTHROPIC_VERSION = "2023-06-01"


class ModelProvider(Protocol):
    kind: str

    def complete(self, *, system: str, user: str) -> str: ...


def _clip_detail(detail: str, secrets: list[str] | None = None, limit: int = 300) -> str:
    detail = " ".join(str(detail).split())
    for secret in secrets or []:
        if secret:
            detail = detail.replace(secret, "***")
    if len(detail) > limit:
        detail = detail[:limit] + "…"
    return detail


def _extract_http_detail(exc: urllib.error.HTTPError) -> str:
    try:
        raw = exc.read()
    except Exception:
        return ""
    if not raw:
        return ""
    text = raw.decode("utf-8", errors="replace").strip()
    try:
        payload = json.loads(text)
        if isinstance(payload, dict):
            err = payload.get("error")
            if isinstance(err, dict) and err.get("message"):
                return str(err["message"])
            if isinstance(err, str) and err:
                return err
            if payload.get("message"):
                return str(payload["message"])
    except ValueError:
        pass
    return text


def _urlopen_response(
    url: str, payload: dict, headers: dict[str, str], timeout: float, secrets: list[str]
):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        detail = _clip_detail(_extract_http_detail(exc), secrets)
        suffix = f"：{detail}" if detail else ""
        detail_lower = detail.lower()
        if exc.code == 502 and (
            "upstream access forbidden" in detail_lower
            or "contact administrator" in detail_lower
        ):
            # Some gateways wrap an upstream ACCOUNT/MODEL permission failure in
            # a generic 502. Retrying the same request will not help, and the
            # user's API key is not the problem (it already passed gateway auth).
            raise PermanentProviderError(
                f"模型网关的上游访问被拒绝（HTTP 502：{detail}）。"
                "你的 API Key 已通过网关鉴权，但网关用于此模型的上游账号无权访问。"
                "请换用网关控制台中显示可用的其他模型，或联系网关管理员检查该模型/分组的权限。"
            ) from exc
        if exc.code == 429 or 500 <= exc.code <= 599:
            raise TransientProviderError(f"模型服务暂时不可用（HTTP {exc.code}）{suffix}") from exc
        if exc.code in (401, 403):
            raise PermanentProviderError(
                f"模型 API 鉴权失败（HTTP {exc.code}），请检查 API Key 与权限{suffix}"
            ) from exc
        raise PermanentProviderError(f"模型 API 请求失败（HTTP {exc.code}）{suffix}") from exc
    except (TimeoutError, socket.timeout) as exc:
        raise TransientProviderError(f"模型 API 请求超时（{timeout:g} 秒）") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise TransientProviderError(f"模型 API 请求超时（{timeout:g} 秒）") from exc
        reason = _clip_detail(str(exc.reason), secrets)
        raise PermanentProviderError(f"无法连接模型 API：{reason}") from exc
    except OSError as exc:
        raise PermanentProviderError(
            f"模型 API 连接异常：{_clip_detail(str(exc), secrets)}"
        ) from exc
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise PermanentProviderError("模型服务返回的响应不是合法 JSON。") from exc


class AnthropicProvider:
    kind = PROVIDER_ANTHROPIC

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str = "https://api.anthropic.com",
        timeout: float = 60.0,
        max_tokens: int = 4096,
    ) -> None:
        self._api_key = api_key
        self.model = model
        self.base_url = base_url
        self.timeout = timeout
        self.max_tokens = max_tokens

    def __repr__(self) -> str:
        return f"AnthropicProvider(model={self.model!r}, base_url={self.base_url!r})"

    def _endpoint(self) -> str:
        base = self.base_url.rstrip("/")
        if base.endswith("/v1/messages"):
            return base
        if base.endswith("/v1"):
            return base + "/messages"
        return base + "/v1/messages"

    def complete(self, *, system: str, user: str) -> str:
        url = self._endpoint()
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "content-type": "application/json",
            "accept": "application/json",
        }
        payload = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "temperature": 0,
            "system": system,
            "messages": [{"role": "user", "content": user}],
        }
        data = _urlopen_response(url, payload, headers, self.timeout, [self._api_key])
        if not isinstance(data, dict):
            raise PermanentProviderError("Anthropic 返回了意外的响应结构。")
        if data.get("stop_reason") == "max_tokens":
            raise PermanentProviderError(
                f"模型输出达到 token 上限（max_tokens={self.max_tokens}），可能被截断。"
            )
        blocks = data.get("content")
        if not isinstance(blocks, list):
            raise PermanentProviderError("Anthropic 响应缺少 content。")
        parts = [
            str(b.get("text", ""))
            for b in blocks
            if isinstance(b, dict) and b.get("type") == "text"
        ]
        text = "".join(parts).strip()
        if not text:
            raise PermanentProviderError("Anthropic 返回了空文本响应。")
        return text


class OpenAICompatibleProvider:
    kind = PROVIDER_OPENAI

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        base_url: str,
        timeout: float = 60.0,
        max_tokens: int | None = None,
    ) -> None:
        self._api_key = api_key
        self.model = model
        self.base_url = base_url
        self.timeout = timeout
        self.max_tokens = max_tokens

    def __repr__(self) -> str:
        return f"OpenAICompatibleProvider(model={self.model!r}, base_url={self.base_url!r})"

    def _endpoint(self) -> str:
        base = self.base_url.rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        # OpenAI-compatible clients conventionally use a base URL ending in
        # /v1. If the user only pasted the origin (e.g. https://api.example.com),
        # fill in the standard prefix rather than posting to the website root.
        from urllib.parse import urlsplit

        path = urlsplit(base).path
        if path in ("", "/"):
            base = base + "/v1"
        return base + "/chat/completions"

    def complete(self, *, system: str, user: str) -> str:
        url = self._endpoint()
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "content-type": "application/json",
            "accept": "application/json",
        }
        payload: dict = {
            "model": self.model,
            "stream": False,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        # Deliberately do NOT send "temperature" or "max_tokens": GPT-6 reasoning
        # models only accept their default temperature and reject max_tokens.
        # Gateway/proxy providers may surface that upstream rejection as a
        # generic 502 "Upstream service temporarily unavailable".
        if self.max_tokens is not None:
            payload["max_tokens"] = self.max_tokens
        data = _urlopen_response(url, payload, headers, self.timeout, [self._api_key])
        if not isinstance(data, dict):
            raise PermanentProviderError("OpenAI 兼容端点返回了意外的响应结构。")
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise PermanentProviderError("OpenAI 兼容响应缺少 choices。")
        choice = choices[0] if isinstance(choices[0], dict) else {}
        if choice.get("finish_reason") == "length":
            raise PermanentProviderError("模型输出因长度限制被截断（finish_reason=length）。")
        message = choice.get("message") if isinstance(choice.get("message"), dict) else {}
        content = message.get("content")
        if isinstance(content, list):
            content = "".join(
                str(part.get("text", ""))
                for part in content
                if isinstance(part, dict) and part.get("type") == "text"
            )
        text = str(content or "").strip()
        if not text:
            raise PermanentProviderError("OpenAI 兼容端点返回了空文本响应。")
        return text


class DemoProvider:
    """Returns the bundled, pre-written response for the bundled sample only."""

    kind = PROVIDER_DEMO
    is_demo = True

    def complete(self, *, system: str, user: str) -> str:
        from .demo_data import load_demo_response_text

        return load_demo_response_text()


class RetryingProvider:
    """Retries ONLY TransientProviderError with 1x/2x/4x style backoff."""

    def __init__(
        self,
        inner: ModelProvider,
        *,
        max_retries: int = 3,
        backoff_base: float = 1.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.inner = inner
        self.max_retries = max(0, int(max_retries))
        self.backoff_base = max(0.0, float(backoff_base))
        self._sleep = sleep
        self.sleeps: list[float] = []

    @property
    def kind(self) -> str:
        return self.inner.kind

    def complete(self, *, system: str, user: str) -> str:
        last: TransientProviderError | None = None
        for attempt in range(self.max_retries + 1):
            try:
                return self.inner.complete(system=system, user=user)
            except TransientProviderError as exc:
                last = exc
                if attempt >= self.max_retries:
                    break
                delay = self.backoff_base * (2 ** attempt)
                self.sleeps.append(delay)
                self._sleep(delay)
        raise TransientProviderError(
            f"{last}；已重试 {self.max_retries} 次仍失败"
        ) from last


def build_provider(config: RuntimeConfig) -> ModelProvider:
    """Validate config and return a provider (real ones wrapped for retries)."""

    validate_runtime_config(config)
    if config.provider == PROVIDER_DEMO:
        return DemoProvider()
    if config.provider == PROVIDER_ANTHROPIC:
        inner: ModelProvider = AnthropicProvider(
            api_key=config.api_key,
            model=config.model,
            base_url=config.base_url or "https://api.anthropic.com",
            timeout=config.timeout,
        )
    elif config.provider == PROVIDER_OPENAI:
        inner = OpenAICompatibleProvider(
            api_key=config.api_key,
            model=config.model,
            base_url=config.base_url,
            timeout=config.timeout,
        )
    else:  # validate_runtime_config already guards this
        raise ProviderError(f"不支持的模型提供方：{config.provider}")
    return RetryingProvider(
        inner, max_retries=config.max_retries, backoff_base=config.backoff_base
    )
