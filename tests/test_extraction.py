from app.llm.mock import analyze_text
from tests.conftest import GOOD


def test_full_russian_lead_extracts_all_fields():
    a = analyze_text(GOOD)
    assert a["category"] == "new_project"
    assert a["name"] == "Иван Петров"
    assert a["contact"] == "ivan@example.com"
    assert a["budget_amount"] == 80000 and a["budget_currency"] == "RUB"
    assert "3 недели" in a["deadline"]
    assert a["score"] >= 70
    assert a["needs_review"] is False
    assert a["draft_reply"].startswith("Здравствуйте")


def test_english_lead_with_dollar_budget():
    a = analyze_text("Hi, my name is John Smith. We need a website built, budget $5k, deadline: end of March. john@acme.io")
    assert a["budget_amount"] == 5000 and a["budget_currency"] == "USD"
    assert a["contact"] == "john@acme.io"
    assert a["name"] == "John Smith"
    assert a["draft_reply"].startswith("Hello")


def test_spam_gets_zero_score_and_no_draft():
    a = analyze_text("You won! Click here to claim your casino bonus http://x.example")
    assert a["category"] == "spam"
    assert a["score"] == 0
    assert a["draft_reply"] == ""


def test_no_contact_requires_review():
    a = analyze_text("Нужен сайт для кофейни, бюджет 100000 руб")
    assert a["needs_review"] is True
    assert "контакт" in a["review_reason"]


def test_support_request_classified_and_scored_low():
    a = analyze_text("Помогите, у меня не работает вход, ошибка 500. user@example.com")
    assert a["category"] == "support"
    assert a["score"] < 40


def test_telegram_handle_and_phone_contacts():
    assert analyze_text("Нужен бот, пишите @ivan_dev")["contact"] == "@ivan_dev"
    assert analyze_text("Нужен бот, звоните +7 999 123-45-67")["contact"].startswith("+7")


def test_score_is_bounded():
    a = analyze_text(GOOD * 5)
    assert 0 <= a["score"] <= 100
