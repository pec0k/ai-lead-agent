import json
import logging
from types import SimpleNamespace

import httpx
import pytest

from app.config import Settings
from app.llm import AnthropicProvider, MockProvider, make_provider
from app.llm.anthropic_provider import LLMError
from app.notifier import NullNotifier, TelegramNotifier, make_notifier


def test_make_provider_selection():
    assert isinstance(make_provider(Settings(anthropic_api_key="", llm_provider="auto")), MockProvider)
    assert isinstance(make_provider(Settings(anthropic_api_key="k", llm_provider="auto")), AnthropicProvider)
    assert isinstance(make_provider(Settings(anthropic_api_key="k", llm_provider="mock")), MockProvider)


def test_anthropic_request_and_response_parsing():
    seen = {}

    def handler(request: httpx.Request):
        seen["headers"] = request.headers
        seen["body"] = json.loads(request.content)
        return httpx.Response(200, json={"content": [
            {"type": "text", "text": "ок"},
            {"type": "tool_use", "id": "tu1", "name": "submit_lead_analysis", "input": {"score": 1}},
        ]})

    p = AnthropicProvider("secret-key", "m", client=httpx.Client(transport=httpx.MockTransport(handler)))
    resp = p.generate("sys", [{"role": "user", "content": "x"}], [{"name": "t"}])
    assert resp.text == "ок" and resp.tool_calls[0].name == "submit_lead_analysis"
    assert seen["headers"]["x-api-key"] == "secret-key" and seen["headers"]["anthropic-version"]
    assert seen["body"]["system"] == "sys" and seen["body"]["tools"] == [{"name": "t"}]


def test_anthropic_http_error_does_not_leak_key():
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500, json={})))
    p = AnthropicProvider("secret-key", "m", client=client)
    with pytest.raises(LLMError) as ei:
        p.generate("s", [], [])
    assert "secret-key" not in str(ei.value)


def _lead(**kw):
    base = dict(id=3, score=90, needs_review=False, category="new_project", name="A", contact="a@b.c",
                need="нужен бот", review_reason=None)
    return SimpleNamespace(**{**base, **kw})


def test_telegram_sends_for_hot_lead_and_skips_cold():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    n = TelegramNotifier("TOKEN", "42", 60, client=httpx.Client(transport=httpx.MockTransport(handler)))
    n.notify(_lead())
    n.notify(_lead(score=10))
    assert len(sent) == 1 and sent[0]["chat_id"] == "42" and "#3" in sent[0]["text"]


def test_telegram_failure_is_swallowed_and_token_not_logged(caplog):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(401)))
    n = TelegramNotifier("TOKEN123", "42", 60, client=client)
    with caplog.at_level(logging.WARNING):
        n.notify(_lead())
    assert "TOKEN123" not in caplog.text


def test_make_notifier_optional():
    assert isinstance(make_notifier(Settings(telegram_bot_token="", telegram_chat_id="")), NullNotifier)
    assert isinstance(make_notifier(Settings(telegram_bot_token="t", telegram_chat_id="1")), TelegramNotifier)
