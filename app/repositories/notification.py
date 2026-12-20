from collections.abc import Sequence
from datetime import timedelta

from sqlalchemy import exists, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.currency_rate import CurrencyRate
from app.models.notification import SentNotification
from app.models.subscription import Subscription
from app.models.vacancy import Vacancy
from app.models.vacancy_keyword import VacancyKeyword
from app.repositories.currency import CURRENCY_RATE_JOIN, salary_in_rub


class NotificationRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def pending_for(
        self, subscription: Subscription, *, limit: int, fresh_days: int
    ) -> tuple[Sequence[Vacancy], int]:
        """Вакансии, которые пора отправить по подписке (свежие первыми), и сколько их всего.

        Вакансия подходит, если:
        1. источник нашел ее по ключевому слову подписки;
        2. она свежая: опубликована не раньше чем за fresh_days дней до создания подписки.
           Иначе новый подписчик получил бы сразу весь архив;
        3. зарплата не ниже min_salary: в другой валюте она пересчитывается в рубли по курсу ЦБ.
           Вакансии без зарплаты или в валюте без известного курса не отбрасываем: на Хабре зарплаты
           нет никогда, и такой фильтр оставил бы пользователя почти без вакансий;
        4. ее еще не присылали В ЭТОТ ЧАТ — в том числе по другой подписке: вакансия, найденная
           и по "python", и по "fastapi", придет один раз.
        """
        already_sent = exists(
            select(SentNotification.id)
            .join(Subscription, Subscription.id == SentNotification.subscription_id)
            .where(
                SentNotification.vacancy_id == Vacancy.id,
                Subscription.telegram_chat_id == subscription.telegram_chat_id,
            )
            # Явно указываем внешнюю таблицу, чтобы подзапрос ссылался на Vacancy снаружи
            .correlate(Vacancy)
        )
        fresh_since = subscription.created_at - timedelta(days=fresh_days)

        query = (
            select(Vacancy)
            .join(VacancyKeyword, VacancyKeyword.vacancy_id == Vacancy.id)
            .where(
                VacancyKeyword.keyword == subscription.keyword,
                func.coalesce(Vacancy.published_at, Vacancy.created_at) >= fresh_since,
                ~already_sent,
            )
        )
        if subscription.min_salary is not None:
            salary = salary_in_rub()
            query = query.outerjoin(CurrencyRate, CURRENCY_RATE_JOIN).where(
                or_(salary.is_(None), salary >= subscription.min_salary)
            )

        total = await self.session.scalar(select(func.count()).select_from(query.subquery()))
        vacancies = await self.session.scalars(
            query.order_by(Vacancy.published_at.desc().nulls_last(), Vacancy.id.desc()).limit(limit)
        )
        return vacancies.all(), total or 0

    async def mark_sent(self, subscription_id: int, vacancy_ids: list[int]) -> None:
        if not vacancy_ids:
            return
        await self.session.execute(
            insert(SentNotification)
            .values([{"subscription_id": subscription_id, "vacancy_id": vacancy_id} for vacancy_id in vacancy_ids])
            .on_conflict_do_nothing()
        )
        await self.session.commit()
