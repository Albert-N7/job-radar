from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool

from app.config import settings

# 1. Асинхронный "движок" для связи с базой. echo управляется через DEBUG в .env
engine = create_async_engine(settings.DATABASE_URL, echo=settings.DEBUG)

# 2. Фабрика сессий (через нее мы делаем запросы)
async_session_maker = async_sessionmaker(engine, expire_on_commit=False)


# 3. Базовый класс, от которого наследуются все наши таблицы (модели)
class Base(DeclarativeBase):
    pass


# 4. Зависимость (Dependency) для FastAPI — выдает сессию БД на каждый запрос и сама закрывает ее
async def get_db() -> AsyncGenerator[AsyncSession, None]:
    async with async_session_maker() as session:
        yield session


@asynccontextmanager
async def standalone_session() -> AsyncIterator[AsyncSession]:
    """Сессия для кода вне FastAPI: CLI-команд и задач Celery.

    Почему не глобальный engine: каждый asyncio.run() создает НОВЫЙ цикл событий,
    а соединения asyncpg привязаны к циклу, в котором были открыты. Пул глобального
    engine хранил бы соединения от уже закрытого цикла, и следующая задача Celery упала бы
    с "attached to a different loop". Поэтому на каждый запуск — свой engine без пула (NullPool),
    который закрывается в конце.
    """
    run_engine = create_async_engine(settings.DATABASE_URL, echo=settings.DEBUG, poolclass=NullPool)
    try:
        async with async_sessionmaker(run_engine, expire_on_commit=False)() as session:
            yield session
    finally:
        await run_engine.dispose()
