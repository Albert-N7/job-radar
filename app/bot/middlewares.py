from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject

from app.database import async_session_maker
from app.repositories.subscription import SubscriptionRepository


class RepositoryMiddleware(BaseMiddleware):
    """Открывает сессию БД на каждое сообщение и передает репозиторий в обработчик.

    Аналог Depends(get_db) из FastAPI. Бот живет в одном цикле событий,
    поэтому здесь подходит общий engine с пулом соединений.
    """

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        async with async_session_maker() as session:
            data["repo"] = SubscriptionRepository(session)
            return await handler(event, data)
