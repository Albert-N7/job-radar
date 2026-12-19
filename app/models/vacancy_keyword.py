from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class VacancyKeyword(Base):
    """По какому ключевому слову источник нашел вакансию (связь многие-ко-многим).

    Искать слово в названии ненадежно: Хабр находит вакансию по навыкам, и слова "python"
    в заголовке может не быть. Поэтому запоминаем сам факт "найдена по слову X",
    и подписки сопоставляются с вакансиями через эту таблицу.
    """

    __tablename__ = "vacancy_keywords"

    # Составной первичный ключ: пара уникальна, отдельный id не нужен.
    # keyword стоит первым — индекс ключа сразу работает для поиска "все вакансии по слову".
    keyword: Mapped[str] = mapped_column(String(100), primary_key=True)
    vacancy_id: Mapped[int] = mapped_column(
        ForeignKey("vacancies.id", ondelete="CASCADE"), primary_key=True, index=True
    )
