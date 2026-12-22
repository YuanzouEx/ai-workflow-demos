from __future__ import annotations

import io
import json
import sys
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from meeting_minutes.config import PROVIDER_OPENAI, RuntimeConfig
from meeting_minutes.errors import (
    ConfigError,
    PermanentProviderError,
    TransientProviderError,
)
from meeting_minutes.providers import (
    AnthropicProvider,
    DemoProvider,
    OpenAICompatibleProvider,
    RetryingProvider,
    build_provider,
)

URLOPEN = "meeting_minutes.providers.urllib.request.urlopen"


class FakeResponse:
    def __init__(self, payload):
        self._raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def read(self):
        return self._raw

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def fake_urlopen(captured, payload):
    def _fake(req, timeout=None):
        captured.append(
            {
                "url": req.full_url,
                "headers": {k.lower(): v for k, v in req.header_items()},
                "payload": json.loads(req.data.decode("utf-8")),
                "timeout": timeout,
            }
        )
        return FakeResponse(payload)

    return _fake


def http_error(code, message="boom"):
    body = json.dumps({"error": {"message": message}}).encode("utf-8")
    return urllib.error.HTTPError("https://example.test", code, "err", {}, io.BytesIO(body))


class ProviderTests(unittest.TestCase):
    def test_anthropic_request_shape_and_response(self):
        captured = []
        payload = {"content": [{"type": "text", "text": " 结果 "}], "stop_reason": "end_turn"}
        provider = AnthropicProvider(
            api_key="sk-ant-secret", model="claude-test", timeout=12, max_tokens=1234
        )
        with mock.patch(URLOPEN, fake_urlopen(captured, payload)):
            text = provider.complete(system="系统提示", user="用户提示")
        self.assertEqual(text, "结果")
        call = captured[0]
        self.assertEqual(call["url"], "https://api.anthropic.com/v1/messages")
        self.assertEqual(call["timeout"], 12)
        self.assertEqual(call["headers"]["x-api-key"], "sk-ant-secret")
        self.assertEqual(call["headers"]["anthropic-version"], "2023-06-01")
        self.assertIn("application/json", call["headers"]["content-type"])
        self.assertEqual(call["payload"]["model"], "claude-test")
        self.assertEqual(call["payload"]["max_tokens"], 1234)
        self.assertEqual(call["payload"]["temperature"], 0)
        self.assertEqual(call["payload"]["system"], "系统提示")
        self.assertEqual(call["payload"]["messages"], [{"role": "user", "content": "用户提示"}])
        self.assertNotIn("sk-ant-secret", repr(provider))

    def test_anthropic_endpoint_normalisation(self):
        for base, expected in [
            ("https://proxy.test", "https://proxy.test/v1/messages"),
            ("https://proxy.test/v1", "https://proxy.test/v1/messages"),
            ("https://proxy.test/v1/messages", "https://proxy.test/v1/messages"),
            ("https://proxy.test/v1/", "https://proxy.test/v1/messages"),
        ]:
            with self.subTest(base=base):
                p = AnthropicProvider(api_key="k", model="m", base_url=base)
                self.assertEqual(p._endpoint(), expected)

    def test_anthropic_max_tokens_is_not_silently_accepted(self):
        payload = {"content": [{"type": "text", "text": "{cut"}], "stop_reason": "max_tokens"}
        provider = AnthropicProvider(api_key="k", model="m")
        with mock.patch(URLOPEN, fake_urlopen([], payload)):
            with self.assertRaises(PermanentProviderError):
                provider.complete(system="s", user="u")

    def test_openai_request_shape_and_response(self):
        captured = []
        payload = {
            "choices": [{"message": {"content": "JSON here"}, "finish_reason": "stop"}]
        }
        provider = OpenAICompatibleProvider(
            api_key="sk-openai-secret",
            model="some-model",
            base_url="https://endpoint.test/v1",
            timeout=9,
        )
        with mock.patch(URLOPEN, fake_urlopen(captured, payload)):
            text = provider.complete(system="系统", user="用户")
        self.assertEqual(text, "JSON here")
        call = captured[0]
        self.assertEqual(call["url"], "https://endpoint.test/v1/chat/completions")
        self.assertEqual(call["headers"]["authorization"], "Bearer sk-openai-secret")
        self.assertEqual(call["payload"]["model"], "some-model")
        self.assertEqual(call["payload"]["stream"], False)
        # GPT-6 reasoning models reject a custom temperature; the adapter must
        # not force temperature=0 (a gateway may surface that as a generic 502).
        self.assertNotIn("temperature", call["payload"])
        self.assertEqual(
            call["payload"]["messages"],
            [{"role": "system", "content": "系统"}, {"role": "user", "content": "用户"}],
        )
        self.assertNotIn("max_tokens", call["payload"])
        self.assertNotIn("sk-openai-secret", repr(provider))

    def test_openai_bare_origin_gets_v1_prefix(self):
        captured = []
        payload = {"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]}
        provider = OpenAICompatibleProvider(
            api_key="k", model="gpt-6.1-sol", base_url="https://api.example.test"
        )
        with mock.patch(URLOPEN, fake_urlopen(captured, payload)):
            provider.complete(system="s", user="u")
        self.assertEqual(
            captured[0]["url"], "https://api.example.test/v1/chat/completions"
        )
        self.assertNotIn("temperature", captured[0]["payload"])
        for base, expected in [
            ("https://api.example.test/", "https://api.example.test/v1/chat/completions"),
            ("https://api.example.test/v1", "https://api.example.test/v1/chat/completions"),
            (
                "https://api.example.test/v1/chat/completions",
                "https://api.example.test/v1/chat/completions",
            ),
            ("https://api.example.test/custom", "https://api.example.test/custom/chat/completions"),
        ]:
            with self.subTest(base=base):
                p = OpenAICompatibleProvider(api_key="k", model="m", base_url=base)
                self.assertEqual(p._endpoint(), expected)

    def test_openai_full_chat_endpoint_and_content_list(self):
        captured = []
        payload = {
            "choices": [
                {"message": {"content": [{"type": "text", "text": "A"}, {"type": "text", "text": "B"}]}}
            ]
        }
        provider = OpenAICompatibleProvider(
            api_key="k",
            model="m",
            base_url="https://endpoint.test/v1/chat/completions",
            max_tokens=50,
        )
        with mock.patch(URLOPEN, fake_urlopen(captured, payload)):
            self.assertEqual(provider.complete(system="s", user="u"), "AB")
        self.assertEqual(captured[0]["url"], "https://endpoint.test/v1/chat/completions")
        self.assertEqual(captured[0]["payload"]["max_tokens"], 50)

    def test_openai_length_finish_is_permanent_failure(self):
        payload = {
            "choices": [{"message": {"content": "cut"}, "finish_reason": "length"}]
        }
        provider = OpenAICompatibleProvider(api_key="k", model="m", base_url="https://x/v1")
        with mock.patch(URLOPEN, fake_urlopen([], payload)):
            with self.assertRaises(PermanentProviderError):
                provider.complete(system="s", user="u")

    def test_http_error_classification(self):
        provider = OpenAICompatibleProvider(api_key="k", model="m", base_url="https://x/v1")
        for code in (429, 500, 503):
            with self.subTest(code=code):
                with mock.patch(URLOPEN, side_effect=http_error(code, "try later")):
                    with self.assertRaises(TransientProviderError):
                        provider.complete(system="s", user="u")
        for code in (400, 401, 403, 404):
            with self.subTest(code=code):
                with mock.patch(URLOPEN, side_effect=http_error(code, "denied")):
                    with self.assertRaises(PermanentProviderError):
                        provider.complete(system="s", user="u")
        with mock.patch(URLOPEN, side_effect=http_error(401, "bad key sk-openai-secret")):
            with self.assertRaises(PermanentProviderError) as ctx:
                provider.complete(system="s", user="u")
        self.assertNotIn("sk-openai-secret", str(ctx.exception))

    def test_upstream_access_forbidden_502_is_permanent_and_explained(self):
        provider = OpenAICompatibleProvider(api_key="k", model="m", base_url="https://x/v1")
        err = http_error(502, "Upstream access forbidden, please contact administrator")
        with mock.patch(URLOPEN, side_effect=err):
            with self.assertRaises(PermanentProviderError) as ctx:
                provider.complete(system="s", user="u")
        message = str(ctx.exception)
        self.assertIn("上游访问被拒绝", message)
        self.assertIn("API Key 已通过网关鉴权", message)
        self.assertIn("其他模型", message)
        self.assertIn("管理员", message)
        # A permanent classification means the retry wrapper must not retry it.
        attempts = []

        def _always_forbidden(_req, timeout=None):
            attempts.append(timeout)
            raise http_error(502, "Upstream access forbidden, please contact administrator")

        retry = RetryingProvider(
            OpenAICompatibleProvider(api_key="k", model="m", base_url="https://x/v1"),
            max_retries=3,
            sleep=lambda _: None,
        )
        with mock.patch(URLOPEN, side_effect=_always_forbidden):
            with self.assertRaises(PermanentProviderError):
                retry.complete(system="s", user="u")
        self.assertEqual(len(attempts), 1)

    def test_timeout_is_transient_and_network_error_permanent(self):
        provider = AnthropicProvider(api_key="k", model="m", timeout=2)
        with mock.patch(URLOPEN, side_effect=TimeoutError("timed out")):
            with self.assertRaises(TransientProviderError):
                provider.complete(system="s", user="u")
        with mock.patch(URLOPEN, side_effect=urllib.error.URLError(TimeoutError("slow"))):
            with self.assertRaises(TransientProviderError):
                provider.complete(system="s", user="u")
        with mock.patch(URLOPEN, side_effect=urllib.error.URLError("dns failed")):
            with self.assertRaises(PermanentProviderError):
                provider.complete(system="s", user="u")

    def test_non_json_or_empty_response_is_permanent(self):
        provider = AnthropicProvider(api_key="k", model="m")

        class Raw:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b"<html>oops</html>"

        with mock.patch(URLOPEN, return_value=Raw()):
            with self.assertRaises(PermanentProviderError):
                provider.complete(system="s", user="u")
        with mock.patch(URLOPEN, fake_urlopen([], {"content": []})):
            with self.assertRaises(PermanentProviderError):
                provider.complete(system="s", user="u")


class RetryTests(unittest.TestCase):
    def test_retries_only_transient_then_succeeds(self):
        from tests.helpers import ScriptedProvider

        inner = ScriptedProvider(
            [TransientProviderError("429"), TransientProviderError("503"), "ok"]
        )
        sleeps = []
        provider = RetryingProvider(inner, max_retries=3, backoff_base=1.0, sleep=sleeps.append)
        self.assertEqual(provider.complete(system="s", user="u"), "ok")
        self.assertEqual(sleeps, [1.0, 2.0])
        self.assertEqual(len(inner.calls), 3)

    def test_exhaustion_after_three_extra_retries(self):
        from tests.helpers import ScriptedProvider

        inner = ScriptedProvider([TransientProviderError("down")] * 4)
        sleeps = []
        provider = RetryingProvider(inner, max_retries=3, backoff_base=1.0, sleep=sleeps.append)
        with self.assertRaises(TransientProviderError) as ctx:
            provider.complete(system="s", user="u")
        self.assertEqual(sleeps, [1.0, 2.0, 4.0])
        self.assertEqual(len(inner.calls), 4)
        self.assertIn("已重试 3 次", str(ctx.exception))

    def test_permanent_error_is_not_retried(self):
        from tests.helpers import ScriptedProvider

        inner = ScriptedProvider([PermanentProviderError("401"), "never"])
        sleeps = []
        provider = RetryingProvider(inner, max_retries=3, sleep=sleeps.append)
        with self.assertRaises(PermanentProviderError):
            provider.complete(system="s", user="u")
        self.assertEqual(sleeps, [])
        self.assertEqual(len(inner.calls), 1)

    def test_zero_retries_means_single_attempt(self):
        from tests.helpers import ScriptedProvider

        inner = ScriptedProvider([TransientProviderError("down")])
        sleeps = []
        provider = RetryingProvider(inner, max_retries=0, sleep=sleeps.append)
        with self.assertRaises(TransientProviderError):
            provider.complete(system="s", user="u")
        self.assertEqual(sleeps, [])
        self.assertEqual(len(inner.calls), 1)

    def test_build_provider_paths(self):
        demo = build_provider(RuntimeConfig(provider="demo"))
        self.assertIsInstance(demo, DemoProvider)
        anthro = build_provider(
            RuntimeConfig(
                provider="anthropic",
                model="m",
                api_key="k",
                base_url="https://api.anthropic.com",
            )
        )
        self.assertIsInstance(anthro, RetryingProvider)
        self.assertIsInstance(anthro.inner, AnthropicProvider)
        oai = build_provider(
            RuntimeConfig(
                provider=PROVIDER_OPENAI,
                model="m",
                api_key="k",
                base_url="https://x/v1",
            )
        )
        self.assertIsInstance(oai.inner, OpenAICompatibleProvider)
        with self.assertRaises(ConfigError):
            build_provider(RuntimeConfig())


if __name__ == "__main__":
    unittest.main()
