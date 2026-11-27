# AI Lead Agent

![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-0.1x-009688)
![License: MIT](https://img.shields.io/badge/license-MIT-green)
![lint: ruff](https://img.shields.io/badge/lint-ruff-46a2f1)
![types: mypy](https://img.shields.io/badge/types-mypy-1f5082)
![tests: 61 passed](https://img.shields.io/badge/tests-61%20passed-brightgreen)

Учебно-демонстрационный проект (портфолио): сервис принимает входящие заявки (текст письма или сообщения),
а LLM-агент с tool-calling классифицирует их, извлекает поля (имя, контакт, бюджет, срок, потребность),
оценивает лид от 0 до 100, пишет запись в «мини-CRM» (БД) и готовит **черновик** ответа (он никуда не отправляется).
Пустые, дублирующиеся и подозрительные случаи уходят на ручную проверку.

Это не продакшен-система: у проекта нет клиентов и нет метрик качества. Результаты небольшого реального прогона
на настоящей модели, с ошибками, описаны в [docs/real-run.md](docs/real-run.md).

## Что умеет

- REST API: `POST /leads` (202, обработка в фоне), `GET /leads`, `GET /leads/{id}`, `PATCH /leads/{id}`, `GET /health`.
- **Асинхронная обработка**: заявка сразу получает `pending`, воркер на BackgroundTasks переводит её в
  `new` / `needs_review` / `spam`. Застрявшие `pending` дообрабатываются при старте.
- **Идемпотентность**: повтор того же текста (sha256 нормализованного текста) возвращает существующий лид (200), дублей нет.
- **Вход по `X-API-Key`** (переменная `API_KEY`) и **rate limit** по IP (429 + `Retry-After`).
- Агент с инструментами `lookup_existing_lead` (дубликат по контакту) и `submit_lead_analysis` (итоговый JSON).
- Структурированный вывод: схема Pydantic v2 (`extra="forbid"`), ретрай при невалидном ответе, фолбэк на ручную проверку.
- Защита от prompt injection (разделение данных и инструкций, детектор, ограждения), покрыта тестами.
- Три провайдера: `mock` (без сети и ключа), `anthropic` (httpx), `openai_compat` (любой OpenAI-совместимый шлюз).
- SQLAlchemy 2, **миграции Alembic**, SQLite по умолчанию или PostgreSQL (`DATABASE_URL`).
- Демо-страница `/`: один HTML без внешних скриптов, пустое состояние, ошибки, автообновление pending.
- Telegram-уведомления (опционально), логирование, Dockerfile, docker-compose, CI (ruff, mypy, pytest, pytest на PostgreSQL).

## Архитектура

```
 клиент / форма
      |  POST /leads {text}
      v
 +-----------+  rate limit -> X-API-Key -> sha256(text) уже есть? -> 200 (replay)
 |  FastAPI  |  INSERT lead(status=pending) -> 202
 +-----+-----+
       | BackgroundTasks
       v
 +------------------------------------------+
 | process_lead -> LeadAgent                |
 |  1. пусто? -> ручная проверка (без LLM)  |
 |  2. detect_injection(text)               |
 |  3. цикл tool-calling:                   |
 |     LLMProvider.generate(system, msgs)   |
 |       |-- lookup_existing_lead --> БД    |
 |       '-- submit_lead_analysis           |
 |            Pydantic-валидация            |
 |            ошибка -> is_error -> ретрай  |
 |  4. guardrails (injection => review,     |
 |     score <= 40)                         |
 +------------------------------------------+
        |                       |
 +------+--------+   +----------+-----------+   +-------------------+
 | MockProvider  |   | AnthropicProvider    |   | OpenAICompat      |
 | (правила)     |   | (Messages API)       |   | Provider (/chat/  |
 +---------------+   +----------------------+   | completions)      |
                                                +-------------------+
 SQLAlchemy 2 + Alembic --> SQLite / PostgreSQL
 pending -> new | needs_review | spam  -->  Telegram (опционально)
```

Подробнее: [docs/architecture.md](docs/architecture.md).

## Запуск

Локально, без ключа (mock):

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
LLM_PROVIDER=mock .venv/bin/uvicorn app.main:get_app --factory --port 8201
# http://127.0.0.1:8201/  и  http://127.0.0.1:8201/docs
```

Реальная модель (ключи только в окружении, `.env` в git не попадает):

```bash
# Anthropic
ANTHROPIC_API_KEY=... LLM_PROVIDER=anthropic uvicorn app.main:get_app --factory
# любой OpenAI-совместимый шлюз
AI_COMPAT_API_KEY=... AI_COMPAT_BASE_URL=https://host/v1 AI_COMPAT_MODEL=model \
  LLM_PROVIDER=openai_compat uvicorn app.main:get_app --factory
```

Миграции применяются автоматически при старте; вручную: `alembic upgrade head` (`DATABASE_URL` из окружения).

Docker (app + PostgreSQL):

```bash
docker compose up --build        # приложение на 127.0.0.1:8000
```

Тесты:

```bash
.venv/bin/pytest -q && .venv/bin/ruff check . && .venv/bin/mypy
# на PostgreSQL (БД из docker compose, порт задаётся POSTGRES_PORT):
TEST_DATABASE_URL=postgresql+psycopg://leads:leads@127.0.0.1:5432/leads .venv/bin/pytest -q
```

Что проверялось руками 2026-11-27: `docker build` собирается; стек app + postgres из compose поднимался, приложение
отвечало и сохраняло лид в PostgreSQL; все 61 тест прошли на SQLite и на PostgreSQL 16.
Плагина `docker compose` на сервере не было, использован официальный бинарник v2.29.7 (проверена контрольная сумма).

## Примеры curl

```bash
# если задан API_KEY, добавьте -H "X-API-Key: $API_KEY"
curl -s -i -X POST localhost:8201/leads -H 'content-type: application/json' \
  -d '{"text":"Здравствуйте, меня зовут Иван. Нужен Telegram-бот, бюджет 80 000 руб, срок 3 недели. ivan@example.com"}'
# 202, status=pending; повтор того же текста вернёт 200 и тот же id (Idempotent-Replay: true)

curl -s localhost:8201/leads/1                       # pending -> new | needs_review | spam
curl -s 'localhost:8201/leads?min_score=60&status=new'
curl -s -X PATCH localhost:8201/leads/1 -H 'content-type: application/json' -d '{"status":"in_progress"}'
```

Статусы: `pending`, `new`, `needs_review`, `in_progress`, `won`, `lost`, `spam`. PATCH для `pending` даёт 409.

## Принятые решения

- **Данные отдельно от инструкций**: текст заявки только в user-сообщении в тегах `<lead_message>`, поддельные теги вырезаются.
- **Защита не опирается на послушность модели**: при подозрении на injection лид всегда `needs_review`, score не выше 40.
- **Модель не совершает действий с побочными эффектами**: инструменты только читают БД и возвращают разбор.
- **Единый внутренний формат диалога** для всех провайдеров, поэтому цикл агента одинаков для mock и реальных моделей.
- **BackgroundTasks вместо брокера**: ноль инфраструктуры, плюс дообработка `pending` при старте.
- **Идемпотентность по хэшу текста**: клиенту не нужен отдельный ключ.

## Ограничения

- Очередь и rate limit в памяти одного процесса: для нескольких реплик нужны внешняя очередь и Redis.
- Один общий API-ключ без ролей; без `API_KEY` API открыт (режим демо).
- Миграции применяются при старте приложения, для нескольких реплик их надо выносить в отдельный шаг деплоя.
- Mock-разбор примитивный (регулярные выражения). Качество на реальной модели проверено только на 14 выдуманных
  заявках (см. [docs/real-run.md](docs/real-run.md)): это не бенчмарк. Там же найденные ошибки.
- Детектор injection эвристический, перефразирование его обходит (подтверждено в прогоне).
- Одинаковый текст от разных людей считается одним лидом.
- Дубликаты по контакту ищутся по точному совпадению.
- Тексты заявок хранятся в БД открыто, политики хранения нет. См. [SECURITY.md](SECURITY.md).

Лицензия: [MIT](LICENSE).

---

# English summary

**AI Lead Agent** is an educational/portfolio FastAPI service: it accepts inbound lead messages (202 + `pending`),
processes them in a background worker with an LLM agent using tool-calling (duplicate lookup + a schema-validated
`submit_lead_analysis` tool), extracts name/contact/budget/deadline/need, scores 0-100, stores the lead in a mini-CRM
(SQLAlchemy 2 + Alembic, SQLite or PostgreSQL) and drafts a reply (never sent). Empty, duplicate or suspicious inputs
go to manual review.

- Idempotent submissions (sha256 of normalized text), `X-API-Key` auth, in-memory rate limiting.
- Providers: deterministic `mock` (no key/network), Anthropic via httpx, any OpenAI-compatible gateway.
- Pydantic v2 structured output with retry on invalid output; prompt-injection defence that does not rely on model
  obedience (forced review + score cap), tested.
- 61 pytest tests (also run against PostgreSQL 16), ruff, mypy, GitHub Actions, Dockerfile + compose.
- A small real-model run (14 synthetic leads, 25 requests) is documented honestly, including mistakes, in
  [docs/real-run.md](docs/real-run.md).

Run: `pip install -r requirements-dev.txt && LLM_PROVIDER=mock uvicorn app.main:get_app --factory --port 8201`.

Limitations: single-process queue and rate limiter, one shared API key, heuristic injection detector (bypassed by
paraphrase in the real run), regex-based mock, quality measured only on a tiny synthetic set. No clients, no metrics.
