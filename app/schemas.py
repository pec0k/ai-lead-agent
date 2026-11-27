from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.db import LeadStatus

Category = Literal["new_project", "support", "partnership", "spam", "other"]


class LeadAnalysis(BaseModel):
    """Схема структурированного ответа LLM. Всё, что не проходит её, считается невалидным."""

    model_config = ConfigDict(extra="forbid")

    category: Category
    name: str | None = Field(default=None, max_length=200)
    contact: str | None = Field(default=None, max_length=200)
    budget_amount: float | None = Field(default=None, ge=0)
    budget_currency: str | None = Field(default=None, max_length=10)
    deadline: str | None = Field(default=None, max_length=200)
    need: str = Field(default="", max_length=1000)
    score: int = Field(ge=0, le=100)
    score_reasons: list[str] = Field(default_factory=list, max_length=10)
    needs_review: bool = False
    review_reason: str | None = Field(default=None, max_length=300)
    draft_reply: str = Field(default="", max_length=3000)

    @field_validator("name", "contact", "deadline", "budget_currency", mode="before")
    @classmethod
    def _blank_to_none(cls, v):
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("budget_amount", mode="before")
    @classmethod
    def _zero_budget_is_unknown(cls, v):
        # Реальный прогон показал: модель иногда пишет 0 вместо null, когда бюджет не назван.
        return None if v == 0 else v

    @model_validator(mode="after")
    def _review_needs_reason(self):
        if self.needs_review and not self.review_reason:
            raise ValueError("needs_review=true требует review_reason")
        return self


class LeadIn(BaseModel):
    text: str = Field(max_length=10000)
    source: str = Field(default="api", max_length=50)


class StatusPatch(BaseModel):
    status: LeadStatus


class LeadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    created_at: datetime
    source: str
    raw_text: str
    status: LeadStatus
    text_hash: str
    category: str
    name: str | None
    contact: str | None
    budget_amount: float | None
    budget_currency: str | None
    deadline: str | None
    need: str
    score: int
    score_reasons: list[str]
    needs_review: bool
    review_reason: str | None
    injection_suspected: bool
    draft_reply: str
    provider: str
