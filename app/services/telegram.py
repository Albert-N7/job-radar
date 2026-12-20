"""Отправка сообщений в Telegram через aiogram."""

import asyncio
import logging

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.session.middlewares.base import BaseRequestMiddleware, NextRequestMiddlewareType
from aiogram.client.telegram import TelegramAPIServer
from aiogram.enums import ParseMode
from aiogram.exceptions import (
    TelegramAPIError,
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
)
from aiogram.methods import GetUpdates, Response, TelegramMethod
from aiogram.methods.base import TelegramType
from aiogram.types import LinkPreviewOptions

from app.config import settings

logger = logging.getLogger(__name__)

# Telegram разрешает боту около 30 сообщений в секунду суммарно — идем с запасом
SEND_INTERVAL_SECONDS = 0.05
MAX_SEND_ATTEMPTS = 3


class SendError(Exception):
    """Сообщение не отправлено (сеть, лимиты, ошибка Telegram). Можно повторить позже."""


class ChatUnavailableError(Exception):
    """Писать в этот чат бесполезно: бот заблокирован или чата не существует."""


class RetryOnNetworkError(BaseRequestMiddleware):
    """Повторяет запрос к Telegram, если он не дошел из-за сети (обрыв, не удалось подключиться).

    Middleware сессии aiogram оборачивает КАЖДЫЙ запрос к Bot API: и ответы бота пользователю,
    и рассылку. Без него один сорвавшийся запрос превращается в «Что-то пошло не так».
    Если ответ потерялся уже после того, как Telegram принял запрос, сообщение может прийти дважды —
    это меньшее зло, чем потерянный ответ.
    """

    def __init__(self, attempts: int = 3, delay: float = 1.0) -> None:
        self.attempts = attempts
        self.delay = delay

    async def __call__(
        self,
        make_request: NextRequestMiddlewareType[TelegramType],
        bot: Bot,
        method: TelegramMethod[TelegramType],
    ) -> Response[TelegramType]:
        for attempt in range(1, self.attempts + 1):
            try:
                return await make_request(bot, method)
            except TelegramNetworkError as exc:
                # getUpdates диспетчер повторяет сам, со своей нарастающей паузой
                if attempt == self.attempts or isinstance(method, GetUpdates):
                    raise
                pause = self.delay * attempt
                logger.warning("Telegram недоступен (%s: %s), повтор через %.0f c", type(method).__name__, exc, pause)
                await asyncio.sleep(pause)
        raise AssertionError("unreachable")  # pragma: no cover


def create_bot() -> Bot:
    session = AiohttpSession(api=TelegramAPIServer.from_base(settings.TELEGRAM_API_URL))
    session.middleware(RetryOnNetworkError())
    return Bot(
        token=settings.TELEGRAM_BOT_TOKEN.get_secret_value(),
        session=session,
        default=DefaultBotProperties(
            parse_mode=ParseMode.HTML,
            link_preview=LinkPreviewOptions(is_disabled=True),
        ),
    )


class TelegramSender:
    """Прячет детали Telegram: наружу выходят только SendError и ChatUnavailableError."""

    def __init__(self, bot: Bot) -> None:
        self.bot = bot

    async def send(self, chat_id: int, text: str) -> None:
        for attempt in range(1, MAX_SEND_ATTEMPTS + 1):
            try:
                await self.bot.send_message(chat_id, text)
            except TelegramRetryAfter as exc:
                # Telegram сам говорит, сколько ждать. Не слушаться нельзя: бота ограничат надолго
                if attempt == MAX_SEND_ATTEMPTS:
                    raise SendError(f"превышен лимит сообщений: {exc}") from exc
                logger.warning("Лимит Telegram: пауза %s c", exc.retry_after)
                await asyncio.sleep(exc.retry_after)
            except TelegramForbiddenError as exc:
                raise ChatUnavailableError(str(exc)) from exc
            except TelegramBadRequest as exc:
                if "chat not found" in str(exc).lower():
                    raise ChatUnavailableError(str(exc)) from exc
                raise SendError(str(exc)) from exc
            except TelegramAPIError as exc:  # сеть, 5xx и прочее
                raise SendError(str(exc)) from exc
            else:
                await asyncio.sleep(SEND_INTERVAL_SECONDS)
                return
