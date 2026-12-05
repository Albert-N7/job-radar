from collections.abc import Sequence

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.vacancy import Vacancy


class VacancyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def bulk_insert_ignore_duplicates(self, rows: list[dict]) -> int:
        """Сохраняет пачку вакансий одним запросом, пропуская уже существующие.

        INSERT ... ON CONFLICT (hh_id) DO NOTHING — идемпотентная операция:
        повторный сбор тех же вакансий ничего не дублирует и не падает с IntegrityError.
        RETURNING id возвращает только реально вставленные строки — так считаем новые.
        """
        if not rows:
            return 0
        # Внутри одной пачки тоже могут быть дубли (одна вакансия на двух страницах выдачи):
        # PostgreSQL не позволит одному INSERT затронуть строку дважды — убираем их заранее.
        unique_rows = list({row["hh_id"]: row for row in rows}.values())

        stmt = (
            insert(Vacancy)
            .values(unique_rows)
            .on_conflict_do_nothing(index_elements=[Vacancy.hh_id])
            .returning(Vacancy.id)
        )
        result = await self.session.execute(stmt)
        inserted = len(result.scalars().all())
        await self.session.commit()
        return inserted

    async def paginate(
        self,
        *,
        search: str | None = None,
        min_salary: int | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[Sequence[Vacancy], int]:
        query = select(Vacancy)
        if search:
            query = query.where(Vacancy.title.ilike(f"%{search}%"))
        if min_salary is not None:
            # Подходит, если верхняя (или единственная нижняя) граница вилки не ниже порога
            query = query.where(
                or_(Vacancy.salary_to >= min_salary, Vacancy.salary_from >= min_salary)
            )

        total = await self.session.scalar(select(func.count()).select_from(query.subquery()))
        result = await self.session.scalars(
            query.order_by(Vacancy.published_at.desc().nulls_last(), Vacancy.id.desc())
            .limit(limit)
            .offset(offset)
        )
        return result.all(), total or 0
