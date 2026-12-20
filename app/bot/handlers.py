"""Команды бота. Вся работа с БД — через тот же SubscriptionRepository, что и в REST API."""

import logging
from collections.abc import Sequence
from html import escape

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.filters.callback_data import CallbackData
from aiogram.types import (
    CallbackQuery,
    ErrorEvent,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.bot.parsing import parse_subscribe_args
from app.config import settings
from app.models.subscription import Subscription
from app.repositories.subscription import SubscriptionRepository
from app.schemas.subscription import SubscriptionCreate
from app.services.formatting import format_subscription

logger = logging.getLogger(__name__)
router = Router()

HELP_TEXT = (
    "Я слежу за вакансиями на Хабр Карьере и «Работе России» и присылаю новые.\n\n"
    "<b>Команды</b>\n"
    "/subscribe python — подписаться на вакансии по слову\n"
    "/subscribe python 200000 — то же, но с минимальной зарплатой. "
    "Этой же командой можно её изменить\n"
    "/list — мои подписки, там же можно удалить любую\n"
    "/help — эта справка\n\n"
    "Зарплату в долларах и других валютах сравниваю по курсу ЦБ. "
    "Если зарплата в вакансии не указана, я всё равно её пришлю."
)

ERROR_TEXT = "Что-то пошло не так. Попробуйте ещё раз чуть позже."


class DeleteSubscription(CallbackData, prefix="del"):
    """Данные кнопки "удалить": Telegram вернет их боту при нажатии."""

    subscription_id: int


def subscriptions_view(subscriptions: Sequence[Subscription]) -> tuple[str, InlineKeyboardMarkup | None]:
    if not subscriptions:
        return "Подписок пока нет. Добавьте первую: /subscribe python", None
    lines = [f"{i}. {format_subscription(s)}" for i, s in enumerate(subscriptions, start=1)]
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"Удалить «{s.keyword[:40]}»",
                    callback_data=DeleteSubscription(subscription_id=s.id).pack(),
                )
            ]
            for s in subscriptions
        ]
    )
    return "Ваши подписки:\n" + "\n".join(lines), keyboard


async def get_chat_subscriptions(repo: SubscriptionRepository, chat_id: int) -> tuple[Sequence[Subscription], int]:
    return await repo.paginate(telegram_chat_id=chat_id, limit=settings.MAX_SUBSCRIPTIONS_PER_CHAT)


@router.message(CommandStart())
async def start(message: Message, repo: SubscriptionRepository) -> None:
    # Пользователь мог заблокировать бота и вернуться — включаем его подписки обратно
    restored = await repo.set_active_for_chat(message.chat.id, True)
    text = f"Здравствуйте! {HELP_TEXT}"
    if restored:
        text += "\n\nВаши прежние подписки снова работают: /list"
    await message.answer(text)


@router.message(Command("help"))
async def show_help(message: Message) -> None:
    await message.answer(HELP_TEXT)


@router.message(Command("subscribe"))
async def subscribe(message: Message, command: CommandObject, repo: SubscriptionRepository) -> None:
    if not command.args:
        await message.answer("Напишите слово для поиска, например: /subscribe python 200000")
        return

    keyword, min_salary = parse_subscribe_args(command.args)
    try:
        # Та же схема, что и в API: одинаковая проверка и нормализация слова
        payload = SubscriptionCreate(keyword=keyword, min_salary=min_salary, telegram_chat_id=message.chat.id)
    except ValidationError:
        await message.answer("Слово для поиска должно быть длиной от 2 до 100 символов.")
        return

    # Раз пользователь пишет, бот не заблокирован: включаем подписки, если они были выключены
    await repo.set_active_for_chat(message.chat.id, True)

    # Повторная команда меняет зарплату, а не пересоздает подписку: вместе с подпиской
    # удалился бы журнал отправленного, и старые вакансии пришли бы еще раз
    existing = await repo.get_by_keyword(message.chat.id, payload.keyword)
    if existing:
        await repo.update(existing, min_salary=payload.min_salary)
        await message.answer(f"Такая подписка уже есть, обновил условия: {format_subscription(existing)}.")
        return

    _, total = await get_chat_subscriptions(repo, message.chat.id)
    if total >= settings.MAX_SUBSCRIPTIONS_PER_CHAT:
        await message.answer(
            f"Можно держать не больше {settings.MAX_SUBSCRIPTIONS_PER_CHAT} подписок. Удалите ненужную: /list"
        )
        return

    try:
        subscription = await repo.create(**payload.model_dump())
    except IntegrityError:
        # Две одинаковые команды пришли одновременно: от дубля защитило ограничение в БД
        await repo.session.rollback()
        await message.answer(f"Подписка на «{escape(payload.keyword)}» уже есть: /list")
        return

    await message.answer(
        f"Готово, подписка создана: {format_subscription(subscription)}.\n"
        f"Проверяю сайты каждые {settings.COLLECT_INTERVAL_MINUTES} мин. и пришлю новые вакансии сюда."
    )


@router.message(Command("list", "unsubscribe"))
async def list_subscriptions(message: Message, repo: SubscriptionRepository) -> None:
    subscriptions, _ = await get_chat_subscriptions(repo, message.chat.id)
    text, keyboard = subscriptions_view(subscriptions)
    await message.answer(text, reply_markup=keyboard)


@router.callback_query(DeleteSubscription.filter())
async def delete_subscription(
    callback: CallbackQuery, callback_data: DeleteSubscription, repo: SubscriptionRepository, bot: Bot
) -> None:
    # Сообщения с кнопкой может не быть (например, у кнопок под инлайн-результатами)
    if callback.message is None:
        await callback.answer()
        return
    chat_id = callback.message.chat.id
    subscription = await repo.get_by_id(callback_data.subscription_id)
    # Проверяем владельца: id в кнопке можно подделать и попытаться удалить чужую подписку (IDOR).
    # Чужая и несуществующая отвечают одинаково, чтобы не раскрывать, какие id существуют.
    if subscription is None or subscription.telegram_chat_id != chat_id:
        await callback.answer("Эта подписка уже удалена")
    else:
        await repo.delete(subscription)
        await callback.answer("Подписка удалена")

    subscriptions, _ = await get_chat_subscriptions(repo, chat_id)
    text, keyboard = subscriptions_view(subscriptions)
    # Старое сообщение (больше 48 часов) Telegram редактировать не дает — тогда шлем новое
    if isinstance(callback.message, Message):
        try:
            await callback.message.edit_text(text, reply_markup=keyboard)
        except TelegramBadRequest as exc:
            # Двойное нажатие: список уже обновлен, менять нечего
            if "message is not modified" not in str(exc):
                raise
    else:
        await bot.send_message(chat_id, text, reply_markup=keyboard)


@router.message(F.text)
async def unknown(message: Message) -> None:
    # В группах молчим: там бот видит и чужую переписку
    if message.chat.type == "private":
        await message.answer("Не понял команду. Список команд: /help")


@router.error()
async def on_error(event: ErrorEvent) -> bool:
    """Последний рубеж: ошибку — в лог, пользователю — понятный ответ вместо тишины."""
    logger.exception("Ошибка при обработке сообщения", exc_info=event.exception)
    message = event.update.message
    if message:
        await message.answer(ERROR_TEXT)
    elif event.update.callback_query:
        await event.update.callback_query.answer(ERROR_TEXT)
    return True
