"""Фоновая задача рассылки уведомлений в Telegram. Запускается после каждого сбора."""

import asyncio
import logging
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from app.config import settings
from app.services.notifier import run_notifications
from app.tasks.celery_app import celery_app
from app.tasks.locks import redis_lock

logger = logging.getLogger(__name__)

NOTIFY_LOCK_TIMEOUT_SECONDS = 600


@celery_app.task(
    name="app.tasks.notify.send_notifications_task",
    autoretry_for=(SQLAlchemyError, OSError),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_jitter=True,
    max_retries=3,
)
def send_notifications_task() -> dict[str, Any]:
    if not settings.telegram_enabled:
        return {"status": "skipped", "reason": "Не задан TELEGRAM_BOT_TOKEN"}

    # Две рассылки одновременно прислали бы одни и те же вакансии дважды
    with redis_lock("send_notifications", NOTIFY_LOCK_TIMEOUT_SECONDS) as acquired:
        if not acquired:
            logger.info("Рассылка уже выполняется — запуск пропущен")
            return {"status": "skipped", "reason": "Рассылка уже выполняется"}
        result = asyncio.run(run_notifications())

    logger.info(
        "Рассылка завершена: сообщений %d, вакансий %d, ошибок %d",
        result.messages,
        result.vacancies,
        result.failed,
    )
    return {"status": "ok", **result.to_dict()}
