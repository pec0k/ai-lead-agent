import logging
from typing import Protocol

import httpx

from app.config import Settings

log = logging.getLogger(__name__)


class Notifier(Protocol):
    def notify(self, lead) -> None: ...


class NullNotifier:
    def notify(self, lead) -> None:
        return None


class TelegramNotifier:
    def __init__(self, token: str, chat_id: str, min_score: int, client: httpx.Client | None = None):
        self._token = token
        self._chat_id = chat_id
        self._min_score = min_score
        self._client = client or httpx.Client(timeout=httpx.Timeout(5.0))

    def should_notify(self, lead) -> bool:
        return bool(lead.needs_review) or lead.score >= self._min_score

    def format(self, lead) -> str:
        flag = "ТРЕБУЕТ ПРОВЕРКИ" if lead.needs_review else "Новый лид"
        # Данные заявки приходят снаружи: обрезаем и шлём как простой текст (без parse_mode).
        return (
            f"{flag} #{lead.id}\n"
            f"Оценка: {lead.score}/100, категория: {lead.category}\n"
            f"Имя: {lead.name or '-'}; контакт: {lead.contact or '-'}\n"
            f"Потребность: {(lead.need or '')[:200]}"
            + (f"\nПричина проверки: {lead.review_reason}" if lead.review_reason else "")
        )

    def notify(self, lead) -> None:
        if not self.should_notify(lead):
            return
        url = f"https://api.telegram.org/bot{self._token}/sendMessage"
        try:
            r = self._client.post(url, json={"chat_id": self._chat_id, "text": self.format(lead)})
            r.raise_for_status()
        except httpx.HTTPError as exc:
            # URL содержит токен, поэтому логируем только тип ошибки.
            log.warning("Telegram: не удалось отправить уведомление (%s)", type(exc).__name__)


def make_notifier(settings: Settings) -> Notifier:
    if settings.telegram_bot_token and settings.telegram_chat_id:
        return TelegramNotifier(settings.telegram_bot_token, settings.telegram_chat_id, settings.notify_min_score)
    return NullNotifier()
