import json

import httpx
import pytest

from app.agent import LeadAgent
from app.config import Settings
from app.llm import OpenAICompatProvider, make_provider
from app.llm.base import LLMError
from app.llm.mock import MockProvider, analyze_text
from app.llm.openai_compat import to_openai_messages, to_openai_tools
from tests.conftest import GOOD


def _provider(handler):
    return OpenAICompatProvider("KEY", "https://gw.example/v1/", "m1", client=httpx.Client(transport=httpx.MockTransport(handler)))


def _tool_resp(name, args, call_id="c1"):
    return httpx.Response(200, json={"choices": [{"message": {"content": None, "tool_calls": [
        {"id": call_id, "type": "function", "function": {"name": name, "arguments": args}}]}}]})


def test_request_format_and_url():
    seen = {}

    def handler(request):
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["authorization"]
        seen["body"] = json.loads(request.content)
        return _tool_resp("submit_lead_analysis", json.dumps({"score": 1}))

    p = _provider(handler)
    resp = p.generate("sys", [{"role": "user", "content": "hi"}], [{"name": "t", "description": "d", "input_schema": {"type": "object"}}])
    assert seen["url"] == "https://gw.example/v1/chat/completions"
    assert seen["auth"] == "Bearer KEY"
    b = seen["body"]
    assert b["model"] == "m1" and b["messages"][0] == {"role": "system", "content": "sys"}
    assert b["tools"][0]["function"]["parameters"] == {"type": "object"}
    assert resp.tool_calls[0].input == {"score": 1} and resp.content[0]["type"] == "tool_use"


def test_invalid_json_arguments_become_marker_for_retry():
    p = _provider(lambda r: _tool_resp("submit_lead_analysis", "{not json"))
    resp = p.generate("s", [], [])
    assert "__invalid_json__" in resp.tool_calls[0].input


def test_http_and_payload_errors_raise_llmerror_without_key():
    with pytest.raises(LLMError) as e1:
        _provider(lambda r: httpx.Response(429)).generate("s", [], [])
    with pytest.raises(LLMError):
        _provider(lambda r: httpx.Response(200, json={"oops": 1})).generate("s", [], [])
    assert "KEY" not in str(e1.value)


def test_message_conversion_roundtrip():
    msgs = [
        {"role": "user", "content": "data"},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "a1", "name": "lookup_existing_lead", "input": {"contact": "x"}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "a1", "content": "bad", "is_error": True}]},
    ]
    out = to_openai_messages("S", msgs)
    assert [m["role"] for m in out] == ["system", "user", "assistant", "tool"]
    assert out[2]["tool_calls"][0]["function"]["arguments"] == '{"contact": "x"}'
    assert out[3]["tool_call_id"] == "a1" and out[3]["content"].startswith("ERROR")
    assert to_openai_tools([{"name": "n", "input_schema": {}}])[0]["type"] == "function"


def test_agent_full_loop_over_openai_compat_with_retry():
    """Шлюз сначала шлёт мусорный JSON, потом валидный разбор: агент должен сделать ретрай."""
    good = analyze_text(GOOD)
    answers = iter([("submit_lead_analysis", "{bad"), ("submit_lead_analysis", json.dumps(good))])
    bodies = []

    def handler(request):
        bodies.append(json.loads(request.content))
        return _tool_resp(*next(answers))

    r = LeadAgent(_provider(handler), Settings(llm_provider="openai_compat")).process(GOOD)
    assert r.attempts == 1 and r.analysis.score == good["score"]
    assert bodies[1]["messages"][-1]["role"] == "tool" and "ERROR" in bodies[1]["messages"][-1]["content"]


def test_make_provider_openai_compat_selection():
    s = Settings(llm_provider="openai_compat", ai_compat_api_key="k", ai_compat_base_url="https://x/v1", anthropic_api_key="")
    assert isinstance(make_provider(s), OpenAICompatProvider)
    auto = Settings(llm_provider="auto", ai_compat_api_key="k", ai_compat_base_url="https://x/v1", anthropic_api_key="")
    assert auto.resolved_provider == "openai_compat"
    assert isinstance(make_provider(Settings(llm_provider="auto", anthropic_api_key="", ai_compat_api_key="")), MockProvider)
    with pytest.raises(RuntimeError):
        make_provider(Settings(llm_provider="openai_compat", ai_compat_api_key="", ai_compat_base_url=""))
