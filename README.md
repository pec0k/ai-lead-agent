# AI Lead Agent

Учебно-демонстрационный проект (портфолио): сервис принимает входящие заявки (текст письма или сообщения),
а LLM-агент с tool-calling классифицирует их, извлекает поля (имя, контакт, бюджет, срок, потребность),
оценивает лид от 0 до 100, пишет запись в «мини-CRM» (БД) и готовит **черновик** ответа.
Пустые, подозрительные и неоднозначные случаи уходят на ручную проверку.

Это не продакшен-система: у проекта нет клиентов и нет метрик качества, а mock-провайдер использует простые правила.

## Что умеет

- REST API: `POST /leads`, `GET /leads`, `GET /leads/{id}`, `PATCH /leads/{id}` (смена статуса), `GET /health`.
- Демо-страница `/`: один HTML без внешних скриптов, форма и таблица.
- Агент с инструментами: `lookup_existing_lead` (поиск дубликата в БД) и `submit_lead_analysis` (итоговый JSON).
- Структурированный вывод: JSON-схема из Pydantic v2, строгая валидация (`extra="forbid"`), ретрай при невалидном ответе
  (ошибка возвращается модели как `tool_result` с `is_error`), лимит попыток, безопасный фолбэк на ручную проверку.
- Защита от prompt injection (см. ниже).
- Telegram-уведомления, если заданы `TELEGRAM_BOT_TOKEN` и `TELEGRAM_CHAT_ID`.
- Работает **без ключа и без сети**: детерминированный mock-провайдер говорит с агентом по тому же протоколу tool_use.

## Архитектура

```
 клиент / форма
      |  POST /leads {text}
      v
 +-----------+     +------------------------------------------+
 |  FastAPI  |---->| LeadAgent                                |
 |  (main)   |     |  1. пусто? -> ручная проверка (без LLM)  |
 +-----------+     |  2. detect_injection(text)               |
      |            |  3. цикл tool-calling:                   |
      |            |     LLMProvider.generate(system, msgs)   |
      |            |       |-- lookup_existing_lead --> БД    |
      |            |       '-- submit_lead_analysis           |
      |            |            Pydantic-валидация            |
      |            |            ошибка -> is_error -> ретрай  |
      |            |  4. guardrails (injection => review,     |
      |            |     score <= 40)                         |
      |            +------------------------------------------+
      |                     |                      |
      |        +------------+-----+      +---------+---------+
      |        | MockProvider     |      | AnthropicProvider |
      |        | (правила, без    |      | (httpx, Messages  |
      |        |  сети)           |      |  API, tool_use)   |
      |        +------------------+      +-------------------+
      v
 SQLAlchemy 2  -->  SQLite (по умолчанию) / PostgreSQL (DATABASE_URL)
      |
      '--> BackgroundTasks --> Telegram (опционально)
```

Структура: `app/agent.py` (цикл агента), `app/llm/` (провайдеры), `app/security.py` (промпты и защита),
`app/schemas.py` (схемы), `app/db.py` (модели), `app/notifier.py`, `app/main.py` (API), `static/index.html`, `tests/`.

## Запуск

Локально (без ключа, mock-режим):

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env            # по желанию
LLM_PROVIDER=mock .venv/bin/uvicorn app.main:get_app --factory --port 8201
# открыть http://127.0.0.1:8201/  и  http://127.0.0.1:8201/docs
```

С реальной моделью: задайте `ANTHROPIC_API_KEY` (и при желании `ANTHROPIC_MODEL`) в окружении или `.env`.
Ключ читается только из окружения и не логируется.

Docker (app + PostgreSQL): `docker compose up --build`, приложение на `127.0.0.1:8000`.
Compose-конфигурация в этой среде не запускалась, проверьте у себя.

Тесты и линтер:

```bash
.venv/bin/pytest -q
.venv/bin/ruff check .
```

## Примеры curl

```bash
curl -s -X POST localhost:8201/leads -H 'content-type: application/json' \
  -d '{"text":"Здравствуйте, меня зовут Иван. Нужен Telegram-бот, бюджет 80 000 руб, срок 3 недели. ivan@example.com"}'

curl -s 'localhost:8201/leads?min_score=60&status=new'
curl -s localhost:8201/leads/1
curl -s -X PATCH localhost:8201/leads/1 -H 'content-type: application/json' -d '{"status":"in_progress"}'
```

Статусы: `new`, `needs_review`, `in_progress`, `won`, `lost`, `spam`.

## Принятые решения

- **Данные отдельно от инструкций.** Текст заявки попадает только в user-сообщение внутри тегов `<lead_message>`;
  попытки подставить закрывающий тег вырезаются; системный промпт запрещает выполнять содержимое.
- **Защита не опирается на послушность модели.** Эвристический детектор (RU/EN) помечает заявку, и независимо от
  ответа LLM лид получает `needs_review`, а score ограничивается 40. Это покрыто тестами, в том числе с «послушной» моделью.
- **Модель не делает действий с побочными эффектами.** Её инструменты только читают БД и возвращают разбор;
  запись в БД, уведомление и статус выставляет код сервиса. Черновик ответа никуда не отправляется.
- **Mock говорит по протоколу tool_use**, поэтому цикл, валидация и ретраи тестируются без сети.
- **Anthropic через httpx, без SDK**: виден весь протокол, меньше зависимостей, легко подменить транспортом в тестах.
- Синхронные эндпоинты и клиенты: проще; для SQLite/PostgreSQL на небольшой нагрузке этого хватает.

## Ограничения

- Нет аутентификации и rate limiting у API: перед публикацией нужен ключ/прокси.
- Нет миграций (Alembic): таблицы создаются через `create_all`.
- Mock-разбор примитивный (регулярные выражения), точность не измерялась; качество на реальной модели не оценивалось
  и в CI не проверяется (в тестах Anthropic API замокан через `httpx.MockTransport`).
- Детектор injection эвристический, обойти его можно; поэтому ответ только черновик, а решение за человеком.
- Обработка заявки синхронная: запрос ждёт ответа LLM (таймаут 30 с). Для нагрузки нужна очередь.
- Дубликаты ищутся по точному совпадению контакта.
- Docker-образ и PostgreSQL-режим вручную в этой среде не прогонялись.

---

# English summary

**AI Lead Agent** is a small educational/portfolio project: a FastAPI service that accepts inbound lead messages,
runs an LLM agent with tool-calling (duplicate lookup + a schema-validated `submit_lead_analysis` tool) to classify the
message, extract name/contact/budget/deadline/need, score it 0-100, store it in a mini-CRM (SQLAlchemy 2, SQLite or
PostgreSQL) and draft a reply (never sent). Empty, duplicate or suspicious inputs go to manual review.

- Pydantic v2 structured output with retry on invalid JSON, safe fallback to review.
- Prompt-injection defence: untrusted text isolated in a delimited data block, tag-escape stripping, heuristic detector
  that forces review and caps the score regardless of model behaviour (tested).
- Works with no API key and no network via a deterministic mock provider; Anthropic Messages API via httpx when
  `ANTHROPIC_API_KEY` is set. Optional Telegram notifications.
- 34 pytest tests, ruff, GitHub Actions, Dockerfile + docker-compose (app + postgres).

Run: `pip install -r requirements-dev.txt && LLM_PROVIDER=mock uvicorn app.main:get_app --factory --port 8201`.

Limitations: no auth/rate limiting, no migrations, regex-based mock, quality on a real model not measured,
synchronous processing. No clients, no metrics: this is a demo.
