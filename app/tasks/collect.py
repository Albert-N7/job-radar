"""Фоновая задача сбора вакансий.

Ключевые моменты:
- Celery синхронный, а сборщик асинхронный — запускаем его через asyncio.run().
- Распределенная блокировка в Redis: если прошлый сбор еще идет (или его запустили вручную
  через API), новый запуск пропускается, а не идет параллельно. Блокировка видна всем воркерам,
  даже на разных машинах, и снимается сама по таймауту, если воркер упал.
- Временные сбои БД (база перезапускается) — автоматический повтор с нарастающей паузой.
"""

import asyncio
import logging

import redis
from redis.exceptions import LockError
from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.services.collector import run_collection
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)

LOCK_KEY = "job_radar:lock:collect_vacancies"


def get_redis() -> redis.Redis:
    return redis.Redis.from_url(settings.REDIS_URL)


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
) -> dict:
    lock = get_redis().lock(LOCK_KEY, timeout=settings.COLLECT_LOCK_TIMEOUT_SECONDS)
    if not lock.acquire(blocking=False):
        logger.info("Сбор вакансий уже выполняется — запуск пропущен")
        return {"status": "skipped", "reason": "Сбор уже выполняется"}

    try:
        result = asyncio.run(run_collection(keywords, sources))
    finally:
        try:
            lock.release()
        except LockError:
            # Блокировка истекла раньше, чем закончился сбор: значит, таймаут слишком мал
            logger.warning("Блокировка сбора истекла до завершения — увеличьте COLLECT_LOCK_TIMEOUT_SECONDS")

    logger.info("Сбор завершен: получено %d, новых %d", result.total_fetched, result.total_inserted)
    return {"status": "ok", **result.to_dict()}
