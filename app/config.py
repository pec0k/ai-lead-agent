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
    # "auto": Anthropic, если есть ключ, иначе mock. Можно принудительно "mock".
    llm_provider: str = field(default_factory=lambda: _env("LLM_PROVIDER", "auto").lower())
    max_llm_attempts: int = field(default_factory=lambda: int(_env("MAX_LLM_ATTEMPTS", "3")))
    max_input_chars: int = field(default_factory=lambda: int(_env("MAX_INPUT_CHARS", "6000")))
    telegram_bot_token: str = field(default_factory=lambda: _env("TELEGRAM_BOT_TOKEN"))
    telegram_chat_id: str = field(default_factory=lambda: _env("TELEGRAM_CHAT_ID"))
    notify_min_score: int = field(default_factory=lambda: int(_env("NOTIFY_MIN_SCORE", "60")))

    @property
    def use_anthropic(self) -> bool:
        return self.llm_provider != "mock" and bool(self.anthropic_api_key)
