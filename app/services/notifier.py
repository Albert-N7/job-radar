"""Рассылка новых вакансий подписчикам.

Гарантия доставки — "хотя бы один раз" (at-least-once): сначала отправляем, потом записываем
в sent_notifications. Если процесс упадет ровно между этими шагами, сообщение придет повторно.
Обратный порядок терял бы вакансии, а повтор — меньшее зло. "Ровно один раз" здесь недостижимо:
Telegram и наша БД не участвуют в одной транзакции.
"""

import logging
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Protocol

from app.config import settings
from app.database import standalone_session
from app.models import Subscription, Vacancy
from app.repositories.notification import NotificationRepository
from app.repositories.subscription import SubscriptionRepository
from app.services.formatting import format_digest
from app.services.telegram import ChatUnavailableError, SendError, TelegramSender, create_bot

logger = logging.getLogger(__name__)


# Протоколы описывают, ЧТО нужно рассылке, а не КТО это делает (принцип инверсии зависимостей).
# Настоящие репозитории и заглушки в тестах подходят без наследования: важны только методы.
class SubscriptionStore(Protocol):
    async def list_active(self) -> Sequence[Subscription]: ...

    async def set_active_for_chat(self, telegram_chat_id: int, is_active: bool) -> int: ...


class NotificationStore(Protocol):
    async def pending_for(
        self, subscription: Subscription, *, limit: int, fresh_days: int
    ) -> tuple[Sequence[Vacancy], int]: ...

    async def mark_sent(self, subscription_id: int, vacancy_ids: list[int]) -> None: ...


class MessageSender(Protocol):
    """Что нужно рассылке от мессенджера. В тестах вместо Telegram — простая заглушка."""

    async def send(self, chat_id: int, text: str) -> None: ...


@dataclass
class NotifyResult:
    messages: int = 0  # отправлено сообщений
    vacancies: int = 0  # вакансий в них
    failed: int = 0  # не отправлено, повторим в следующий раз
    deactivated_chats: int = 0  # пользователь заблокировал бота

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


async def send_notifications(
    *,
    subscription_repo: SubscriptionStore,
    notification_repo: NotificationStore,
    sender: MessageSender,
    batch_size: int = settings.NOTIFY_BATCH_SIZE,
    fresh_days: int = settings.NOTIFY_FRESH_DAYS,
) -> NotifyResult:
    result = NotifyResult()
    unavailable_chats: set[int] = set()

    for subscription in await subscription_repo.list_active():
        chat_id = subscription.telegram_chat_id
        if chat_id in unavailable_chats:
            continue

        vacancies, total = await notification_repo.pending_for(subscription, limit=batch_size, fresh_days=fresh_days)
        if not vacancies:
            continue

        try:
            await sender.send(chat_id, format_digest(subscription, vacancies, total))
        except ChatUnavailableError as exc:
            logger.info("Чат недоступен, выключаем его подписки: %s", exc)
            unavailable_chats.add(chat_id)
            await subscription_repo.set_active_for_chat(chat_id, False)
            result.deactivated_chats += 1
        except SendError as exc:
            # Не отмечаем как отправленное — попробуем при следующей рассылке
            logger.error("Подписка %s: сообщение не отправлено: %s", subscription.id, exc)
            result.failed += 1
        else:
            await notification_repo.mark_sent(subscription.id, [v.id for v in vacancies])
            result.messages += 1
            result.vacancies += len(vacancies)

    return result


async def run_notifications() -> NotifyResult:
    """Полный запуск рассылки: своя сессия БД и свой бот (см. standalone_session)."""
    async with standalone_session() as session, create_bot() as bot:
        return await send_notifications(
            subscription_repo=SubscriptionRepository(session),
            notification_repo=NotificationRepository(session),
            sender=TelegramSender(bot),
        )
