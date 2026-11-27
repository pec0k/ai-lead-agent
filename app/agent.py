"""Агент с tool-calling: цикл «модель -> вызов инструмента -> результат -> модель».

Инструменты:
  lookup_existing_lead  - проверка дубликата по контакту (читает БД);
  submit_lead_analysis  - итоговый структурированный ответ, валидируется Pydantic.
Невалидный ответ возвращается модели как tool_result с is_error=true (ретрай).
После цикла применяются «ограждения» (guardrails), не зависящие от модели.
"""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass

from pydantic import ValidationError

from app.config import Settings
from app.llm.anthropic_provider import LLMError
from app.llm.base import LLMProvider
from app.schemas import LeadAnalysis
from app.security import SYSTEM_PROMPT, build_user_prompt, detect_injection

log = logging.getLogger(__name__)

INJECTION_SCORE_CAP = 40

TOOLS = [
    {
        "name": "lookup_existing_lead",
        "description": "Проверить, есть ли уже лид с таким контактом (email, телефон или @username).",
        "input_schema": {
            "type": "object",
            "properties": {"contact": {"type": "string"}},
            "required": ["contact"],
        },
    },
    {
        "name": "submit_lead_analysis",
        "description": "Отправить итоговый разбор заявки. Вызвать ровно один раз.",
        "input_schema": LeadAnalysis.model_json_schema(),
    },
]


@dataclass
class AgentResult:
    analysis: LeadAnalysis
    provider: str
    injection_suspected: bool = False
    attempts: int = 0


def _review_stub(reason: str, category: str = "other") -> LeadAnalysis:
    return LeadAnalysis(
        category=category, need="", score=0, needs_review=True, review_reason=reason,
        score_reasons=[reason],
    )


class LeadAgent:
    def __init__(
        self,
        provider: LLMProvider,
        settings: Settings,
        lookup: Callable[[str], dict] | None = None,
    ):
        self.provider = provider
        self.settings = settings
        self._lookup = lookup or (lambda contact: {"found": False})

    def process(self, text: str) -> AgentResult:
        if not text.strip():
            return AgentResult(_review_stub("пустая заявка"), provider="none")

        injection = detect_injection(text)
        analysis, attempts = self._run_loop(text)
        if analysis is None:
            analysis = _review_stub("LLM не вернул валидный разбор")
        analysis = self._apply_guardrails(analysis, injection)
        return AgentResult(analysis, self.provider.name, injection, attempts)

    def _run_loop(self, text: str) -> tuple[LeadAnalysis | None, int]:
        messages: list[dict] = [
            {"role": "user", "content": build_user_prompt(text, self.settings.max_input_chars)}
        ]
        invalid = 0
        # Верхняя граница шагов: попытки submit + возможные вызовы lookup.
        for _ in range(self.settings.max_llm_attempts + 3):
            try:
                resp = self.provider.generate(SYSTEM_PROMPT, messages, TOOLS)
            except LLMError as exc:
                log.error("LLM недоступна: %s", exc)
                return None, invalid
            messages.append({"role": "assistant", "content": resp.content})

            if not resp.tool_calls:
                invalid += 1
                messages.append({"role": "user", "content": "Вызови submit_lead_analysis с итоговым разбором."})
            else:
                results = []
                for call in resp.tool_calls:
                    if call.name == "lookup_existing_lead":
                        out = self._lookup(str(call.input.get("contact", "")))
                        results.append(_tool_result(call.id, json.dumps(out, ensure_ascii=False)))
                    elif call.name == "submit_lead_analysis":
                        try:
                            return LeadAnalysis.model_validate(call.input), invalid
                        except ValidationError as exc:
                            invalid += 1
                            log.warning("Невалидный submit_lead_analysis (попытка %d)", invalid)
                            msg = "Невалидные данные: " + "; ".join(
                                f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()
                            )
                            results.append(_tool_result(call.id, msg, is_error=True))
                    else:
                        results.append(_tool_result(call.id, f"Неизвестный инструмент {call.name}", is_error=True))
                messages.append({"role": "user", "content": results})

            if invalid >= self.settings.max_llm_attempts:
                break
        return None, invalid

    @staticmethod
    def _apply_guardrails(a: LeadAnalysis, injection: bool) -> LeadAnalysis:
        updates: dict = {}
        if injection:
            reasons = list(a.score_reasons)
            reasons.append("подозрение на prompt injection: оценка ограничена, нужна ручная проверка")
            updates.update(
                needs_review=True,
                review_reason="подозрение на prompt injection во входном тексте",
                score=min(a.score, INJECTION_SCORE_CAP),
                score_reasons=reasons[:10],
            )
        return a.model_copy(update=updates) if updates else a


def _tool_result(tool_use_id: str, content: str, is_error: bool = False) -> dict:
    block = {"type": "tool_result", "tool_use_id": tool_use_id, "content": content}
    if is_error:
        block["is_error"] = True
    return block
