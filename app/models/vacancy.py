from datetime import datetime

from sqlalchemy import DateTime, Integer, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Vacancy(Base):
    __tablename__ = "vacancies"
    # id уникален только внутри своего сайта: у Хабра и Работы России могут совпасть номера.
    # Поэтому уникальна пара (источник, внешний id). Этот же индекс ускоряет фильтр по source.
    __table_args__ = (
        UniqueConstraint("source", "external_id", name="uq_vacancy_source_external_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(20))  # habr, trudvsem
    external_id: Mapped[str] = mapped_column(String(100))  # id вакансии на сайте-источнике
    title: Mapped[str] = mapped_column(String(255))
    company: Mapped[str] = mapped_column(String(255))
    salary_from: Mapped[int | None] = mapped_column(Integer, nullable=True)
    salary_to: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Валюта зарплаты по ISO 4217 (RUB, USD, KZT...) — без нее сравнивать с min_salary некорректно
    salary_currency: Mapped[str | None] = mapped_column(String(10), nullable=True)
    url: Mapped[str] = mapped_column(String(500))
    # Дата публикации на сайте-источнике (created_at — это когда МЫ сохранили вакансию)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
