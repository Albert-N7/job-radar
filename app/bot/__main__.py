"""Запуск бота: uv run python -m app.bot

Long polling: бот сам спрашивает у Telegram новые сообщения. В отличие от вебхуков,
не нужны домен, HTTPS и открытый порт — работает и с домашнего компьютера.
Одновременно может работать только ОДИН экземпляр бота с этим токеном.
"""

import asyncio
import logging
import sys

from aiogram import Dispatcher
from aiogram.exceptions import TelegramUnauthorizedError
from aiogram.types import BotCommand

from app.bot.handlers import router
from app.bot.middlewares import RepositoryMiddleware
from app.config import settings
from app.database import engine
from app.services.telegram import create_bot

COMMANDS = [
    BotCommand(command="subscribe", description="Подписаться: /subscribe python 200000"),
    BotCommand(command="list", description="Мои подписки"),
    BotCommand(command="help", description="Справка"),
]


def create_dispatcher() -> Dispatcher:
    dispatcher = Dispatcher()
    middleware = RepositoryMiddleware()
    dispatcher.message.middleware(middleware)
    dispatcher.callback_query.middleware(middleware)
    dispatcher.include_router(router)
    return dispatcher


async def main() -> None:
    dispatcher = create_dispatcher()
    try:
        async with create_bot() as bot:
            await bot.set_my_commands(COMMANDS)  # меню команд в интерфейсе Telegram
            await dispatcher.start_polling(bot)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if not settings.telegram_enabled:
        sys.exit("Не задан TELEGRAM_BOT_TOKEN: получите токен у @BotFather и добавьте его в .env")
    try:
        asyncio.run(main())
    except TelegramUnauthorizedError:
        sys.exit("Telegram не принял токен: проверьте TELEGRAM_BOT_TOKEN в .env")
