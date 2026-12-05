"""Сбор вакансий с hh.ru в базу.

Эта функция не знает, кто её вызвал: CLI-команда сейчас, Celery-задача на следующем этапе.
Поэтому сессия БД и клиент hh.ru передаются снаружи (dependency injection) —
так их легко подменить в тестах.
"""

import logging
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.subscription import SubscriptionRepository
from app.repositories.vacancy import VacancyRepository
from app.services.hh_client import HHAuthError, HHClient, HHClientError

logger = logging.getLogger(__name__)


@dataclass
class KeywordResult:
    keyword: str
    fetched: int = 0
    inserted: int = 0
    error: str | None = None


@dataclass
class CollectResult:
    keywords: list[KeywordResult] = field(default_factory=list)

    @property
    def total_fetched(self) -> int:
        return sum(k.fetched for k in self.keywords)

    @property
    def total_inserted(self) -> int:
        return sum(k.inserted for k in self.keywords)


async def collect_for_keyword(
    keyword: str,
    *,
    client: HHClient,
    vacancy_repo: VacancyRepository,
) -> KeywordResult:
    result = KeywordResult(keyword=keyword)
    batch: list[dict] = []

    async for item in client.iter_vacancies(keyword):
        batch.append(item.to_vacancy_data())
        result.fetched += 1
        if len(batch) >= 100:  # сохраняем пачками, а не по одной строке
            result.inserted += await vacancy_repo.bulk_insert_ignore_duplicates(batch)
            batch.clear()

    result.inserted += await vacancy_repo.bulk_insert_ignore_duplicates(batch)
    return result


async def collect_vacancies(
    session: AsyncSession,
    client: HHClient,
    keywords: list[str] | None = None,
) -> CollectResult:
    """Собирает вакансии по указанным ключевым словам или по всем подпискам."""
    if keywords is None:
        keywords = await SubscriptionRepository(session).distinct_keywords()

    vacancy_repo = VacancyRepository(session)
    result = CollectResult()

    for keyword in keywords:
        try:
            keyword_result = await collect_for_keyword(
                keyword, client=client, vacancy_repo=vacancy_repo
            )
        except HHAuthError:
            # Проблема с токеном касается всех запросов — продолжать бессмысленно
            raise
        except HHClientError as exc:
            # Сбой по одному слову не должен останавливать сбор по остальным
            logger.error("Не удалось собрать вакансии по '%s': %s", keyword, exc)
            keyword_result = KeywordResult(keyword=keyword, error=str(exc))

        logger.info(
            "'%s': получено %d, новых %d",
            keyword, keyword_result.fetched, keyword_result.inserted,
        )
        result.keywords.append(keyword_result)

    return result
