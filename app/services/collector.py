"""Сбор вакансий из всех источников в базу.

Как устроено:
1. Для каждой пары (источник, ключевое слово) вакансии скачиваются КОНКУРЕНТНО
   (asyncio.gather), а семафор ограничивает число одновременных запросов, чтобы не нагружать сайты.
2. Сохранение в БД идет ПОСЛЕДОВАТЕЛЬНО: одну AsyncSession нельзя использовать
   из нескольких корутин одновременно.
3. Сбой одной пары не останавливает остальные — ошибка попадает в отчет.

Функции не знают, кто их вызвал (CLI-команда или задача Celery):
источники и репозиторий передаются снаружи, поэтому их легко подменить в тестах.
"""

import asyncio
import logging
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import standalone_session
from app.repositories.subscription import SubscriptionRepository
from app.repositories.vacancy import VacancyRepository
from app.services.sources import (
    RetryingHttpClient,
    SourceError,
    VacancyData,
    VacancySource,
    build_sources,
)

logger = logging.getLogger(__name__)


class VacancyStore(Protocol):
    """Что нужно сборщику от хранилища. Подходит VacancyRepository и заглушка в тестах."""

    async def save_found(self, rows: list[dict[str, Any]], keyword: str) -> int: ...


@dataclass
class FetchResult:
    source: str
    keyword: str
    fetched: int = 0
    inserted: int = 0
    outdated: int = 0  # старше срока хранения — не сохранены
    error: str | None = None


@dataclass
class CollectResult:
    items: list[FetchResult] = field(default_factory=list)

    @property
    def total_fetched(self) -> int:
        return sum(r.fetched for r in self.items)

    @property
    def total_inserted(self) -> int:
        return sum(r.inserted for r in self.items)

    @property
    def has_errors(self) -> bool:
        return any(r.error for r in self.items)

    def to_dict(self) -> dict[str, Any]:
        """JSON-совместимый отчет — его Celery сохраняет как результат задачи."""
        return {
            "fetched": self.total_fetched,
            "inserted": self.total_inserted,
            "items": [asdict(item) for item in self.items],
        }


async def _fetch(
    source: VacancySource, keyword: str, semaphore: asyncio.Semaphore
) -> tuple[FetchResult, list[VacancyData]]:
    result = FetchResult(source=source.name, keyword=keyword)
    async with semaphore:
        try:
            vacancies = [vacancy async for vacancy in source.fetch(keyword)]
        except SourceError as exc:
            logger.error("%s / '%s': %s", source.name, keyword, exc)
            result.error = str(exc)
            return result, []
    result.fetched = len(vacancies)
    return result, vacancies


def is_outdated(vacancy: VacancyData, cutoff: datetime) -> bool:
    if vacancy.published_at is None:
        return False  # дата неизвестна — будем считать по дате сбора
    published = vacancy.published_at
    if published.tzinfo is None:  # RSS с часовым поясом "-0000" дает дату без пояса
        published = published.replace(tzinfo=UTC)
    return published < cutoff


async def collect_vacancies(
    *,
    sources: list[VacancySource],
    keywords: list[str],
    vacancy_repo: VacancyStore,
    concurrency: int = settings.COLLECT_CONCURRENCY,
    retention_days: int = settings.VACANCY_RETENTION_DAYS,
) -> CollectResult:
    semaphore = asyncio.Semaphore(concurrency)
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    fetched = await asyncio.gather(*(_fetch(source, keyword, semaphore) for keyword in keywords for source in sources))

    collect_result = CollectResult()
    for result, vacancies in fetched:
        # «Работа России» отдает и вакансии, созданные годы назад: их просто недавно редактировали.
        # Рассылке они не нужны (см. окно свежести), а очистка всё равно удалила бы их
        actual = [vacancy for vacancy in vacancies if not is_outdated(vacancy, cutoff)]
        result.outdated = len(vacancies) - len(actual)
        if actual:
            result.inserted = await vacancy_repo.save_found(
                [vacancy.as_row() for vacancy in actual], keyword=result.keyword
            )
        logger.info(
            "%s / '%s': получено %d, новых %d, устаревших %d",
            result.source,
            result.keyword,
            result.fetched,
            result.inserted,
            result.outdated,
        )
        collect_result.items.append(result)
    return collect_result


async def collect_for_subscriptions(
    session: AsyncSession,
    sources: list[VacancySource],
    keywords: list[str] | None = None,
) -> CollectResult:
    """Собирает вакансии по указанным словам или по уникальным словам всех подписок.

    Если на "python" подписаны 100 человек, запрос к каждому источнику всё равно будет один.
    """
    if keywords is None:
        keywords = await SubscriptionRepository(session).distinct_keywords()
    return await collect_vacancies(sources=sources, keywords=keywords, vacancy_repo=VacancyRepository(session))


async def run_collection(
    keywords: list[str] | None = None,
    source_names: list[str] | None = None,
    period_days: int | None = settings.SEARCH_PERIOD_DAYS,
) -> CollectResult:
    """Полный запуск сбора: своя сессия БД, HTTP-клиент и источники. Общий для CLI и Celery."""
    async with standalone_session() as session, RetryingHttpClient() as http:
        sources = build_sources(http, source_names, period_days=period_days)
        return await collect_for_subscriptions(session, sources, keywords)
