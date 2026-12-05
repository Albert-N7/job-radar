"""Реестр источников вакансий."""

from app.config import settings
from app.services.sources.base import SourceError, VacancyData, VacancySource
from app.services.sources.habr import HabrCareerSource
from app.services.sources.http import RetryingHttpClient
from app.services.sources.trudvsem import TrudvsemSource

SOURCES: dict[str, type[VacancySource]] = {
    HabrCareerSource.name: HabrCareerSource,
    TrudvsemSource.name: TrudvsemSource,
}


def build_sources(
    http: RetryingHttpClient,
    names: list[str] | None = None,
    *,
    max_pages: int = settings.SOURCE_MAX_PAGES,
    period_days: int | None = settings.SEARCH_PERIOD_DAYS,
) -> list[VacancySource]:
    """Создает адаптеры источников по их кодам (по умолчанию — из настроек VACANCY_SOURCES)."""
    names = names if names is not None else settings.enabled_sources
    unknown = [name for name in names if name not in SOURCES]
    if unknown:
        raise ValueError(f"Неизвестные источники: {', '.join(unknown)}. Доступны: {', '.join(SOURCES)}")
    return [SOURCES[name](http, max_pages=max_pages, period_days=period_days) for name in names]


__all__ = [
    "SOURCES",
    "RetryingHttpClient",
    "SourceError",
    "VacancyData",
    "VacancySource",
    "build_sources",
]
