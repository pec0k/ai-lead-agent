import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.llm import MockProvider
from app.main import create_app


class RecordingNotifier:
    def __init__(self):
        self.sent = []

    def notify(self, lead):
        self.sent.append(lead.id)


@pytest.fixture
def settings(tmp_path):
    return Settings(
        database_url=f"sqlite:///{tmp_path}/test.db",
        anthropic_api_key="",
        llm_provider="mock",
        telegram_bot_token="",
        telegram_chat_id="",
    )


@pytest.fixture
def notifier():
    return RecordingNotifier()


@pytest.fixture
def client(settings, notifier):
    app = create_app(settings=settings, provider=MockProvider(), notifier=notifier)
    with TestClient(app) as c:
        yield c


GOOD = (
    "Здравствуйте, меня зовут Иван Петров. Нужен Telegram-бот для записи клиентов, "
    "бюджет 80 000 руб, срок 3 недели. Почта ivan@example.com"
)
