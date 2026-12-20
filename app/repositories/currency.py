from decimal import Decimal

from sqlalchemy import case, func, literal
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.models.currency_rate import CurrencyRate
from app.models.vacancy import Vacancy


def salary_in_rub() -> ColumnElement[Decimal | None]:
    """SQL-выражение: верхняя граница зарплаты вакансии в рублях.

    NULL, если зарплата не указана или курс ее валюты неизвестен. Запрос, в котором оно используется,
    должен содержать .outerjoin(CurrencyRate, CURRENCY_RATE_JOIN): у рублевых вакансий курса в таблице нет.
    """
    # GREATEST в PostgreSQL пропускает NULL: для вилки берет верхнюю границу, для "от X" — сам X
    top_salary = func.greatest(Vacancy.salary_from, Vacancy.salary_to)
    rate = case((Vacancy.salary_currency == "RUB", literal(1)), else_=CurrencyRate.rub_per_unit)
    return top_salary * rate


CURRENCY_RATE_JOIN = CurrencyRate.code == Vacancy.salary_currency


class CurrencyRateRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def save(self, rates: dict[str, Decimal]) -> None:
        """Записывает курсы: новые валюты добавляет, известные обновляет (UPSERT)."""
        if not rates:
            return
        stmt = insert(CurrencyRate).values([{"code": code, "rub_per_unit": rate} for code, rate in rates.items()])
        await self.session.execute(
            stmt.on_conflict_do_update(
                index_elements=[CurrencyRate.code],
                # excluded — строка, которую пытались вставить
                set_={"rub_per_unit": stmt.excluded.rub_per_unit, "updated_at": func.now()},
            )
        )
        await self.session.commit()
