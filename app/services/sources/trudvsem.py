"""Работа России (trudvsem.ru) — открытый API портала, ключ не нужен.

Пример: https://opendata.trudvsem.ru/api/v1/vacancies?text=python&limit=100&offset=0
Особенности источника:
- offset — это НОМЕР СТРАНИЦЫ, а не сдвиг; limit — размер страницы (до 100);
- modifiedFrom — фильтр по дате изменения вакансии;
- зарплата числами salary_min / salary_max, где 0 означает «не указано»;
- валюта строкой вида «руб.»; за последней страницей results приходит пустым ({}).
"""

from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, time, timedelta, timezone
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.config import settings
from app.services.sources.base import SourceError, VacancyData, VacancySource
from app.services.sources.http import HttpRequestError

TRUDVSEM_URL = "https://opendata.trudvsem.ru/api/v1/vacancies"
PAGE_SIZE = 100
MOSCOW_TZ = timezone(timedelta(hours=3))


# --- Схемы ответа API (только нужные поля, остальные игнорируются) ---


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class TrudvsemCompany(_Model):
    name: str | None = None


class TrudvsemVacancy(_Model):
    id: str
    job_name: str = Field(alias="job-name")
    vac_url: str
    company: TrudvsemCompany | None = None
    salary_min: int | None = None
    salary_max: int | None = None
    currency: str | None = None
    creation_date: date | None = Field(None, alias="creation-date")

    def to_data(self) -> VacancyData:
        return VacancyData(
            source=TrudvsemSource.name,
            external_id=self.id,
            title=self.job_name,
            company=(self.company.name if self.company else None) or "Не указана",
            url=self.vac_url,
            salary_from=self.salary_min or None,  # 0 → «не указано»
            salary_to=self.salary_max or None,
            salary_currency=normalize_currency(self.currency),
            # API отдает только дату публикации — берем начало дня по Москве
            published_at=(datetime.combine(self.creation_date, time.min, MOSCOW_TZ) if self.creation_date else None),
        )


class TrudvsemItem(_Model):
    vacancy: TrudvsemVacancy


class TrudvsemResults(_Model):
    vacancies: list[TrudvsemItem] = []


class TrudvsemMeta(_Model):
    total: int = 0


class TrudvsemResponse(_Model):
    meta: TrudvsemMeta = TrudvsemMeta()
    results: TrudvsemResults = TrudvsemResults()


def normalize_currency(value: str | None) -> str | None:
    """«руб.» → RUB (код по ISO 4217), прочее — без кавычек и точек.

    RUR — устаревший код рубля (до деноминации 1998 года), его тоже приводим к RUB.
    """
    if not value:
        return None
    cleaned = value.strip("«»\"'. ").lower()
    if cleaned.startswith("руб") or cleaned in ("rub", "rur"):
        return "RUB"
    return cleaned.upper()[:10] or None


class TrudvsemSource(VacancySource):
    name = "trudvsem"

    async def fetch(self, keyword: str) -> AsyncIterator[VacancyData]:
        params: dict[str, Any] = {"text": keyword, "limit": PAGE_SIZE}
        if self.period_days:
            since = datetime.now(UTC) - timedelta(days=self.period_days)
            params["modifiedFrom"] = since.strftime("%Y-%m-%dT%H:%M:%SZ")

        for page in range(self.max_pages):
            try:
                response = await self.http.get(
                    TRUDVSEM_URL, params={**params, "offset": page}, request_timeout=settings.TRUDVSEM_TIMEOUT_SECONDS
                )
                data = TrudvsemResponse.model_validate(response.json())
            except HttpRequestError as exc:
                raise SourceError(f"Работа России: {exc}") from exc
            except (ValueError, ValidationError) as exc:  # не JSON или неожиданная структура
                raise SourceError(f"Работа России: неожиданный формат ответа: {exc}") from exc

            for item in data.results.vacancies:
                yield item.vacancy.to_data()

            if not data.results.vacancies or (page + 1) * PAGE_SIZE >= data.meta.total:
                break
