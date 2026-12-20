from collections.abc import Sequence
from datetime import datetime
from typing import Any, cast

from sqlalchemy import CursorResult, delete, func, literal, select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.currency_rate import CurrencyRate
from app.models.vacancy import Vacancy
from app.models.vacancy_keyword import VacancyKeyword
from app.repositories.currency import CURRENCY_RATE_JOIN, salary_in_rub

# asyncpg ограничивает число параметров в одном запросе (32767): 1000 строк × 9 колонок — с запасом
INSERT_CHUNK_SIZE = 1000


class VacancyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def save_found(self, rows: list[dict[str, Any]], keyword: str) -> int:
        """Сохраняет вакансии, найденные по слову keyword. Возвращает число новых вакансий.

        INSERT ... ON CONFLICT (source, external_id) DO NOTHING — идемпотентная операция:
        повторный сбор тех же вакансий ничего не дублирует и не падает с IntegrityError.
        RETURNING id возвращает только реально вставленные строки — так считаем новые.

        Связь "вакансия найдена по слову" сохраняется и для уже существующих вакансий:
        вакансия могла раньше найтись по "python", а теперь — по "fastapi".
        Всё в одной транзакции: вакансий без связи со словом не останется даже при сбое.
        """
        # Внутри одной пачки тоже могут быть дубли (одна вакансия на двух страницах выдачи):
        # PostgreSQL не позволит одному INSERT затронуть строку дважды — убираем их заранее.
        unique_rows = list({(row["source"], row["external_id"]): row for row in rows}.values())

        inserted = 0
        for start in range(0, len(unique_rows), INSERT_CHUNK_SIZE):
            chunk = unique_rows[start : start + INSERT_CHUNK_SIZE]
            stmt = (
                insert(Vacancy)
                .values(chunk)
                .on_conflict_do_nothing(index_elements=[Vacancy.source, Vacancy.external_id])
                .returning(Vacancy.id)
            )
            result = await self.session.execute(stmt)
            inserted += len(result.scalars().all())

            # INSERT ... SELECT: id вакансий берет сама БД, без лишней пересылки в Python
            found_ids = select(literal(keyword), Vacancy.id).where(
                tuple_(Vacancy.source, Vacancy.external_id).in_([(row["source"], row["external_id"]) for row in chunk])
            )
            await self.session.execute(
                insert(VacancyKeyword).from_select(["keyword", "vacancy_id"], found_ids).on_conflict_do_nothing()
            )
        await self.session.commit()
        return inserted

    async def delete_older_than(self, cutoff: datetime) -> int:
        """Удаляет вакансии, опубликованные (или, если дата неизвестна, собранные) раньше cutoff.

        Связи со словами и журнал отправок удаляются вместе с ними: у внешних ключей ON DELETE CASCADE.
        """
        result = cast(
            CursorResult[Any],
            await self.session.execute(
                delete(Vacancy).where(func.coalesce(Vacancy.published_at, Vacancy.created_at) < cutoff)
            ),
        )
        await self.session.commit()
        return result.rowcount

    async def paginate(
        self,
        *,
        search: str | None = None,
        source: str | None = None,
        min_salary: int | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[Sequence[Vacancy], int]:
        query = select(Vacancy)
        if search:
            # autoescape: "%" и "_" в запросе ищутся как обычные символы, а не как шаблоны LIKE
            query = query.where(Vacancy.title.icontains(search, autoescape=True))
        if source:
            query = query.where(Vacancy.source == source)
        if min_salary is not None:
            # Верхняя граница вилки в рублях не ниже порога. Здесь это явный фильтр,
            # поэтому вакансии без зарплаты и в валюте без курса не показываем
            query = query.outerjoin(CurrencyRate, CURRENCY_RATE_JOIN).where(salary_in_rub() >= min_salary)

        total = await self.session.scalar(select(func.count()).select_from(query.subquery()))
        result = await self.session.scalars(
            query.order_by(Vacancy.published_at.desc().nulls_last(), Vacancy.id.desc()).limit(limit).offset(offset)
        )
        return result.all(), total or 0
