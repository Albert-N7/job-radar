from datetime import datetime
from decimal import Decimal

from sqlalchemy import DateTime, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class CurrencyRate(Base):
    """Курс валюты к рублю по данным ЦБ РФ. Нужен, чтобы сравнивать зарплату в долларах с min_salary в рублях."""

    __tablename__ = "currency_rates"

    code: Mapped[str] = mapped_column(String(10), primary_key=True)  # ISO 4217: USD, EUR, KZT...
    # Numeric, а не float: деньги нельзя хранить в двоичной дроби (0.1 + 0.2 != 0.3)
    rub_per_unit: Mapped[Decimal] = mapped_column(Numeric(18, 6))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
