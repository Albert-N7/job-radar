"""Регулярные служебные задачи: курсы валют и очистка старых вакансий."""

import asyncio
import logging
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from app.services.currency import CurrencyRatesError, update_currency_rates
from app.services.maintenance import delete_outdated_vacancies
from app.tasks.celery_app import celery_app

logger = logging.getLogger(__name__)


@celery_app.task(
    name="app.tasks.maintenance.update_currency_rates_task",
    autoretry_for=(CurrencyRatesError, SQLAlchemyError, OSError),
    retry_backoff=60,  # сайт ЦБ лежит обычно недолго: паузы 1, 2, 4 минуты
    retry_backoff_max=600,
    max_retries=3,
)
def update_currency_rates_task() -> dict[str, Any]:
    return {"status": "ok", "currencies": asyncio.run(update_currency_rates())}


@celery_app.task(
    name="app.tasks.maintenance.cleanup_vacancies_task",
    autoretry_for=(SQLAlchemyError, OSError),
    retry_backoff=True,
    max_retries=3,
)
def cleanup_vacancies_task() -> dict[str, Any]:
    return {"status": "ok", "deleted": asyncio.run(delete_outdated_vacancies())}
