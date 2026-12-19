"""Рассылка новых вакансий подписчикам.

Гарантия доставки — "хотя бы один раз" (at-least-once): сначала отправляем, потом записываем
в sent_notifications. Если процесс упадет ровно между этими шагами, сообщение придет повторно.
Обратный порядок терял бы вакансии, а повтор — меньшее зло. "Ровно один раз" здесь недостижимо:
Telegram и наша БД не участвуют в одной транзакции.
"""

import logging
from dataclasses import asdict, dataclass
from typing import Protocol

from app.config import settings
from app.database import standalone_session
from app.repositories.notification import NotificationRepository
from app.repositories.subscription import SubscriptionRepository
from app.services.formatting import format_digest
from app.services.telegram import ChatUnavailableError, SendError, TelegramSender, create_bot

logger = logging.getLogger(__name__)


class MessageSender(Protocol):
    """Что нужно рассылке от мессенджера. В тестах вместо Telegram — простая заглушка."""

    async def send(self, chat_id: int, text: str) -> None: ...


@dataclass
class NotifyResult:
    messages: int = 0  # отправлено сообщений
    vacancies: int = 0  # вакансий в них
    failed: int = 0  # не отправлено, повторим в следующий раз
    deactivated_chats: int = 0  # пользователь заблокировал бота

    def to_dict(self) -> dict:
        return asdict(self)


async def send_notifications(
    *,
    subscription_repo: SubscriptionRepository,
    notification_repo: NotificationRepository,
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

        vacancies, total = await notification_repo.pending_for(
            subscription, limit=batch_size, fresh_days=fresh_days
        )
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
