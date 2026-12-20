"""Обслуживание базы: удаление устаревших вакансий."""

import logging
from datetime import UTC, datetime, timedelta

from app.config import settings
from app.database import standalone_session
from app.repositories.vacancy import VacancyRepository

logger = logging.getLogger(__name__)


async def delete_outdated_vacancies(retention_days: int = settings.VACANCY_RETENTION_DAYS) -> int:
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    async with standalone_session() as session:
        deleted = await VacancyRepository(session).delete_older_than(cutoff)
    logger.info("Удалено вакансий старше %d дней: %d", retention_days, deleted)
    return deleted
