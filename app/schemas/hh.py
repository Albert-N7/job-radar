"""Pydantic-схемы ответа API hh.ru (GET /vacancies).

Описываем только нужные нам поля. extra="ignore" — остальные поля hh.ru (их десятки)
молча отбрасываются, поэтому появление новых полей в API ничего не сломает.
"""

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class HHBaseModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class HHSalary(HHBaseModel):
    # "from" — зарезервированное слово Python, поэтому поле называется from_, а в JSON — "from"
    from_: int | None = Field(None, alias="from")
    to: int | None = None
    currency: str | None = None
    gross: bool | None = None


class HHEmployer(HHBaseModel):
    name: str | None = None


class HHVacancyItem(HHBaseModel):
    id: str
    name: str
    alternate_url: str  # ссылка на вакансию на сайте hh.ru
    published_at: datetime | None = None
    employer: HHEmployer | None = None
    # По документации поле salary устарело (deprecated), актуальное — salary_range.
    # Читаем оба: salary_range приоритетнее, salary — запасной вариант.
    salary_range: HHSalary | None = None
    salary: HHSalary | None = None

    @property
    def effective_salary(self) -> HHSalary | None:
        return self.salary_range or self.salary

    def to_vacancy_data(self) -> dict:
        """Преобразует ответ hh.ru в поля нашей модели Vacancy."""
        salary = self.effective_salary
        return {
            "hh_id": self.id,
            "title": self.name[:255],
            "company": ((self.employer.name if self.employer else None) or "Не указана")[:255],
            "salary_from": salary.from_ if salary else None,
            "salary_to": salary.to if salary else None,
            "salary_currency": salary.currency if salary else None,
            "url": self.alternate_url[:500],
            "published_at": self.published_at,
        }


class HHSearchResponse(HHBaseModel):
    items: list[HHVacancyItem]
    found: int  # сколько всего вакансий найдено
    page: int
    pages: int  # сколько всего страниц доступно
    per_page: int
