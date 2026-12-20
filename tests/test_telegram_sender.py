from typing import Any, cast

import pytest
from aiogram import Bot
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramNetworkError,
    TelegramRetryAfter,
)
from aiogram.methods import GetUpdates, Response, SendMessage
from pydantic import SecretStr

from app.services import telegram
from app.services.telegram import (
    ChatUnavailableError,
    RetryOnNetworkError,
    SendError,
    TelegramSender,
    create_bot,
)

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


# Настоящий объект Bot: сетевую сессию он открывает только при первом запросе, а запросов тут нет
BOT = Bot(token="1:test")


def flaky_request(failures: int):
    """make_request, который первые `failures` раз падает с сетевой ошибкой."""
    calls = []

    async def make_request(bot, method):
        calls.append(method)
        if len(calls) <= failures:
            raise TelegramNetworkError(method=method, message="Cannot connect to host api.telegram.org:443")
        return Response[Any](ok=True, result="sent")

    return make_request, calls


async def test_network_errors_are_retried(pauses):
    make_request, calls = flaky_request(failures=2)
    middleware = RetryOnNetworkError(attempts=3, delay=1)
    response = await middleware(make_request, bot=BOT, method=METHOD)
    assert response.result == "sent"
    assert len(calls) == 3
    assert pauses == [1, 2]  # пауза растет с каждой попыткой


async def test_network_error_is_raised_after_last_attempt():
    make_request, calls = flaky_request(failures=3)
    with pytest.raises(TelegramNetworkError):
        await RetryOnNetworkError(attempts=3)(make_request, bot=BOT, method=METHOD)
    assert len(calls) == 3


async def test_polling_is_not_retried_by_middleware():
    make_request, calls = flaky_request(failures=1)
    with pytest.raises(TelegramNetworkError):
        await RetryOnNetworkError()(make_request, bot=BOT, method=GetUpdates())
    assert len(calls) == 1


async def test_bot_uses_retry_middleware(monkeypatch):
    monkeypatch.setattr("app.config.settings.TELEGRAM_BOT_TOKEN", SecretStr("1:test"))
    bot = create_bot()
    assert any(isinstance(middleware, RetryOnNetworkError) for middleware in bot.session.middleware)
    await bot.session.close()
