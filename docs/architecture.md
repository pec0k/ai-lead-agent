# Архитектура

## Поток запроса

```
POST /leads {text}
   |
   |-- rate limit (по IP) -> 429
   |-- X-API-Key (если задан API_KEY) -> 401
   |-- sha256(нормализованный текст) уже есть? -> 200 + существующий лид (Idempotent-Replay)
   |-- INSERT lead(status=pending)  (UNIQUE text_hash закрывает гонку)
   |-- 202 Accepted + лид (pending)
   |
   '-- BackgroundTasks -> process_lead(id)
          |-- пустой текст -> needs_review без LLM
          |-- detect_injection(text)
          |-- LeadAgent: цикл tool-calling
          |      generate() -> lookup_existing_lead -> БД
          |                 -> submit_lead_analysis -> Pydantic
          |                       ошибка -> tool_result is_error -> ретрай (до MAX_LLM_ATTEMPTS)
          |-- guardrails: injection => needs_review, score <= 40
          |-- UPDATE lead: status = new | needs_review | spam
          '-- notifier.notify (Telegram, опционально)

GET /leads/{id}  -- опрос результата (pending -> new | needs_review | spam)
```

## Модули

| Модуль | Роль |
|---|---|
| `app/main.py` | FastAPI: маршруты, auth, rate limit, идемпотентность, жизненный цикл |
| `app/worker.py` | фоновая обработка, хэш текста, дообработка pending после рестарта |
| `app/agent.py` | цикл tool-calling, ретраи, ограждения |
| `app/llm/` | провайдеры: `mock`, `anthropic_provider`, `openai_compat` |
| `app/security.py` | системный промпт, изоляция данных, детектор injection |
| `app/schemas.py` | `LeadAnalysis` (контракт с моделью) и схемы API |
| `app/db.py`, `migrations/` | модели SQLAlchemy 2 и миграции Alembic (0001, 0002) |
| `app/ratelimit.py` | скользящее окно в памяти |
| `app/notifier.py` | Telegram |

## Решения

- **Единый внутренний формат диалога** (блоки Anthropic: `tool_use`/`tool_result`). `openai_compat` переводит его
  в `tool_calls`/`role=tool` и обратно, `mock` говорит на том же формате. Агент не зависит от провайдера.
- **Невалидный вывод модели не ломает сервис**: ошибка валидации возвращается модели, после лимита попыток лид уходит
  на ручную проверку. Невалидный JSON в `arguments` превращается в маркер `__invalid_json__` и тоже даёт ретрай.
- **Идемпотентность по хэшу**, а не по заголовку: клиенту (форме, вебхуку) не нужно ничего генерировать. Хэш
  нормализует пробелы и регистр. Недостаток: два разных человека, отправившие одинаковый текст, получат один лид.
- **Очередь на BackgroundTasks** внутри процесса: ноль инфраструктуры. Цена: при падении процесса задача теряется,
  поэтому при старте `recover_pending` дообрабатывает всё, что осталось в `pending`.
- **Миграции Alembic применяются при старте приложения** (`upgrade head`). Для нескольких реплик это нужно
  выносить в отдельный шаг деплоя.
- **Модель не имеет инструментов с побочными эффектами**: она читает БД и возвращает разбор. Запись, статус и
  уведомление выставляет код.

## Ограничения масштабирования

- Rate limit и очередь живут в памяти одного процесса: при нескольких репликах нужен Redis/внешняя очередь.
- Ограничение по IP за reverse proxy требует корректной передачи клиентского адреса (`--proxy-headers`).
