# Job Radar

Асинхронный backend-сервис для мониторинга IT-вакансий. Пользователь создаёт подписку
(ключевое слово, минимальная зарплата, Telegram-чат), а сервис периодически собирает вакансии
из нескольких источников — [Хабр Карьера](https://career.habr.com) и [Работа России](https://trudvsem.ru) —
и присылает в Telegram новые подходящие, не повторяя уже отправленные.

[![CI](https://github.com/Albert-N7/job-radar/actions/workflows/ci.yml/badge.svg)](https://github.com/Albert-N7/job-radar/actions/workflows/ci.yml)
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
| Telegram-бот | aiogram 3 (long polling) |
| База данных | PostgreSQL 16, SQLAlchemy 2.0 (async, asyncpg), Alembic |
| Конфигурация | pydantic-settings, `.env` |
| Фоновые задачи | Celery, Celery Beat, Redis (брокер, результаты, распределённая блокировка) |
| Инфраструктура | Docker, Docker Compose |
| Менеджер зависимостей | [uv](https://docs.astral.sh/uv/) |
| Источники вакансий | Хабр Карьера (RSS/XML, defusedxml), Работа России (открытый JSON API) |
| HTTP-клиент | httpx (async), ретраи с экспоненциальной задержкой |
| Тесты | pytest, pytest-asyncio, respx, httpx.AsyncClient; SQL проверяется на настоящем PostgreSQL |
| Качество кода | ruff (линтер и форматтер), mypy в строгом режиме, pre-commit, GitHub Actions |

## Архитектура

```mermaid
flowchart LR
    client([Клиент]) --> api[FastAPI API]
    user([Пользователь Telegram]) <--> bot[Бот, aiogram]
    api --> db[(PostgreSQL)]
    bot --> db
    api -- "POST /collect" --> redis[(Redis: очередь)]
    beat[Celery Beat: расписание] --> redis
    redis --> worker[Celery worker: сбор и рассылка]
    worker <--> db
    worker -- сбор --> sources[Хабр Карьера, Работа России]
    worker -- "новые вакансии" --> user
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
├── services/         # Бизнес-логика: сборщик, рассылка, тексты сообщений
│   └── sources/      # Адаптеры источников: общий интерфейс, Хабр, Работа России
├── bot/              # Telegram-бот: команды, разбор аргументов, middleware
├── tasks/            # Celery: приложение, расписание, задачи сбора и рассылки
└── cli.py            # Консольные команды (python -m app.cli)
migrations/           # Миграции Alembic
tests/                # Юнит-тесты и тесты на PostgreSQL (pytest)
.github/workflows/    # CI: ruff, mypy, тесты, миграции, сборка образа
```

## Ключевые решения

- **Зарплата в любой валюте.** Курсы ЦБ РФ (`currency_rates`) обновляет задача Celery: сразу после старта воркера
  и затем каждые 6 часов. Одно SQL-выражение `salary_in_rub()` пересчитывает зарплату в рубли и для рассылки,
  и для фильтра `/vacancies`. Деньги хранятся в `Numeric`, а не `float`.
- **Срок хранения вакансий.** Сборщик не сохраняет вакансии старше `VACANCY_RETENTION_DAYS`, а раз в сутки задача удаляет
  устаревшие; связи и журнал отправок удаляются каскадом. «Работа России» отдаёт и вакансии, созданные годы назад:
  их просто недавно редактировали.
- **Ключ для REST API.** `/subscriptions` и `/collect` требуют заголовок `X-API-Key`; ключ сравнивается
  за постоянное время (`secrets.compare_digest`). Без `API_KEY` в настройках эти эндпоинты выключены:
  открытый по умолчанию API опаснее неработающего. Пользователи управляют подписками через бота.

- **Защита от дубликатов на уровне БД.** Уникальность подписки обеспечивает
  `UniqueConstraint(keyword, telegram_chat_id)`, а API ловит `IntegrityError` и отвечает `409 Conflict`.
  Проверка через `SELECT` перед `INSERT` не спасает от гонки при параллельных запросах — ограничение в БД спасает.
- **Нормализация ввода.** Ключевое слово приводится к нижнему регистру и обрезается
  (`"  Python "` → `python`), поэтому одинаковые подписки не плодятся из-за регистра.
- **Доставка «хотя бы один раз».** Сообщение сначала отправляется, затем записывается в `sent_notifications`.
  Если процесс упадёт ровно между этими шагами, вакансия придёт повторно, но не потеряется. «Ровно один раз» недостижимо:
  Telegram и БД не участвуют в одной транзакции. Вакансия, подходящая под две подписки одного чата, приходит один раз.
- **Связь вакансии с поисковым словом.** Хабр находит вакансии по навыкам, и слова «python» в названии может не быть.
  Поэтому сборщик запоминает, по какому слову нашлась вакансия (`vacancy_keywords`), а рассылка подбирает их одним SQL-запросом.
- **Рассылка — отдельная задача Celery.** Её ставит в очередь задача сбора. Сбой Telegram не заставит заново скачивать вакансии.
- **Лимиты и блокировки Telegram.** На `429` бот ждёт столько, сколько просит Telegram. Если пользователь заблокировал бота,
  его подписки выключаются (`is_active`), а команда `/start` включает их обратно.
- **Проверка владельца.** Перед удалением по кнопке бот сверяет, что подписка принадлежит этому чату: id в кнопке можно подделать.
- **Подключаемые источники (паттерн Adapter).** Каждый сайт отдаёт данные по-своему: Хабр — RSS (XML),
  Работа России — JSON. Адаптер приводит их к единому `VacancyData`, а сборщик работает с общим интерфейсом
  `VacancySource` и не знает деталей. Новый источник — это один класс; включаются они настройкой `VACANCY_SOURCES`.
- **Уникальность по паре `(source, external_id)`.** Номера вакансий уникальны только внутри своего сайта,
  поэтому ограничение в БД стоит на пару. Миграция переименовывает старую колонку `hh_id`, а не пересоздаёт её — данные не теряются.
- **Идемпотентный сбор.** Вакансии сохраняются через `INSERT … ON CONFLICT (source, external_id) DO NOTHING RETURNING id`:
  повторный запуск ничего не дублирует, а `RETURNING` показывает, сколько вакансий действительно новые.
- **Конкурентная загрузка.** Пары «источник × ключевое слово» скачиваются параллельно (`asyncio.gather`),
  семафор ограничивает число одновременных запросов. В БД пишем последовательно: одну `AsyncSession`
  нельзя использовать из нескольких корутин сразу.
- **Устойчивость к сбоям.** Таймауты, повторы с экспоненциальной задержкой и учётом `Retry-After` только для временных
  ошибок (сеть, `429`, `5xx`); `4xx` не повторяются. Сбой одного источника не останавливает остальные.
- **Безопасный разбор XML.** RSS разбирается через `defusedxml` — защита от атак вида «billion laughs» и внешних сущностей.
- **Один запрос на ключевое слово.** Сборщик ходит в источники по уникальным ключевым словам подписок,
  а не по каждой подписке.
- **Фоновый сбор по расписанию.** Celery Beat раз в `COLLECT_INTERVAL_MINUTES` ставит задачу в очередь Redis,
  worker её выполняет. Задача подтверждается после выполнения (`acks_late`): если worker упадёт, она вернётся в очередь —
  это безопасно, потому что сбор идемпотентен. Устаревшие запуски «протухают» (`expires`) и не копятся.
- **Распределённая блокировка.** Перед сбором задача берёт блокировку в Redis: если предыдущий сбор ещё идёт,
  новый запуск пропускается, а не выполняется параллельно. Блокировка видна всем воркерам и снимается сама по таймауту,
  если worker упал.
- **Async-код внутри синхронного Celery.** Задача запускает асинхронный сборщик через `asyncio.run()` и на каждый запуск
  создаёт свой engine БД с `NullPool`: соединения asyncpg привязаны к циклу событий, а каждый `asyncio.run()` создаёт новый.
- **Асинхронная операция в API.** `POST /collect/` не ждёт минутный сбор, а отвечает `202 Accepted` с id задачи;
  статус — через `GET /collect/{task_id}`. Эндпоинты объявлены через `def`: синхронные вызовы Celery выполняются в пуле потоков
  и не блокируют цикл событий.
- **Зависимости через протоколы.** Сборщику и рассылке нужен не конкретный `VacancyRepository`, а «что-то с методом
  `save_found`» (`typing.Protocol`). Настоящий репозиторий и заглушка в тестах подходят без наследования, а mypy это проверяет.
- **Repository-слой.** Роуты не содержат SQL — его можно переиспользовать в фоновом воркере и подменять в тестах.
- **Честный health check.** `/health` возвращает `503`, если база недоступна, — это пригодится для Docker healthcheck и мониторинга.
- **Секреты вне репозитория.** И приложение, и `docker-compose.yml` читают учётные данные из `.env`; в Git лежит только шаблон `.env.example`.

## Быстрый старт

Нужны [Docker](https://www.docker.com/products/docker-desktop/) и [uv](https://docs.astral.sh/uv/getting-started/installation/).

```bash
git clone https://github.com/Albert-N7/job-radar.git
cd job-radar
cp .env.example .env        # и при желании поменять пароль
```

### Telegram-бот

1. Напишите [@BotFather](https://t.me/BotFather) команду `/newbot` и получите токен.
2. Добавьте его в `.env`: `TELEGRAM_BOT_TOKEN=...`. Файл `.env` не попадает в Git; токен нельзя публиковать.
3. Запустите проект одним из способов ниже и отправьте своему боту `/start`.

| Команда | Что делает |
|---|---|
| `/subscribe python` | Подписаться на вакансии по слову |
| `/subscribe python 200000` | То же с минимальной зарплатой (можно `200 000` или `200k`); повтор меняет зарплату |
| `/list` | Мои подписки с кнопками удаления |
| `/help` | Справка |

Зарплата в другой валюте пересчитывается в рубли по курсу ЦБ. Вакансии без указанной зарплаты
или в валюте, для которой курса нет, приходят всегда.
Без токена API и сбор работают, уведомления выключены, а контейнер `bot` перезапускается с подсказкой в логе.

### Вариант 1: всё в Docker

```bash
docker compose up -d --build
```

Поднимутся PostgreSQL, Redis, применятся миграции (сервис `migrate`), запустятся API, Celery worker, Celery Beat и бот.
Сбор вакансий пойдёт по расписанию — каждые `COLLECT_INTERVAL_MINUTES` минут по ключевым словам подписок.

```bash
docker compose logs -f worker beat    # смотреть, как идёт сбор
```

### Вариант 2: инфраструктура в Docker, приложение локально (для разработки)

```bash
uv sync
docker compose up -d db redis
uv run python -m alembic upgrade head

uv run python -m uvicorn app.main:app --reload                                 # API
uv run python -m celery -A app.tasks.celery_app worker --pool=solo -l info     # worker
uv run python -m celery -A app.tasks.celery_app beat -l info                   # расписание
uv run python -m app.bot                                                       # Telegram-бот
```

> На Windows worker запускается с `--pool=solo`: стандартный prefork-пул Celery там не работает.
> Форма `python -m ...` используется намеренно: `uv run alembic` и `uv run celery` могут падать на Windows,
> если в пути к проекту есть не-ASCII символы (например, кириллица в имени пользователя).

### Сбор вручную

```bash
uv run python -m app.cli collect                     # все источники, слова из подписок
uv run python -m app.cli collect -k python           # по конкретному слову
uv run python -m app.cli collect -s habr --days 7    # один источник, за неделю
```

Или через API — задача уйдёт в очередь Celery:

```bash
curl -X POST http://127.0.0.1:8000/collect/ -H "X-API-Key: <ключ>" -H "Content-Type: application/json" -d '{"keywords": ["python"]}'
curl -H "X-API-Key: <ключ>" http://127.0.0.1:8000/collect/<task_id>
```

Служебные команды (в Docker их выполняют задачи по расписанию):

```bash
uv run python -m app.cli rates      # обновить курсы валют ЦБ
uv run python -m app.cli cleanup    # удалить вакансии старше VACANCY_RETENTION_DAYS
```

### Тесты

```bash
uv run python -m pytest
```

Тесты SQL-запросов, REST API и бота используют отдельную базу `job_radar_test`, она создаётся автоматически.
Если PostgreSQL не запущен, эти тесты пропускаются; в CI они в этом случае падают.

### Качество кода

```bash
uv run pre-commit install           # один раз: проверки будут запускаться перед каждым коммитом
uv run pre-commit run --all-files   # прогнать все проверки вручную
uv run ruff check --fix             # линтер
uv run ruff format                  # форматирование
uv run python -m mypy               # проверка типов
```

Перед коммитом pre-commit запускает ruff, mypy и проверяет, что `uv.lock` соответствует `pyproject.toml`
и что в коде нет токена Telegram-бота. На каждый push GitHub Actions повторяет эти проверки, запускает тесты
на PostgreSQL, проверяет миграции (применение, откат и соответствие моделям) и собирает Docker-образ.

После запуска API:
- API: http://127.0.0.1:8000
- Swagger UI: http://127.0.0.1:8000/docs

## API

`/subscriptions` и `/collect` требуют заголовок `X-API-Key` со значением `API_KEY` из `.env`
(в Swagger UI — кнопка **Authorize**). `/health` и `/vacancies` открыты.

| Метод | Путь | Описание |
|---|---|---|
| `GET` | `/health` | Состояние сервиса и подключения к БД |
| `POST` | `/subscriptions/` | Создать подписку (`409`, если такая уже есть) |
| `GET` | `/subscriptions/` | Список с пагинацией (`limit`, `offset`) и фильтром по `telegram_chat_id` |
| `GET` | `/subscriptions/{id}` | Получить подписку |
| `PATCH` | `/subscriptions/{id}` | Частично обновить (например, `min_salary`) |
| `DELETE` | `/subscriptions/{id}` | Удалить подписку |
| `GET` | `/vacancies/` | Собранные вакансии: поиск по названию (`search`), источник (`source`), `min_salary` в рублях с учётом валюты, пагинация |
| `POST` | `/collect/` | Запустить сбор в фоне (`202 Accepted` + `task_id`); тело необязательно: `keywords`, `sources` |
| `GET` | `/collect/{task_id}` | Статус задачи сбора и отчёт: сколько получено и сколько новых |

Пример:

```bash
curl -X POST http://127.0.0.1:8000/subscriptions/ \
  -H "X-API-Key: <ключ>" \
  -H "Content-Type: application/json" \
  -d '{"keyword": "Python", "min_salary": 200000, "telegram_chat_id": 123456789}'
```

```json
{
  "keyword": "python",
  "min_salary": 200000,
  "id": 1,
  "telegram_chat_id": 123456789,
  "is_active": true,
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
| `VACANCY_SOURCES` | Включённые источники через запятую | `habr,trudvsem` |
| `SOURCE_MAX_PAGES` | Сколько страниц выдачи обходить на слово в каждом источнике | `3` |
| `SEARCH_PERIOD_DAYS` | Брать вакансии за последние N дней (Работа России фильтрует по дате изменения) | `1` |
| `HTTP_USER_AGENT` | Как сервис представляется сайтам | `JobRadar/0.1` |
| `REDIS_URL` | Адрес Redis (брокер Celery) | `redis://localhost:6379/0` |
| `COLLECT_INTERVAL_MINUTES` | Как часто запускать сбор по расписанию | `15` |
| `COLLECT_LOCK_TIMEOUT_SECONDS` | Время жизни блокировки сбора | `1800` |
| `TRUDVSEM_TIMEOUT_SECONDS` | Таймаут запроса к «Работе России»: её API бывает очень медленным | `90` |
| `VACANCY_RETENTION_DAYS` | Сколько дней хранить вакансии | `30` |
| `API_KEY` | Ключ для `/subscriptions` и `/collect`; пусто — они выключены | — |
| `TELEGRAM_BOT_TOKEN` | Токен бота от @BotFather; пусто — бот и уведомления выключены | — |
| `NOTIFY_BATCH_SIZE` | Сколько вакансий присылать за раз по подписке (до 15) | `10` |
| `NOTIFY_FRESH_DAYS` | Новому подписчику присылать вакансии не старше N дней | `3` |
| `MAX_SUBSCRIPTIONS_PER_CHAT` | Сколько подписок может быть у одного чата | `10` |

## Источники вакансий

| Источник | Как получаем | Зарплата | Особенности |
|---|---|---|---|
| [Хабр Карьера](https://career.habr.com) | Официальная RSS-лента, 50 вакансий на страницу | текстом в описании («От 50 000 ₽ до 60 000 ₽»), примерно у трети вакансий | Почти только IT-вакансии |
| [Работа России](https://trudvsem.ru) | Открытый API портала, до 100 вакансий на страницу | числами, валюта | Есть фильтр по дате; много не-IT вакансий |

> hh.ru не используется: с 15 декабря 2025 года его API для соискателей закрыт,
> доступ выдаётся только приложениям для работодателей.

## Roadmap

- [x] Асинхронное подключение к PostgreSQL, модели и миграции Alembic
- [x] CRUD API подписок с пагинацией и repository-слоем
- [x] Схема БД для дедупликации уведомлений
- [x] Подключаемые источники вакансий: Хабр Карьера (RSS) и Работа России (API)
- [x] Конкурентный идемпотентный сбор через `INSERT … ON CONFLICT DO NOTHING`, CLI-команда
- [x] Юнит-тесты HTTP-клиента, источников и сборщика (pytest, respx)
- [x] Периодический сбор через Celery + Redis + Celery Beat с распределённой блокировкой
- [x] Ручной запуск сбора через API (`202 Accepted` + статус задачи)
- [x] Dockerfile и запуск всего стека через Docker Compose
- [x] Telegram-бот на aiogram 3 и рассылка новых вакансий
- [x] Тесты подбора вакансий и команд бота на настоящем PostgreSQL
- [x] Интеграционные тесты REST API (httpx.AsyncClient)
- [x] Учёт валюты при сравнении зарплаты с `min_salary` (курсы ЦБ РФ)
- [x] Линтеры и типизация: ruff, mypy (strict), pre-commit
- [x] CI в GitHub Actions
- [x] Ключ для REST API (`X-API-Key`)
- [x] Срок хранения и очистка старых вакансий
- [x] Dependabot: ежемесячные обновления зависимостей и actions
- [ ] Структурированные логи и метрики (Prometheus)
- [ ] Деплой на VPS
