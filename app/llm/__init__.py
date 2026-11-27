from app.config import Settings
from app.llm.anthropic_provider import AnthropicProvider
from app.llm.base import LLMProvider, LLMResponse, ToolCall
from app.llm.mock import MockProvider


def make_provider(settings: Settings) -> LLMProvider:
    if settings.use_anthropic:
        return AnthropicProvider(settings.anthropic_api_key, settings.anthropic_model)
    return MockProvider()


__all__ = ["LLMProvider", "LLMResponse", "ToolCall", "MockProvider", "AnthropicProvider", "make_provider"]
