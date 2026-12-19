"""Бот целиком: обновление Telegram → диспетчер → обработчик → PostgreSQL → ответ.

Вместо сети — FakeTelegram: запоминает, какие методы Bot API вызвал бот.
"""

from datetime import UTC, datetime

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage
from aiogram.types import Update

from app.bot import middlewares
from app.bot.__main__ import create_dispatcher
from app.bot.handlers import DeleteSubscription
from app.bot.parsing import parse_subscribe_args
from app.config import settings
from app.repositories.subscription import SubscriptionRepository

CHAT = 100


class FakeTelegram(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls = []

    async def make_request(self, bot, method, timeout=None):  # noqa: ASYNC109 — сигнатура задана aiogram
        self.calls.append(method)
        return True

    async def close(self):
        pass

    async def stream_content(self, *args, **kwargs):
        yield b""

    @property
    def last_text(self) -> str | None:
        return next(c.text for c in reversed(self.calls) if isinstance(c, SendMessage | EditMessageText))


@pytest.fixture(scope="module")
def dispatcher():
    return create_dispatcher()  # роутер можно подключить к диспетчеру только один раз


@pytest.fixture
def telegram():
    return FakeTelegram()


@pytest.fixture
def send(dispatcher, telegram, session_maker, monkeypatch):
    """Отправляет боту сообщение или нажатие кнопки от имени пользователя."""
    monkeypatch.setattr(middlewares, "async_session_maker", session_maker)
    bot = Bot(token="1:test", session=telegram)

    async def _send(text: str | None = None, *, button: str | None = None, chat: int = CHAT, kind: str = "private"):
        user = {"id": chat, "is_bot": False, "first_name": "Test"}
        message = {
            "message_id": 1,
            "date": int(datetime.now(UTC).timestamp()),
            "chat": {"id": chat, "type": kind},
            "from": user,
            "text": text or "список",
        }
        if button is None:
            update = {"update_id": 1, "message": message}
        else:
            update = {
                "update_id": 1,
                "callback_query": {
                    "id": "1",
                    "from": user,
                    "chat_instance": "1",
                    "message": message,
                    "data": button,
                },
            }
        await dispatcher.feed_update(bot, Update.model_validate(update))

    return _send


@pytest.fixture
def repo(session):
    return SubscriptionRepository(session)


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ("python", ("python", None)),
        ("python 200000", ("python", 200_000)),
        ("python 200 000", ("python", 200_000)),
        ("python 200k", ("python", 200_000)),
        ("Python   backend 150К", ("Python backend", 150_000)),
        ("java 17", ("java 17", None)),  # версия, а не зарплата
        ("java 17 200000", ("java 17", 200_000)),
        ("200000", ("200000", None)),
        ("python 999999999999", ("python 999999999999", None)),
    ],
)
def test_parse_subscribe_args(args, expected):
    assert parse_subscribe_args(args) == expected


async def test_subscribe_creates_subscription(send, telegram, repo):
    await send("/subscribe Python 200000")
    [subscription], total = await repo.paginate(telegram_chat_id=CHAT)
    assert total == 1
    assert (subscription.keyword, subscription.min_salary) == ("python", 200_000)
    assert "«python» от 200 000 ₽" in telegram.last_text


async def test_repeated_subscribe_changes_salary_of_same_subscription(send, telegram, repo):
    await send("/subscribe python 200000")
    await send("/subscribe python 300000")
    [subscription], total = await repo.paginate(telegram_chat_id=CHAT)
    assert (total, subscription.id, subscription.min_salary) == (1, 1, 300_000)
    assert "обновил" in telegram.last_text


@pytest.mark.parametrize("command", ["/subscribe", "/subscribe a", "/subscribe " + "a" * 101])
async def test_invalid_subscribe_is_explained(send, telegram, repo, command):
    await send(command)
    assert (await repo.paginate())[1] == 0
    assert len(telegram.calls) == 1


async def test_subscription_limit(send, telegram, repo, monkeypatch):
    monkeypatch.setattr(settings, "MAX_SUBSCRIPTIONS_PER_CHAT", 1)
    await send("/subscribe python")
    await send("/subscribe go")
    assert "не больше 1" in telegram.last_text
    await send("/subscribe python 100000")  # изменить существующую можно и на лимите
    await send("/subscribe go", chat=CHAT + 1)  # у другого чата свой лимит
    assert (await repo.paginate())[1] == 2


async def test_list_shows_only_own_subscriptions(send, telegram, repo):
    await repo.create("python", CHAT, None)
    await repo.create("secret", CHAT + 1, None)
    await send("/list")
    assert "python" in telegram.last_text and "secret" not in telegram.last_text
    assert len(telegram.calls[-1].reply_markup.inline_keyboard) == 1


async def test_delete_button(send, telegram, repo):
    subscription = await repo.create("python", CHAT, None)
    await send(button=DeleteSubscription(subscription_id=subscription.id).pack())
    assert (await repo.paginate())[1] == 0
    assert any(isinstance(call, AnswerCallbackQuery) for call in telegram.calls)
    assert "Подписок пока нет" in telegram.last_text


async def test_cannot_delete_someone_elses_subscription(send, repo):
    foreign = await repo.create("python", CHAT + 1, None)
    await send(button=DeleteSubscription(subscription_id=foreign.id).pack())
    assert (await repo.paginate())[1] == 1


async def test_start_restores_subscriptions_after_unblocking(send, telegram, repo):
    await repo.create("python", CHAT, None)
    await repo.set_active_for_chat(CHAT, False)
    await send("/start")
    assert len(await repo.list_active()) == 1
    assert "снова работают" in telegram.last_text


async def test_bot_is_silent_in_groups(send, telegram):
    await send("просто разговор", kind="group")
    assert telegram.calls == []
    await send("просто разговор")
    assert "/help" in telegram.last_text
