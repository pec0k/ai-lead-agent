from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class ToolCall:
    id: str
    name: str
    input: dict


@dataclass
class LLMResponse:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    # Содержимое ассистента в формате Anthropic (список блоков) - для истории диалога.
    content: list[dict] = field(default_factory=list)


class LLMError(RuntimeError):
    pass


class LLMProvider(Protocol):
    name: str

    def generate(self, system: str, messages: list[dict], tools: list[dict]) -> LLMResponse: ...
