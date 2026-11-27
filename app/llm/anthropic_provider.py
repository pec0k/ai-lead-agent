"""Клиент Anthropic Messages API поверх httpx (без SDK, чтобы был виден сам протокол)."""

import logging

import httpx

from app.llm.base import LLMResponse, ToolCall

log = logging.getLogger(__name__)

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"


class LLMError(RuntimeError):
    pass


class AnthropicProvider:
    name = "anthropic"

    def __init__(
        self,
        api_key: str,
        model: str,
        client: httpx.Client | None = None,
        max_tokens: int = 1500,
    ):
        self._api_key = api_key
        self._model = model
        self._client = client or httpx.Client(timeout=httpx.Timeout(30.0))
        self._max_tokens = max_tokens

    def generate(self, system: str, messages: list[dict], tools: list[dict]) -> LLMResponse:
        payload = {
            "model": self._model,
            "max_tokens": self._max_tokens,
            "temperature": 0,
            "system": system,
            "messages": messages,
            "tools": tools,
            "tool_choice": {"type": "auto"},
        }
        headers = {
            "x-api-key": self._api_key,
            "anthropic-version": API_VERSION,
            "content-type": "application/json",
        }
        try:
            resp = self._client.post(API_URL, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as exc:
            # Ключ в сообщение не попадает: логируем только тип ошибки и статус.
            status = getattr(getattr(exc, "response", None), "status_code", None)
            raise LLMError(f"Anthropic API error: {type(exc).__name__} status={status}") from exc
        except ValueError as exc:
            raise LLMError("Anthropic API returned non-JSON") from exc

        content = data.get("content", [])
        text = "".join(b.get("text", "") for b in content if b.get("type") == "text")
        calls = [
            ToolCall(id=b["id"], name=b["name"], input=b.get("input") or {})
            for b in content
            if b.get("type") == "tool_use"
        ]
        return LLMResponse(text=text, tool_calls=calls, content=content)
