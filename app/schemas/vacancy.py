from datetime import datetime

from pydantic import BaseModel, ConfigDict


class VacancyResponse(BaseModel):
    id: int
    source: str
    external_id: str
    title: str
    company: str
    salary_from: int | None
    salary_to: int | None
    salary_currency: str | None
    url: str
    published_at: datetime | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
