"""Настройки из переменных окружения (без внешних библиотек)."""

import os
from dataclasses import dataclass, field


def _env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: _env("DATABASE_URL", "sqlite:///./leads.db"))
    anthropic_api_key: str = field(default_factory=lambda: _env("ANTHROPIC_API_KEY"))
    anthropic_model: str = field(default_factory=lambda: _env("ANTHROPIC_MODEL", "claude-haiku-4-5"))
    # auto | mock | anthropic | openai_compat. "auto": Anthropic при наличии ключа,
    # затем openai_compat (ключ + base url), иначе mock.
    llm_provider: str = field(default_factory=lambda: _env("LLM_PROVIDER", "auto").lower())
    ai_compat_api_key: str = field(default_factory=lambda: _env("AI_COMPAT_API_KEY"))
    ai_compat_base_url: str = field(default_factory=lambda: _env("AI_COMPAT_BASE_URL"))
    ai_compat_model: str = field(default_factory=lambda: _env("AI_COMPAT_MODEL", "claude-haiku-4-5"))
    # Вход по ключу: если API_KEY пуст, аутентификация выключена (режим демо).
    api_key: str = field(default_factory=lambda: _env("API_KEY"))
    rate_limit_per_minute: int = field(default_factory=lambda: int(_env("RATE_LIMIT_PER_MINUTE", "30")))
    recover_pending: bool = field(default_factory=lambda: _env("RECOVER_PENDING", "1") != "0")
    max_llm_attempts: int = field(default_factory=lambda: int(_env("MAX_LLM_ATTEMPTS", "3")))
    max_input_chars: int = field(default_factory=lambda: int(_env("MAX_INPUT_CHARS", "6000")))
    telegram_bot_token: str = field(default_factory=lambda: _env("TELEGRAM_BOT_TOKEN"))
    telegram_chat_id: str = field(default_factory=lambda: _env("TELEGRAM_CHAT_ID"))
    notify_min_score: int = field(default_factory=lambda: int(_env("NOTIFY_MIN_SCORE", "60")))

    @property
    def resolved_provider(self) -> str:
        if self.llm_provider in ("mock", "anthropic", "openai_compat"):
            return self.llm_provider
        if self.anthropic_api_key:
            return "anthropic"
        if self.ai_compat_api_key and self.ai_compat_base_url:
            return "openai_compat"
        return "mock"
