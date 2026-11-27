"""OpenAI-совместимый провайдер (POST {base_url}/chat/completions) с function calling.

Внутренний формат диалога - Anthropic-блоки (tool_use / tool_result); здесь он
переводится в формат OpenAI и обратно, поэтому агент не знает, с кем говорит.
Подходит для любого совместимого шлюза: base URL, модель и ключ берутся из окружения.
"""

import json
import logging

import httpx

from app.llm.base import LLMError, LLMResponse, ToolCall

log = logging.getLogger(__name__)


def to_openai_messages(system: str, messages: list[dict]) -> list[dict]:
    out: list[dict] = [{"role": "system", "content": system}]
    for m in messages:
        content = m["content"]
        if m["role"] == "user":
            if isinstance(content, str):
                out.append({"role": "user", "content": content})
                continue
            for block in content:
                if block.get("type") == "tool_result":
                    text = block["content"]
                    if block.get("is_error"):
                        text = "ERROR: " + text
                    out.append({"role": "tool", "tool_call_id": block["tool_use_id"], "content": text})
                else:
                    out.append({"role": "user", "content": block.get("text", "")})
        else:
            text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
            calls = [
                {
                    "id": b["id"],
                    "type": "function",
                    "function": {"name": b["name"], "arguments": json.dumps(b["input"], ensure_ascii=False)},
                }
                for b in content
                if b.get("type") == "tool_use"
            ]
            msg: dict = {"role": "assistant", "content": text or None}
            if calls:
                msg["tool_calls"] = calls
            out.append(msg)
    return out


def to_openai_tools(tools: list[dict]) -> list[dict]:
    return [
        {
            "type": "function",
            "function": {"name": t["name"], "description": t.get("description", ""), "parameters": t["input_schema"]},
        }
        for t in tools
    ]


class OpenAICompatProvider:
    name = "openai_compat"

    def __init__(
        self,
        api_key: str,
        base_url: str,
        model: str,
        client: httpx.Client | None = None,
        max_tokens: int = 1500,
    ):
        self._api_key = api_key
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._model = model
        self._client = client or httpx.Client(timeout=httpx.Timeout(60.0))
        self._max_tokens = max_tokens

    def generate(self, system: str, messages: list[dict], tools: list[dict]) -> LLMResponse:
        payload = {
            "model": self._model,
            "max_tokens": self._max_tokens,
            "temperature": 0,
            "messages": to_openai_messages(system, messages),
            "tools": to_openai_tools(tools),
            "tool_choice": "auto",
        }
        headers = {"Authorization": f"Bearer {self._api_key}", "content-type": "application/json"}
        try:
            resp = self._client.post(self._url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            msg = data["choices"][0]["message"]
        except httpx.HTTPError as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            raise LLMError(f"OpenAI-compat API error: {type(exc).__name__} status={status}") from exc
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMError("OpenAI-compat API returned unexpected payload") from exc

        text = msg.get("content") or ""
        calls: list[ToolCall] = []
        content: list[dict] = [{"type": "text", "text": text}] if text else []
        for i, tc in enumerate(msg.get("tool_calls") or []):
            fn = tc.get("function", {})
            raw = fn.get("arguments") or "{}"
            try:
                args = json.loads(raw)
                if not isinstance(args, dict):
                    raise ValueError
            except ValueError:
                # Невалидный JSON от модели: агент вернёт ошибку валидации и сделает ретрай.
                args = {"__invalid_json__": str(raw)[:200]}
            call = ToolCall(id=tc.get("id") or f"call_{i}", name=fn.get("name", ""), input=args)
            calls.append(call)
            content.append({"type": "tool_use", "id": call.id, "name": call.name, "input": call.input})
        return LLMResponse(text=text, tool_calls=calls, content=content)
