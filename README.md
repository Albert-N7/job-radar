# Job Radar

Асинхронный backend-сервис для мониторинга IT-вакансий. Пользователь создаёт подписку
(ключевое слово, минимальная зарплата, Telegram-чат), а сервис периодически опрашивает
API hh.ru и присылает в Telegram новые подходящие вакансии — каждую только один раз.

![Python](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![SQLAlchemy](https://img.shields.io/badge/SQLAlchemy-2.0_async-D71F00)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)

> Проект в активной разработке. Готовый функционал и планы — в разделе [Roadmap](#roadmap).

## Стек

| Область | Технологии |
|---|---|
| API | FastAPI, Pydantic v2 |
| База данных | PostgreSQL 16, SQLAlchemy 2.0 (async, asyncpg), Alembic |
| Конфигурация | pydantic-settings, `.env` |
| Инфраструктура | Docker, Docker Compose |
| Менеджер зависимостей | [uv](https://docs.astral.sh/uv/) |
| HTTP-клиент | httpx (async), ретраи с экспоненциальной задержкой |
| Тесты | pytest, pytest-asyncio, respx |
| В планах | Celery + Redis, aiogram 3 |

## Архитектура

```text
            ┌──────────────┐      HTTP       ┌─────────────────┐
  Клиент ──▶│  FastAPI API │────────────────▶│                 │
            └──────────────┘                 │   PostgreSQL    │
                                             │                 │
            ┌──────────────┐   опрос hh.ru   │  subscriptions  │
            │ Сборщик (CLI,│────────────────▶│  vacancies      │
            │ Celery—план) │                 │  sent_notif.    │
            └──────┬───────┘                 └─────────────────┘
                   │ новые вакансии
                   ▼
              Telegram Bot
```

Код разделён на слои, каждый отвечает за своё:

```text
app/
├── main.py           # Точка входа FastAPI, /health
├── config.py         # Настройки из .env (pydantic-settings)
├── database.py       # Async engine, фабрика сессий, Depends(get_db)
├── api/              # Роуты: HTTP-слой, валидация, коды ответов
├── schemas/          # Pydantic-схемы запросов и ответов
├── repositories/     # Доступ к данным: весь SQL живёт здесь
├── models/           # SQLAlchemy-модели (таблицы)
├── services/         # Бизнес-логика: клиент hh.ru, сборщик вакансий
└── cli.py            # Консольные команды (python -m app.cli)
migrations/           # Миграции Alembic
tests/                # Юнит-тесты (pytest)
```

## Ключевые решения

- **Защита от дубликатов на уровне БД.** Уникальность подписки обеспечивает
  `UniqueConstraint(keyword, telegram_chat_id)`, а API ловит `IntegrityError` и отвечает `409 Conflict`.
  Проверка через `SELECT` перед `INSERT` не спасает от гонки при параллельных запросах — ограничение в БД спасает.
- **Нормализация ввода.** Ключевое слово приводится к нижнему регистру и обрезается
  (`"  Python "` → `python`), поэтому одинаковые подписки не плодятся из-за регистра.
- **Журнал отправленных уведомлений.** Таблица `sent_notifications` с уникальной парой
  `(subscription_id, vacancy_id)` гарантирует, что одна вакансия не придёт пользователю дважды.
- **Идемпотентный сбор вакансий.** Пачка вакансий сохраняется одним `INSERT … ON CONFLICT (hh_id) DO NOTHING RETURNING id`:
  повторный запуск ничего не дублирует, а `RETURNING` показывает, сколько вакансий действительно новые.
- **Устойчивый клиент hh.ru.** Таймауты, повторы с экспоненциальной задержкой и учётом `Retry-After`
  только для временных ошибок (сеть, `429`, `5xx`); `4xx` не повторяются. Учтено ограничение hh.ru на глубину выдачи (2000).
  Ошибка по одному ключевому слову не останавливает сбор по остальным.
- **Один запрос на ключевое слово.** Сборщик ходит в hh.ru по уникальным ключевым словам подписок,
  а не по каждой подписке.
- **Repository-слой.** Роуты не содержат SQL — его можно переиспользовать в фоновом воркере и подменять в тестах.
- **Честный health check.** `/health` возвращает `503`, если база недоступна, — это пригодится для Docker healthcheck и мониторинга.
- **Секреты вне репозитория.** И приложение, и `docker-compose.yml` читают учётные данные из `.env`; в Git лежит только шаблон `.env.example`.

## Быстрый старт

Нужны [Docker](https://www.docker.com/products/docker-desktop/) и [uv](https://docs.astral.sh/uv/getting-started/installation/).

```bash
# 1. Клонировать репозиторий
git clone https://github.com/Albert-N7/job-radar.git
cd job-radar

# 2. Создать .env из шаблона (и при желании поменять пароль)
cp .env.example .env

# 3. Установить зависимости
uv sync

# 4. Поднять PostgreSQL
docker compose up -d

# 5. Применить миграции
uv run python -m alembic upgrade head

# 6. Запустить API
uv run python -m uvicorn app.main:app --reload
```

> Форма `python -m ...` используется намеренно: на Windows `uv run alembic` может падать,
> если в пути к проекту есть не-ASCII символы (например, кириллица в имени пользователя).

Сбор вакансий с hh.ru (нужен токен приложения, см. ниже):

```bash
uv run python -m app.cli collect               # по ключевым словам всех подписок
uv run python -m app.cli collect -k python     # по конкретному слову
```

Тесты:

```bash
uv run python -m pytest
```

После запуска API:
- API: http://127.0.0.1:8000
- Swagger UI: http://127.0.0.1:8000/docs

## API

| Метод | Путь | Описание |
|---|---|---|
| `GET` | `/health` | Состояние сервиса и подключения к БД |
| `POST` | `/subscriptions/` | Создать подписку (`409`, если такая уже есть) |
| `GET` | `/subscriptions/` | Список с пагинацией (`limit`, `offset`) и фильтром по `telegram_chat_id` |
| `GET` | `/subscriptions/{id}` | Получить подписку |
| `PATCH` | `/subscriptions/{id}` | Частично обновить (например, `min_salary`) |
| `DELETE` | `/subscriptions/{id}` | Удалить подписку |
| `GET` | `/vacancies/` | Собранные вакансии: поиск по названию (`search`), `min_salary`, пагинация |

Пример:

```bash
curl -X POST http://127.0.0.1:8000/subscriptions/ \
  -H "Content-Type: application/json" \
  -d '{"keyword": "Python", "min_salary": 200000, "telegram_chat_id": 123456789}'
```

```json
{
  "keyword": "python",
  "min_salary": 200000,
  "id": 1,
  "telegram_chat_id": 123456789,
  "created_at": "2026-11-29T18:06:09.115099Z"
}
```

## Переменные окружения

| Переменная | Описание | Пример |
|---|---|---|
| `DB_HOST` | Хост PostgreSQL | `localhost` |
| `DB_PORT` | Порт PostgreSQL на хосте | `5433` |
| `DB_USER` | Пользователь БД | `postgres` |
| `DB_PASS` | Пароль БД | — |
| `DB_NAME` | Имя базы | `job_radar` |
| `DEBUG` | Логировать SQL-запросы | `false` |
| `HH_USER_AGENT` | Имя приложения и почта для связи (требование hh.ru) | `JobRadar/0.1 (you@example.com)` |
| `HH_ACCESS_TOKEN` | Токен приложения hh.ru | — |
| `HH_MAX_PAGES` | Сколько страниц выдачи (по 100 вакансий) обходить на слово | `5` |
| `HH_SEARCH_PERIOD_DAYS` | Искать вакансии за последние N дней | `1` |

### Токен hh.ru

Без токена поиск вакансий в API hh.ru упирается в капчу и отвечает `403`.

1. Зарегистрируйте приложение на [dev.hh.ru](https://dev.hh.ru) (после одобрения появятся `client_id` и `client_secret`).
2. Скопируйте токен приложения со страницы [dev.hh.ru/admin](https://dev.hh.ru/admin).
3. Укажите его в `.env` как `HH_ACCESS_TOKEN`.

## Roadmap

- [x] Асинхронное подключение к PostgreSQL, модели и миграции Alembic
- [x] CRUD API подписок с пагинацией и repository-слоем
- [x] Схема БД для дедупликации уведомлений
- [x] Асинхронный клиент API hh.ru (httpx, ретраи, таймауты) и сохранение через `INSERT … ON CONFLICT DO NOTHING`
- [x] Юнит-тесты клиента hh.ru и разбора ответа (pytest, respx)
- [ ] Периодический опрос через Celery + Redis + Celery Beat
- [ ] Telegram-бот на aiogram 3 (`/subscribe python 200000`)
- [ ] Интеграционные тесты API и репозиториев на тестовой БД (httpx.AsyncClient)
- [ ] Учёт валюты при сравнении зарплаты с `min_salary`
- [ ] Линтеры и типизация: ruff, mypy, pre-commit
- [ ] Dockerfile для приложения и CI в GitHub Actions
