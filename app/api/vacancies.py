from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.repositories.vacancy import VacancyRepository
from app.schemas.common import Page
from app.schemas.vacancy import VacancyResponse

router = APIRouter(prefix="/vacancies", tags=["Vacancies"])


def get_repository(db: Annotated[AsyncSession, Depends(get_db)]) -> VacancyRepository:
    return VacancyRepository(db)


@router.get("/", response_model=Page[VacancyResponse])
async def list_vacancies(
    repo: Annotated[VacancyRepository, Depends(get_repository)],
    search: Annotated[str | None, Query(min_length=2, description="Поиск по названию")] = None,
    source: Annotated[str | None, Query(description="Источник: habr, trudvsem")] = None,
    min_salary: Annotated[int | None, Query(ge=0, description="Минимальная зарплата")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[VacancyResponse]:
    items, total = await repo.paginate(search=search, source=source, min_salary=min_salary, limit=limit, offset=offset)
    return Page[VacancyResponse](
        items=[VacancyResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )
