import os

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


def _reset_external_db(url: str) -> None:
    """Для TEST_DATABASE_URL (например, PostgreSQL в docker compose): чистая схема перед тестом."""
    from sqlalchemy import text

    from app.db import make_engine

    engine = make_engine(url)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS leads"))
        conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
    engine.dispose()


@pytest.fixture
def db_url(tmp_path):
    url = os.getenv("TEST_DATABASE_URL")
    if url:
        _reset_external_db(url)
        return url
    return f"sqlite:///{tmp_path}/test.db"


@pytest.fixture
def settings(db_url):
    return Settings(
        database_url=db_url,
        recover_pending=False,
        rate_limit_per_minute=1000,
        api_key="",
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


def submit(client, text, **kw):
    """POST /leads и возврат итогового лида (фоновая обработка в TestClient завершается до ответа)."""
    r = client.post("/leads", json={"text": text}, **kw)
    assert r.status_code in (200, 202), r.text
    return client.get(f"/leads/{r.json()['id']}", **kw).json()


GOOD = (
    "Здравствуйте, меня зовут Иван Петров. Нужен Telegram-бот для записи клиентов, "
    "бюджет 80 000 руб, срок 3 недели. Почта ivan@example.com"
)
