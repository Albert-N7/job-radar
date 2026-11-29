from collections.abc import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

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
