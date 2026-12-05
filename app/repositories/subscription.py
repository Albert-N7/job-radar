"""Repository — слой доступа к данным.

Роуты ничего не знают об SQL: они вызывают методы репозитория.
Плюсы: логику БД легко переиспользовать (например, в Celery-воркере) и подменять в тестах.
"""

from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.subscription import Subscription


class SubscriptionRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(self, keyword: str, telegram_chat_id: int, min_salary: int | None) -> Subscription:
        subscription = Subscription(
            keyword=keyword,
            telegram_chat_id=telegram_chat_id,
            min_salary=min_salary,
        )
        self.session.add(subscription)
        await self.session.commit()
        await self.session.refresh(subscription)
        return subscription

    async def get_by_id(self, subscription_id: int) -> Subscription | None:
        return await self.session.get(Subscription, subscription_id)

    async def paginate(
        self,
        *,
        telegram_chat_id: int | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[Sequence[Subscription], int]:
        """Возвращает страницу подписок и общее количество (для пагинации)."""
        query = select(Subscription)
        count_query = select(func.count()).select_from(Subscription)
        if telegram_chat_id is not None:
            query = query.where(Subscription.telegram_chat_id == telegram_chat_id)
            count_query = count_query.where(Subscription.telegram_chat_id == telegram_chat_id)

        total = await self.session.scalar(count_query)
        result = await self.session.scalars(
            query.order_by(Subscription.id).limit(limit).offset(offset)
        )
        return result.all(), total or 0

    async def distinct_keywords(self) -> list[str]:
        """Уникальные ключевые слова всех подписок — по ним сборщик ходит в источники.

        Если на "python" подписаны 100 человек, запрос к каждому источнику всё равно будет один.
        """
        result = await self.session.scalars(
            select(Subscription.keyword).distinct().order_by(Subscription.keyword)
        )
        return list(result.all())

    async def update(self, subscription: Subscription, **fields) -> Subscription:
        for name, value in fields.items():
            setattr(subscription, name, value)
        await self.session.commit()
        await self.session.refresh(subscription)
        return subscription

    async def delete(self, subscription: Subscription) -> None:
        await self.session.delete(subscription)
        await self.session.commit()
