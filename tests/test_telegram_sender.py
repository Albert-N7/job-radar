from typing import cast

import pytest
from aiogram import Bot
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
)
from aiogram.methods import SendMessage

from app.services import telegram
from app.services.telegram import ChatUnavailableError, SendError, TelegramSender

METHOD = SendMessage(chat_id=1, text="hi")
RETRY = TelegramRetryAfter(method=METHOD, message="Too Many Requests", retry_after=7)


class FakeBot:
    """Отдает заранее заданные ответы: исключение — бросает, None — успех."""

    def as_bot(self) -> Bot:
        # TelegramSender ждет Bot; заглушке хватает одного метода send_message
        return cast(Bot, self)

    def __init__(self, *outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    async def send_message(self, chat_id, text):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if outcome:
            raise outcome


@pytest.fixture(autouse=True)
def pauses(monkeypatch):
    """Паузы не ждем по-настоящему, а записываем."""
    recorded = []

    async def fake_sleep(seconds):
        recorded.append(seconds)

    monkeypatch.setattr("app.services.telegram.asyncio.sleep", fake_sleep)
    return recorded


async def test_waits_as_long_as_telegram_asks(pauses):
    bot = FakeBot(RETRY, None)
    await TelegramSender(bot.as_bot()).send(1, "hi")
    assert bot.calls == 2
    assert pauses[0] == 7


async def test_gives_up_after_several_rate_limits():
    bot = FakeBot(RETRY, RETRY, RETRY)
    with pytest.raises(SendError):
        await TelegramSender(bot.as_bot()).send(1, "hi")
    assert bot.calls == telegram.MAX_SEND_ATTEMPTS


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (TelegramForbiddenError(method=METHOD, message="bot was blocked by the user"), ChatUnavailableError),
        (TelegramBadRequest(method=METHOD, message="Bad Request: chat not found"), ChatUnavailableError),
        (TelegramBadRequest(method=METHOD, message="Bad Request: can't parse entities"), SendError),
        (TelegramNetworkError(method=METHOD, message="timeout"), SendError),
    ],
)
async def test_errors_are_translated(error, expected):
    with pytest.raises(expected):
        await TelegramSender(FakeBot(error).as_bot()).send(1, "hi")
