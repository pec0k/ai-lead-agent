import logging
from pathlib import Path

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent import LeadAgent
from app.config import Settings
from app.db import Base, Lead, LeadStatus, make_engine, make_session_factory
from app.llm import LLMProvider, make_provider
from app.notifier import Notifier, make_notifier
from app.schemas import LeadIn, LeadOut, StatusPatch

log = logging.getLogger("lead_agent")
INDEX_HTML = Path(__file__).resolve().parent.parent / "static" / "index.html"


def create_app(
    settings: Settings | None = None,
    provider: LLMProvider | None = None,
    notifier: Notifier | None = None,
) -> FastAPI:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = settings or Settings()
    engine = make_engine(settings.database_url)
    Base.metadata.create_all(engine)
    session_factory = make_session_factory(engine)
    provider = provider or make_provider(settings)
    notifier = notifier or make_notifier(settings)
    log.info("LLM provider: %s", provider.name)

    app = FastAPI(title="AI Lead Agent", version="0.1.0")
    app.state.settings = settings

    def get_db():
        with session_factory() as session:
            yield session

    def lookup_factory(db: Session):
        def lookup(contact: str) -> dict:
            row = db.scalar(select(Lead).where(Lead.contact == contact).order_by(Lead.id.desc()))
            if row is None:
                return {"found": False}
            return {"found": True, "lead_id": row.id, "status": row.status}

        return lookup

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def index():
        return INDEX_HTML.read_text(encoding="utf-8")

    @app.get("/health")
    def health():
        return {"status": "ok", "llm_provider": provider.name}

    @app.post("/leads", response_model=LeadOut, status_code=201)
    def create_lead(body: LeadIn, background: BackgroundTasks, db: Session = Depends(get_db)):
        agent = LeadAgent(provider, settings, lookup=lookup_factory(db))
        result = agent.process(body.text)
        a = result.analysis

        if a.category == "spam" and not a.needs_review:
            status = LeadStatus.spam
        elif a.needs_review:
            status = LeadStatus.needs_review
        else:
            status = LeadStatus.new

        lead = Lead(
            source=body.source,
            raw_text=body.text,
            status=status.value,
            category=a.category,
            name=a.name,
            contact=a.contact,
            budget_amount=a.budget_amount,
            budget_currency=a.budget_currency,
            deadline=a.deadline,
            need=a.need,
            score=a.score,
            score_reasons=a.score_reasons,
            needs_review=a.needs_review,
            review_reason=a.review_reason,
            injection_suspected=result.injection_suspected,
            draft_reply=a.draft_reply,
            provider=result.provider,
        )
        db.add(lead)
        db.commit()
        log.info(
            "lead #%s category=%s score=%s review=%s injection=%s provider=%s",
            lead.id, lead.category, lead.score, lead.needs_review, lead.injection_suspected, lead.provider,
        )
        background.add_task(_safe_notify, notifier, lead)
        return lead

    @app.get("/leads", response_model=list[LeadOut])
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

    @app.get("/leads/{lead_id}", response_model=LeadOut)
    def get_lead(lead_id: int, db: Session = Depends(get_db)):
        lead = db.get(Lead, lead_id)
        if lead is None:
            raise HTTPException(404, "Лид не найден")
        return lead

    @app.patch("/leads/{lead_id}", response_model=LeadOut)
    def patch_lead(lead_id: int, body: StatusPatch, db: Session = Depends(get_db)):
        lead = db.get(Lead, lead_id)
        if lead is None:
            raise HTTPException(404, "Лид не найден")
        lead.status = body.status.value
        db.commit()
        log.info("lead #%s status -> %s", lead.id, lead.status)
        return lead

    return app


def _safe_notify(notifier: Notifier, lead) -> None:
    try:
        notifier.notify(lead)
    except Exception:  # уведомление не должно ломать обработку
        log.exception("notifier failed")


def get_app() -> FastAPI:
    return create_app()
