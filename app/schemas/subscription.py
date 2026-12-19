from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class SubscriptionBase(BaseModel):
    keyword: str = Field(..., min_length=2, max_length=100, description="Ключевое слово для поиска")
    min_salary: int | None = Field(None, ge=0, description="Минимальная зарплата")

    @field_validator("keyword")
    @classmethod
    def normalize_keyword(cls, value: str) -> str:
        # "  Python " и "python" — это одна и та же подписка
        value = value.strip().lower()
        if len(value) < 2:
            raise ValueError("Ключевое слово должно содержать минимум 2 символа")
        return value


class SubscriptionCreate(SubscriptionBase):
    telegram_chat_id: int = Field(..., description="ID чата в Telegram")


class SubscriptionUpdate(BaseModel):
    """Частичное обновление (PATCH): все поля необязательны."""

    min_salary: int | None = Field(None, ge=0, description="Минимальная зарплата")


class SubscriptionResponse(SubscriptionBase):
    id: int
    telegram_chat_id: int
    is_active: bool
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
