from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Integer, String, UniqueConstraint, func, true
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Subscription(Base):
    __tablename__ = "subscriptions"
    # Защита от дубликатов на уровне БД: у одного чата не может быть двух одинаковых подписок.
    # В отличие от проверки через SELECT, это не ломается при одновременных запросах (race condition).
    __table_args__ = (
        UniqueConstraint("keyword", "telegram_chat_id", name="uq_subscription_keyword_chat"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    keyword: Mapped[str] = mapped_column(String(100), index=True)
    min_salary: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Обязательное поле: без chat_id некуда слать уведомления.
    # К тому же NULL != NULL, и UniqueConstraint не поймал бы дубликаты с пустым chat_id.
    telegram_chat_id: Mapped[int] = mapped_column(BigInteger, index=True)
    # False — пользователь заблокировал бота: не собираем и не шлем, но подписку не удаляем.
    # Когда он снова напишет боту /start, подписки включатся обратно.
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
