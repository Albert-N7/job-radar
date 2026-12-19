from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class SentNotification(Base):
    """Журнал отправленных уведомлений.

    Нужен, чтобы воркер не присылал пользователю одну и ту же вакансию повторно:
    запись добавляется после успешной отправки, а при подборе вакансий для рассылки
    всё, что уже отправлено в этот чат, пропускается (см. NotificationRepository).
    """

    __tablename__ = "sent_notifications"
    __table_args__ = (
        UniqueConstraint("subscription_id", "vacancy_id", name="uq_notification_sub_vacancy"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # ondelete="CASCADE": удалили подписку — удаляется и ее история уведомлений
    subscription_id: Mapped[int] = mapped_column(
        ForeignKey("subscriptions.id", ondelete="CASCADE"), index=True
    )
    vacancy_id: Mapped[int] = mapped_column(ForeignKey("vacancies.id", ondelete="CASCADE"))
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
