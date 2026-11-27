"""Детерминированный mock-провайдер: правила вместо LLM.

Работает без сети и ключа, но говорит с агентом по тому же протоколу (tool_use),
поэтому весь цикл агента, валидация и ретраи тестируются честно.
Намеренно примитивен: это заглушка для разработки и тестов, а не замена модели.
"""

import json
import re
import uuid

from app.llm.base import LLMResponse, ToolCall

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_PHONE = re.compile(r"(?<!\d)(\+?\d[\d\s().-]{8,16}\d)(?!\d)")
_TG = re.compile(r"(?<![\w@])@([A-Za-z][\w]{4,31})\b")
_NAME = [
    re.compile(r"меня зовут\s+([А-ЯЁA-Z][\w-]+(?:\s+[А-ЯЁA-Z][\w-]+)?)", re.IGNORECASE),
    re.compile(r"my name is\s+([A-Z][\w-]+(?:\s+[A-Z][\w-]+)?)", re.IGNORECASE),
    re.compile(r"(?:с уважением|regards|best regards|best|thanks|спасибо)[,.\s]*\n\s*([А-ЯЁA-Z][\w-]+(?:\s+[А-ЯЁA-Z][\w-]+)?)\s*$", re.IGNORECASE),
]
_BUDGET = [
    # "50 000 руб", "50000 ₽", "5000 USD", "$5000", "5k$"
    re.compile(r"(?P<n>\d[\d\s.,]*)\s*(?P<k>[kк]|тыс\w*)?\s*(?P<c>руб\w*|₽|р\b|rub|usd|\$|eur|€|долл\w*|евро)", re.IGNORECASE),
    re.compile(r"(?P<c>\$|€|₽)\s*(?P<n>\d[\d\s.,]*)\s*(?P<k>[kк])?", re.IGNORECASE),
]
_CUR = {"руб": "RUB", "₽": "RUB", "р": "RUB", "rub": "RUB", "usd": "USD", "$": "USD",
        "долл": "USD", "eur": "EUR", "€": "EUR", "евро": "EUR"}
_DEADLINE = [
    re.compile(r"(?:срок[и]?|дедлайн|deadline)[:\s-]+([^\n.;]{3,60})", re.IGNORECASE),
    re.compile(r"(?:до|by)\s+(\d{1,2}\s+[а-яa-z]{3,10}|\d{1,2}[./]\d{1,2}(?:[./]\d{2,4})?)", re.IGNORECASE),
    re.compile(r"(?:за|within|in)\s+(\d+\s+(?:дн\w*|недел\w*|месяц\w*|days?|weeks?|months?))", re.IGNORECASE),
    re.compile(r"\b(срочно|asap|urgent\w*)\b", re.IGNORECASE),
]
_SPAM = re.compile(
    r"casino|казино|viagra|виагра|вы выиграли|you('ve| have)? won|crypto giveaway|"
    r"заработок без вложений|click here to claim|seo[- ]продвижение за \d+",
    re.IGNORECASE,
)
_PROJECT = re.compile(
    r"\b(?:нужн\w+|хочу|разработ\w+|сделать|создать|автоматиз\w+|сайт\w*|бот\w*|crm|интеграци\w+)|"
    r"\b(?:need|looking for|build|develop|automat\w+|integrat\w+|website|chatbot)",
    re.IGNORECASE,
)
_SUPPORT = re.compile(r"не работает|ошибк\w+|сломал\w*|помогите|баг|bug|error|not working|broken|issue", re.IGNORECASE)
_PARTNER = re.compile(r"партн[её]р\w*|сотрудничеств\w+|партнёрств\w+|partnership|collaborat\w+|reseller", re.IGNORECASE)

_LEAD_RE = re.compile(r"\n<lead_message>\n(.*)\n</lead_message>\s*$", re.DOTALL)


def _is_ru(text: str) -> bool:
    cyr = len(re.findall(r"[а-яёА-ЯЁ]", text))
    lat = len(re.findall(r"[a-zA-Z]", text))
    return cyr >= lat


def _parse_budget(text: str) -> tuple[float | None, str | None]:
    for rx in _BUDGET:
        for m in rx.finditer(text):
            raw = re.sub(r"[\s,]", "", m.group("n")).rstrip(".")
            try:
                amount = float(raw)
            except ValueError:
                continue
            if m.group("k"):
                amount *= 1000
            if amount <= 0:
                continue
            cur_raw = m.group("c").lower()
            cur = next((v for k, v in _CUR.items() if cur_raw.startswith(k)), None)
            return amount, cur
    return None, None


def _first(rx_list, text):
    for rx in rx_list:
        m = rx.search(text)
        if m:
            return m.group(1).strip()
    return None


def analyze_text(text: str, duplicate: dict | None = None) -> dict:
    """Чистая функция: правила разбора заявки -> dict по схеме LeadAnalysis."""
    ru = _is_ru(text)
    email = _EMAIL.search(text)
    tg = _TG.search(text)
    phone = _PHONE.search(text)
    contact = email.group(0) if email else (f"@{tg.group(1)}" if tg else (phone.group(1).strip() if phone else None))
    name = _first(_NAME, text.strip())
    amount, currency = _parse_budget(text)
    deadline = _first(_DEADLINE, text)

    if _SPAM.search(text):
        category = "spam"
    elif _SUPPORT.search(text) and not _PROJECT.search(text):
        category = "support"
    elif _PARTNER.search(text):
        category = "partnership"
    elif _PROJECT.search(text):
        category = "new_project"
    else:
        category = "other"

    reasons: list[str] = []
    score = 0
    if category == "spam":
        reasons.append("похоже на спам")
    else:
        if category == "new_project":
            score += 25
            reasons.append("+25 конкретная задача/проект")
        elif category == "partnership":
            score += 10
            reasons.append("+10 предложение о партнёрстве")
        elif category == "support":
            score += 5
            reasons.append("+5 запрос в поддержку, не новая продажа")
        if contact:
            score += 20
            reasons.append("+20 указан контакт")
        if name:
            score += 5
            reasons.append("+5 указано имя")
        if amount:
            score += 15
            reasons.append("+15 указан бюджет")
            if (currency in ("USD", "EUR") and amount >= 1000) or (currency in ("RUB", None) and amount >= 50000):
                score += 15
                reasons.append("+15 бюджет выше порога 1000 USD/50 000 RUB")
        if deadline:
            score += 10
            reasons.append("+10 указан срок")
        if len(text.split()) >= 25:
            score += 10
            reasons.append("+10 заявка развёрнутая")
    score = max(0, min(100, score))

    needs_review, review_reason = False, None
    if category != "spam" and not contact:
        needs_review, review_reason = True, "нет контакта для связи"
    if duplicate and duplicate.get("found"):
        reasons.append(f"возможный дубликат лида #{duplicate['lead_id']}")
        needs_review, review_reason = True, f"возможный дубликат лида #{duplicate['lead_id']}"

    need = " ".join(text.split())[:300]
    if ru:
        greet = f"Здравствуйте{', ' + name if name else ''}!"
        draft = (
            f"{greet} Спасибо за обращение. Мы изучили ваше сообщение и вернёмся с уточняющими "
            "вопросами по задаче, сроку и бюджету. Когда вам удобно коротко созвониться или написать?"
        )
    else:
        greet = f"Hello{' ' + name if name else ''},"
        draft = (
            f"{greet} thank you for reaching out. We reviewed your message and will follow up "
            "with a few clarifying questions about scope, timeline and budget. "
            "When would be a good time to talk?"
        )
    if category == "spam":
        draft = ""

    return {
        "category": category,
        "name": name,
        "contact": contact,
        "budget_amount": amount,
        "budget_currency": currency,
        "deadline": deadline,
        "need": need,
        "score": score,
        "score_reasons": reasons,
        "needs_review": needs_review,
        "review_reason": review_reason,
        "draft_reply": draft,
    }


class MockProvider:
    name = "mock"

    def generate(self, system: str, messages: list[dict], tools: list[dict]) -> LLMResponse:
        m = _LEAD_RE.search(messages[0]["content"])
        text = m.group(1) if m else ""

        # Нашли ли уже результат lookup в истории?
        duplicate: dict | None = None
        looked_up = False
        for msg in messages[1:]:
            if msg["role"] == "user" and isinstance(msg["content"], list):
                for block in msg["content"]:
                    if block.get("type") == "tool_result":
                        try:
                            parsed = json.loads(block["content"])
                        except (ValueError, TypeError):
                            continue
                        if "found" in parsed:
                            looked_up, duplicate = True, parsed

        analysis = analyze_text(text)
        if analysis["contact"] and not looked_up:
            call = ToolCall(
                id=f"mock_{uuid.uuid4().hex[:8]}",
                name="lookup_existing_lead",
                input={"contact": analysis["contact"]},
            )
        else:
            analysis = analyze_text(text, duplicate)
            call = ToolCall(id=f"mock_{uuid.uuid4().hex[:8]}", name="submit_lead_analysis", input=analysis)
        content = [{"type": "tool_use", "id": call.id, "name": call.name, "input": call.input}]
        return LLMResponse(tool_calls=[call], content=content)
