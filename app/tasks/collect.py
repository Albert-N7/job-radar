"""Фоновая задача сбора вакансий.

Ключевые моменты:
- Celery синхронный, а сборщик асинхронный — запускаем его через asyncio.run().
- Блокировка в Redis: если прошлый сбор еще идет (или его запустили вручную через API),
  новый запуск пропускается, а не идет параллельно.
- Временные сбои БД (база перезапускается) — автоматический повтор с нарастающей паузой.
- После сбора ставится в очередь рассылка. Это отдельная задача: сбой Telegram
  не заставит заново скачивать вакансии.
"""

import asyncio
import logging
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.services.collector import run_collection
from app.tasks.celery_app import celery_app
from app.tasks.locks import redis_lock
from app.tasks.notify import send_notifications_task

logger = logging.getLogger(__name__)


@celery_app.task(
    name="app.tasks.collect.collect_vacancies_task",
    autoretry_for=(SQLAlchemyError, OSError),  # БД недоступна или соединение оборвалось
    retry_backoff=True,  # паузы 1, 2, 4... секунд
    retry_backoff_max=300,
    retry_jitter=True,  # случайный разброс, чтобы повторы разных задач не совпадали
    max_retries=3,
)
def collect_vacancies_task(
    keywords: list[str] | None = None,
    sources: list[str] | None = None,
) -> dict[str, Any]:
    with redis_lock("collect_vacancies", settings.COLLECT_LOCK_TIMEOUT_SECONDS) as acquired:
        if not acquired:
            logger.info("Сбор вакансий уже выполняется — запуск пропущен")
            return {"status": "skipped", "reason": "Сбор уже выполняется"}
        result = asyncio.run(run_collection(keywords, sources))

    logger.info("Сбор завершен: получено %d, новых %d", result.total_fetched, result.total_inserted)
    # Даже если новых вакансий нет: с прошлого раза могли остаться неотправленные
    if settings.telegram_enabled:
        send_notifications_task.delay()
    return {"status": "ok", **result.to_dict()}
