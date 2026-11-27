"""Фоновая обработка заявки: pending -> new | needs_review | spam."""

import hashlib
import logging
import re

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.agent import LeadAgent, review_stub
from app.config import Settings
from app.db import Lead, LeadStatus
from app.llm import LLMProvider
from app.notifier import Notifier

log = logging.getLogger("lead_agent.worker")


def text_hash(text: str) -> str:
    """Хэш нормализованного текста (пробелы схлопнуты, регистр не важен)."""
    norm = re.sub(r"\s+", " ", text).strip().lower()
    return hashlib.sha256(norm.encode()).hexdigest()


def _lookup_factory(db: Session, own_id: int):
    def lookup(contact: str) -> dict:
        row = db.scalar(select(Lead).where(Lead.contact == contact, Lead.id != own_id).order_by(Lead.id.desc()))
        if row is None:
            return {"found": False}
        return {"found": True, "lead_id": row.id, "status": row.status}

    return lookup


def process_lead(
    lead_id: int,
    session_factory: sessionmaker,
    provider: LLMProvider,
    settings: Settings,
    notifier: Notifier,
) -> None:
    with session_factory() as db:
        lead = db.get(Lead, lead_id)
        if lead is None or lead.status != LeadStatus.pending.value:
            return  # уже обработан (повторный запуск безопасен)
        try:
            result = LeadAgent(provider, settings, lookup=_lookup_factory(db, lead.id)).process(lead.raw_text)
            a = result.analysis
            provider_name, injection = result.provider, result.injection_suspected
        except Exception:  # неожиданный сбой не должен оставлять лид в pending навсегда
            log.exception("lead #%s: необработанная ошибка агента", lead_id)
            a = review_stub("внутренняя ошибка обработки")
            provider_name, injection = "error", False

        if a.category == "spam" and not a.needs_review:
            status = LeadStatus.spam
        elif a.needs_review:
            status = LeadStatus.needs_review
        else:
            status = LeadStatus.new

        lead.status = status.value
        lead.category = a.category
        lead.name = a.name
        lead.contact = a.contact
        lead.budget_amount = a.budget_amount
        lead.budget_currency = a.budget_currency
        lead.deadline = a.deadline
        lead.need = a.need
        lead.score = a.score
        lead.score_reasons = a.score_reasons
        lead.needs_review = a.needs_review
        lead.review_reason = a.review_reason
        lead.injection_suspected = injection
        lead.draft_reply = a.draft_reply
        lead.provider = provider_name
        db.commit()
        log.info(
            "lead #%s done status=%s category=%s score=%s injection=%s provider=%s",
            lead.id, lead.status, lead.category, lead.score, injection, provider_name,
        )
        try:
            notifier.notify(lead)
        except Exception:
            log.exception("notifier failed")


def recover_pending(
    session_factory: sessionmaker,
    provider: LLMProvider,
    settings: Settings,
    notifier: Notifier,
) -> int:
    """После рестарта дообрабатывает лиды, застрявшие в pending."""
    with session_factory() as db:
        ids = list(db.scalars(select(Lead.id).where(Lead.status == LeadStatus.pending.value)))
    for lead_id in ids:
        process_lead(lead_id, session_factory, provider, settings, notifier)
    return len(ids)
