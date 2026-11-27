from dataclasses import replace

from fastapi.testclient import TestClient

from app.llm import MockProvider
from app.main import create_app
from app.ratelimit import RateLimiter
from tests.conftest import GOOD


def make_client(settings, **changes):
    return TestClient(create_app(settings=replace(settings, **changes), provider=MockProvider()))


def test_api_key_required_when_configured(settings):
    with make_client(settings, api_key="s3cret") as c:
        assert c.get("/leads").status_code == 401
        assert c.get("/leads", headers={"X-API-Key": "wrong"}).status_code == 401
        assert c.post("/leads", json={"text": GOOD}).status_code == 401
        assert c.get("/leads", headers={"X-API-Key": "s3cret"}).status_code == 200


def test_api_key_protects_all_lead_routes(settings):
    with make_client(settings, api_key="k") as c:
        assert c.get("/leads/1").status_code == 401
        assert c.patch("/leads/1", json={"status": "won"}).status_code == 401
        ok = c.post("/leads", json={"text": GOOD}, headers={"X-API-Key": "k"})
        assert ok.status_code == 202


def test_health_and_demo_page_open_without_key(settings):
    with make_client(settings, api_key="k") as c:
        h = c.get("/health").json()
        assert h["auth_required"] is True
        assert c.get("/").status_code == 200


def test_no_key_configured_means_open_demo_mode(settings):
    with make_client(settings, api_key="") as c:
        assert c.get("/leads").status_code == 200
        assert c.get("/health").json()["auth_required"] is False


def test_rate_limit_returns_429_with_retry_after(settings):
    with make_client(settings, rate_limit_per_minute=3) as c:
        codes = [c.get("/leads").status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]


def test_rate_limit_response_has_retry_after_header(settings):
    with make_client(settings, rate_limit_per_minute=1) as c:
        c.get("/leads")
        r = c.get("/leads")
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1


def test_limiter_window_slides():
    t = [0.0]
    lim = RateLimiter(2, window=10, clock=lambda: t[0])
    assert lim.check("a") is None and lim.check("a") is None
    assert lim.check("a") is not None
    assert lim.check("b") is None  # отдельный счётчик на ключ
    t[0] = 11
    assert lim.check("a") is None


def test_limiter_disabled_with_zero():
    lim = RateLimiter(0)
    assert all(lim.check("a") is None for _ in range(100))
