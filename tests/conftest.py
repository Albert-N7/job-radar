"""Общая настройка тестов.

Тесты делятся на два вида:
- юнит-тесты — без сети и БД, работают всегда;
- тесты с фикстурой `session` — ходят в настоящий PostgreSQL, потому что проверяют сам SQL.
  Для них создается ОТДЕЛЬНАЯ база job_radar_test: рабочие данные тесты не трогают.
  Если PostgreSQL не запущен, эти тесты пропускаются (а в CI — падают).
"""

import asyncio
import os
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

TEST_DB_NAME = "job_radar_test"

# Настройки читаются при импорте app.config, поэтому переменные задаем ДО импорта приложения.
# У переменных окружения приоритет выше, чем у .env.
if not Path(".env").exists():  # например, в CI
    for key, value in {
        "DB_HOST": "localhost",
        "DB_PORT": "5432",
        "DB_USER": "test",
        "DB_PASS": "test",
    }.items():
        os.environ.setdefault(key, value)
os.environ["DB_NAME"] = TEST_DB_NAME
os.environ["TELEGRAM_BOT_TOKEN"] = ""  # тесты никогда не пишут в настоящий Telegram
os.environ["API_KEY"] = TEST_API_KEY = "test-api-key"

import asyncpg  # noqa: E402
from sqlalchemy import text  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

import app.models  # noqa: E402, F401 — регистрирует все таблицы в Base.metadata
from app.config import settings  # noqa: E402
from app.database import Base  # noqa: E402


async def _prepare_database() -> None:
    connection = await asyncpg.connect(
        host=settings.DB_HOST,
        port=settings.DB_PORT,
        user=settings.DB_USER,
        password=settings.DB_PASS,
        database="postgres",
        timeout=5,
    )
    try:
        if not await connection.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", TEST_DB_NAME):
            await connection.execute(f'CREATE DATABASE "{TEST_DB_NAME}"')
    finally:
        await connection.close()

    engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    await engine.dispose()


@pytest.fixture(scope="session")
def database() -> None:
    """Один раз за запуск создает чистую тестовую базу."""
    assert settings.DB_NAME == TEST_DB_NAME  # страховка: таблицы ниже удаляются
    try:
        asyncio.run(_prepare_database())
    except (OSError, TimeoutError) as exc:
        # В CI база обязана быть: молча пропущенные тесты выглядели бы как успех
        if os.environ.get("CI"):
            pytest.fail(f"PostgreSQL недоступен: {exc}")
        pytest.skip(f"PostgreSQL недоступен: {exc}")


@pytest.fixture
async def session_maker(database) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    async with engine.begin() as conn:
        tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
        await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture
async def session(session_maker) -> AsyncIterator[AsyncSession]:
    async with session_maker() as session:
        yield session
