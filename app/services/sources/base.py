"""Общий интерфейс источника вакансий.

Каждый сайт (Хабр Карьера, Работа России...) отдает данные в своем формате: RSS, JSON и т.д.
Адаптер источника (паттерн Adapter) приводит их к единому виду VacancyData,
поэтому сборщик работает со всеми источниками одинаково и не знает их деталей.
Добавить новый источник = написать один класс-наследник VacancySource.
"""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import Any, ClassVar

from app.services.sources.http import RetryingHttpClient

# Предел колонки INTEGER в PostgreSQL: сумма больше этой уронила бы INSERT всей пачки вакансий
MAX_SALARY = 2**31 - 1


class SourceError(Exception):
    """Источник недоступен или вернул данные, которые не удалось разобрать."""


@dataclass(frozen=True, slots=True)
class VacancyData:
    """Вакансия в едином формате — ровно те поля, что хранятся в таблице vacancies."""

    source: str
    external_id: str  # id вакансии на сайте-источнике
    title: str
    company: str
    url: str
    salary_from: int | None = None
    salary_to: int | None = None
    salary_currency: str | None = None
    published_at: datetime | None = None

    def as_row(self) -> dict[str, Any]:
        """Строка для INSERT с обрезкой под размеры колонок."""
        row = asdict(self)
        row["title"] = self.title[:255]
        row["company"] = self.company[:255]
        row["url"] = self.url[:500]
        # Явный мусор (0, отрицательная, больше колонки) — то же, что «зарплата не указана»
        for field in ("salary_from", "salary_to"):
            if row[field] is not None and not 0 < row[field] <= MAX_SALARY:
                row[field] = None
        if row["salary_from"] is None and row["salary_to"] is None:
            row["salary_currency"] = None
        return row


class VacancySource(ABC):
    name: ClassVar[str]  # короткий код источника, хранится в vacancies.source

    def __init__(
        self,
        http: RetryingHttpClient,
        *,
        max_pages: int,
        period_days: int | None = None,
    ) -> None:
        self.http = http
        self.max_pages = max_pages
        # Брать вакансии за последние N дней. Источник без фильтра по дате игнорирует параметр:
        # дубликаты всё равно отсекает БД (ON CONFLICT DO NOTHING).
        self.period_days = period_days

    @abstractmethod
    def fetch(self, keyword: str) -> AsyncIterator[VacancyData]:
        """Отдает вакансии по ключевому слову (async generator), обходя страницы выдачи.

        При сбое сети или неожиданном формате ответа бросает SourceError.
        """
