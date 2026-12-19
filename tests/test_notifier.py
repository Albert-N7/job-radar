"""Логика рассылки: репозитории и отправитель заменены заглушками, БД и сеть не нужны."""

from datetime import UTC, datetime

from app.models import Subscription, Vacancy
from app.services.notifier import send_notifications
from app.services.telegram import ChatUnavailableError, SendError


def subscription(id: int, chat_id: int, keyword: str = "python") -> Subscription:
    return Subscription(id=id, keyword=keyword, telegram_chat_id=chat_id, created_at=datetime.now(UTC))


def vacancy(id: int) -> Vacancy:
    return Vacancy(id=id, source="habr", title=f"V{id}", company="C", url="https://example.com")


class FakeSubscriptionRepository:
    def __init__(self, subscriptions):
        self.subscriptions = subscriptions
        self.deactivated: list[int] = []

    async def list_active(self):
        return self.subscriptions

    async def set_active_for_chat(self, telegram_chat_id: int, is_active: bool) -> int:
        assert is_active is False
        self.deactivated.append(telegram_chat_id)
        return 1


class FakeNotificationRepository:
    def __init__(self, pending: dict[int, list[Vacancy]]):
        self.pending = pending
        self.sent: dict[int, list[int]] = {}

    async def pending_for(self, subscription, *, limit, fresh_days):
        vacancies = self.pending.get(subscription.id, [])
        return vacancies[:limit], len(vacancies)

    async def mark_sent(self, subscription_id, vacancy_ids):
        self.sent[subscription_id] = vacancy_ids


class FakeSender:
    def __init__(self, errors: dict[int, Exception] | None = None):
        self.errors = errors or {}
        self.messages: list[tuple[int, str]] = []
        self.attempts: list[int] = []

    async def send(self, chat_id: int, text: str) -> None:
        self.attempts.append(chat_id)
        if chat_id in self.errors:
            raise self.errors[chat_id]
        self.messages.append((chat_id, text))


async def run(subscriptions, pending, errors=None, batch_size=10):
    subscription_repo = FakeSubscriptionRepository(subscriptions)
    notification_repo = FakeNotificationRepository(pending)
    sender = FakeSender(errors)
    result = await send_notifications(
        subscription_repo=subscription_repo,
        notification_repo=notification_repo,
        sender=sender,
        batch_size=batch_size,
        fresh_days=3,
    )
    return result, subscription_repo, notification_repo, sender


async def test_sends_one_digest_per_subscription_and_marks_as_sent():
    result, _, repo, sender = await run([subscription(1, 100), subscription(2, 200)], {1: [vacancy(10), vacancy(11)]})
    assert [chat for chat, _ in sender.messages] == [100]  # по второй подписке новостей нет
    assert "V10" in sender.messages[0][1] and "V11" in sender.messages[0][1]
    assert repo.sent == {1: [10, 11]}
    assert (result.messages, result.vacancies) == (1, 2)


async def test_marks_only_vacancies_included_in_message():
    _, _, repo, sender = await run([subscription(1, 100)], {1: [vacancy(i) for i in range(5)]}, batch_size=2)
    assert repo.sent == {1: [0, 1]}
    assert "Ещё 3" in sender.messages[0][1]


async def test_failed_message_is_not_marked_and_others_are_sent():
    result, _, repo, _ = await run(
        [subscription(1, 100), subscription(2, 200)],
        {1: [vacancy(10)], 2: [vacancy(10)]},
        errors={100: SendError("сеть")},
    )
    assert repo.sent == {2: [10]}  # первая уйдет при следующей рассылке
    assert (result.messages, result.failed) == (1, 1)


async def test_blocked_chat_is_deactivated_and_not_bothered_again():
    result, subscription_repo, repo, sender = await run(
        [subscription(1, 100), subscription(2, 100, "go")],
        {1: [vacancy(10)], 2: [vacancy(11)]},
        errors={100: ChatUnavailableError("blocked")},
    )
    assert sender.attempts == [100]  # вторую подписку того же чата даже не пробуем
    assert subscription_repo.deactivated == [100]
    assert repo.sent == {}
    assert result.deactivated_chats == 1
