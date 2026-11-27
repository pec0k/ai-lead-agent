import hmac
import logging
import threading
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import Lead, LeadStatus, make_engine, make_session_factory, run_migrations
from app.llm import LLMProvider, make_provider
from app.notifier import Notifier, make_notifier
from app.ratelimit import RateLimiter
from app.schemas import LeadIn, LeadOut, StatusPatch
from app.worker import process_lead, recover_pending, text_hash

log = logging.getLogger("lead_agent")
INDEX_HTML = Path(__file__).resolve().parent.parent / "static" / "index.html"


def create_app(
    settings: Settings | None = None,
    provider: LLMProvider | None = None,
    notifier: Notifier | None = None,
) -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = settings or Settings()
    run_migrations(settings.database_url)
    engine = make_engine(settings.database_url)
    session_factory = make_session_factory(engine)
    provider = provider or make_provider(settings)
    notifier = notifier or make_notifier(settings)
    limiter = RateLimiter(settings.rate_limit_per_minute)
    log.info("LLM provider: %s, auth: %s", provider.name, "on" if settings.api_key else "off")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if settings.recover_pending:
            threading.Thread(
                target=recover_pending,
                args=(session_factory, provider, settings, notifier),
                daemon=True,
                name="recover-pending",
            ).start()
        yield
        engine.dispose()

    app = FastAPI(title="AI Lead Agent", version="0.2.0", lifespan=lifespan)

    def get_db():
        with session_factory() as session:
            yield session

    def guard(request: Request, x_api_key: str | None = Header(default=None)) -> None:
        """Сначала ограничение частоты по IP (тормозит перебор ключей), затем проверка ключа."""
        ip = request.client.host if request.client else "unknown"
        retry = limiter.check(ip)
        if retry is not None:
            raise HTTPException(429, "Слишком много запросов", headers={"Retry-After": str(int(retry) + 1)})
        if settings.api_key and not (
            x_api_key and hmac.compare_digest(x_api_key.encode(), settings.api_key.encode())
        ):
            raise HTTPException(401, "Нужен корректный заголовок X-API-Key")

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def index():
        return INDEX_HTML.read_text(encoding="utf-8")

    @app.get("/health")
    def health():
        return {"status": "ok", "llm_provider": provider.name, "auth_required": bool(settings.api_key)}

    @app.post("/leads", response_model=LeadOut, status_code=202, dependencies=[Depends(guard)])
    def create_lead(
        body: LeadIn, background: BackgroundTasks, response: Response, db: Session = Depends(get_db)
    ):
        """Принимает заявку и сразу отвечает 202 (status=pending); разбор идёт в фоне.

        Повторная отправка того же текста возвращает уже существующий лид (200), новый не создаётся.
        """
        h = text_hash(body.text)
        existing = db.scalar(select(Lead).where(Lead.text_hash == h))
        if existing is not None:
            response.status_code = 200
            response.headers["Idempotent-Replay"] = "true"
            return existing
        lead = Lead(source=body.source, raw_text=body.text, text_hash=h, status=LeadStatus.pending.value)
        db.add(lead)
        try:
            db.commit()
        except IntegrityError:  # гонка: параллельный запрос успел вставить тот же текст
            db.rollback()
            response.status_code = 200
            response.headers["Idempotent-Replay"] = "true"
            return db.scalar(select(Lead).where(Lead.text_hash == h))
        log.info("lead #%s accepted (pending)", lead.id)
        background.add_task(process_lead, lead.id, session_factory, provider, settings, notifier)
        return lead

    @app.get("/leads", response_model=list[LeadOut], dependencies=[Depends(guard)])
    def list_leads(
        status: LeadStatus | None = None,
        min_score: int = Query(0, ge=0, le=100),
        limit: int = Query(50, ge=1, le=200),
        offset: int = Query(0, ge=0),
        db: Session = Depends(get_db),
    ):
        stmt = select(Lead).where(Lead.score >= min_score)
        if status:
            stmt = stmt.where(Lead.status == status.value)
        stmt = stmt.order_by(Lead.id.desc()).limit(limit).offset(offset)
        return list(db.scalars(stmt))

    @app.get("/leads/{lead_id}", response_model=LeadOut, dependencies=[Depends(guard)])
    def get_lead(lead_id: int, db: Session = Depends(get_db)):
        lead = db.get(Lead, lead_id)
        if lead is None:
            raise HTTPException(404, "Лид не найден")
        return lead

    @app.patch("/leads/{lead_id}", response_model=LeadOut, dependencies=[Depends(guard)])
    def patch_lead(lead_id: int, body: StatusPatch, db: Session = Depends(get_db)):
        lead = db.get(Lead, lead_id)
        if lead is None:
            raise HTTPException(404, "Лид не найден")
        if lead.status == LeadStatus.pending.value:
            raise HTTPException(409, "Лид ещё обрабатывается (pending)")
        if body.status == LeadStatus.pending:
            raise HTTPException(422, "Статус pending выставляется только системой")
        lead.status = body.status.value
        db.commit()
        log.info("lead #%s status -> %s", lead.id, lead.status)
        return lead

    return app


def get_app() -> FastAPI:
    return create_app()
