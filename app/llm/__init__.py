from app.config import Settings
from app.llm.anthropic_provider import AnthropicProvider
from app.llm.base import LLMError, LLMProvider, LLMResponse, ToolCall
from app.llm.mock import MockProvider
from app.llm.openai_compat import OpenAICompatProvider


def make_provider(settings: Settings) -> LLMProvider:
    kind = settings.resolved_provider
    if kind == "anthropic":
        if not settings.anthropic_api_key:
            raise RuntimeError("LLM_PROVIDER=anthropic требует ANTHROPIC_API_KEY")
        return AnthropicProvider(settings.anthropic_api_key, settings.anthropic_model)
    if kind == "openai_compat":
        if not (settings.ai_compat_api_key and settings.ai_compat_base_url):
            raise RuntimeError("LLM_PROVIDER=openai_compat требует AI_COMPAT_API_KEY и AI_COMPAT_BASE_URL")
        return OpenAICompatProvider(settings.ai_compat_api_key, settings.ai_compat_base_url, settings.ai_compat_model)
    return MockProvider()


__all__ = [
    "AnthropicProvider",
    "LLMError",
    "LLMProvider",
    "LLMResponse",
    "MockProvider",
    "OpenAICompatProvider",
    "ToolCall",
    "make_provider",
]
