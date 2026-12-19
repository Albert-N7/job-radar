"""Repository — слой доступа к данным.

Роуты ничего не знают об SQL: они вызывают методы репозитория.
Плюсы: логику БД легко переиспользовать (например, в Celery-воркере) и подменять в тестах.
"""

from collections.abc import Sequence
from typing import Any, cast

from sqlalchemy import CursorResult, func, select, update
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

    async def get_by_keyword(self, telegram_chat_id: int, keyword: str) -> Subscription | None:
        return await self.session.scalar(
            select(Subscription).where(
                Subscription.telegram_chat_id == telegram_chat_id,
                Subscription.keyword == keyword,
            )
        )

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
        result = await self.session.scalars(query.order_by(Subscription.id).limit(limit).offset(offset))
        return result.all(), total or 0

    async def distinct_keywords(self) -> list[str]:
        """Уникальные ключевые слова активных подписок — по ним сборщик ходит в источники.

        Если на "python" подписаны 100 человек, запрос к каждому источнику всё равно будет один.
        """
        result = await self.session.scalars(
            select(Subscription.keyword).where(Subscription.is_active).distinct().order_by(Subscription.keyword)
        )
        return list(result.all())

    async def list_active(self) -> Sequence[Subscription]:
        """Подписки, по которым нужно слать уведомления."""
        result = await self.session.scalars(
            select(Subscription).where(Subscription.is_active).order_by(Subscription.id)
        )
        return result.all()

    async def set_active_for_chat(self, telegram_chat_id: int, is_active: bool) -> int:
        """Включает или выключает все подписки чата. Возвращает, сколько подписок изменилось."""
        # UPDATE возвращает CursorResult с rowcount, но в аннотациях SQLAlchemy этого не видно
        result = cast(
            CursorResult[Any],
            await self.session.execute(
                update(Subscription)
                .where(
                    Subscription.telegram_chat_id == telegram_chat_id,
                    Subscription.is_active != is_active,
                )
                .values(is_active=is_active)
            ),
        )
        await self.session.commit()
        return result.rowcount

    async def update(self, subscription: Subscription, **fields: Any) -> Subscription:
        for name, value in fields.items():
            setattr(subscription, name, value)
        await self.session.commit()
        await self.session.refresh(subscription)
        return subscription

    async def delete(self, subscription: Subscription) -> None:
        await self.session.delete(subscription)
        await self.session.commit()
