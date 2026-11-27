import time

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import Lead, LeadStatus, make_engine, make_session_factory
from app.llm import MockProvider
from app.main import create_app
from app.worker import process_lead, recover_pending, text_hash
from tests.conftest import GOOD, RecordingNotifier


def test_text_hash_normalizes_whitespace_and_case():
    assert text_hash("Hello   World\n") == text_hash(" hello world")
    assert text_hash("a") != text_hash("b")


def test_same_text_is_idempotent(client):
    first = client.post("/leads", json={"text": GOOD})
    again = client.post("/leads", json={"text": "  " + GOOD.upper().replace("  ", " ")})
    assert first.status_code == 202 and again.status_code == 200
    assert again.headers["Idempotent-Replay"] == "true"
    assert again.json()["id"] == first.json()["id"]
    assert len(client.get("/leads").json()) == 1


def test_idempotent_replay_does_not_notify_twice(client, notifier):
    client.post("/leads", json={"text": GOOD})
    client.post("/leads", json={"text": GOOD})
    assert notifier.sent == [1]


def test_patch_pending_lead_is_409(settings):
    app = create_app(settings=settings, provider=MockProvider(), notifier=RecordingNotifier())
    engine = make_engine(settings.database_url)
    sf = make_session_factory(engine)
    with sf() as db:
        db.add(Lead(raw_text="x", text_hash="h1", status=LeadStatus.pending.value))
        db.commit()
    with TestClient(app) as c:
        assert c.patch("/leads/1", json={"status": "won"}).status_code == 409


def test_process_lead_is_safe_to_repeat(settings, notifier):
    app = create_app(settings=settings, provider=MockProvider(), notifier=notifier)
    sf = make_session_factory(make_engine(settings.database_url))
    with TestClient(app) as c:
        c.post("/leads", json={"text": GOOD})
    process_lead(1, sf, MockProvider(), settings, notifier)  # повторный запуск: лид уже не pending
    assert notifier.sent == [1]


def test_agent_crash_does_not_leave_lead_pending(settings, notifier):
    class Broken:
        name = "broken"

        def generate(self, *a, **k):
            raise RuntimeError("unexpected")

    app = create_app(settings=settings, provider=Broken(), notifier=notifier)
    with TestClient(app) as c:
        lead_id = c.post("/leads", json={"text": GOOD}).json()["id"]
        lead = c.get(f"/leads/{lead_id}").json()
    assert lead["status"] == "needs_review" and lead["provider"] == "error"


def test_recover_pending_processes_stuck_leads(settings, notifier):
    create_app(settings=settings, provider=MockProvider(), notifier=notifier)  # применяет миграции
    sf = make_session_factory(make_engine(settings.database_url))
    with sf() as db:
        db.add(Lead(raw_text=GOOD, text_hash=text_hash(GOOD), status=LeadStatus.pending.value))
        db.commit()
    assert recover_pending(sf, MockProvider(), settings, notifier) == 1
    with sf() as db:
        assert db.scalar(select(Lead.status)) == "new"


def test_startup_recovery_thread(settings):
    from dataclasses import replace

    s = replace(settings, recover_pending=True)
    create_app(settings=s, provider=MockProvider())  # миграции
    sf = make_session_factory(make_engine(s.database_url))
    with sf() as db:
        db.add(Lead(raw_text=GOOD, text_hash=text_hash(GOOD), status=LeadStatus.pending.value))
        db.commit()
    app = create_app(settings=s, provider=MockProvider(), notifier=RecordingNotifier())
    with TestClient(app):
        for _ in range(50):
            with sf() as db:
                if db.scalar(select(Lead.status)) != "pending":
                    break
            time.sleep(0.1)
    with sf() as db:
        assert db.scalar(select(Lead.status)) == "new"
