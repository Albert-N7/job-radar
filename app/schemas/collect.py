from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.services.sources import SOURCES


class CollectRequest(BaseModel):
    keywords: list[str] | None = Field(
        None, min_length=1, max_length=20, description="Ключевые слова. По умолчанию — из всех подписок"
    )
    sources: list[str] | None = Field(
        None, min_length=1, description=f"Источники: {', '.join(SOURCES)}. По умолчанию — все включенные"
    )

    @field_validator("keywords")
    @classmethod
    def normalize_keywords(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        normalized = [keyword.strip().lower() for keyword in value]
        if any(not 2 <= len(keyword) <= 100 for keyword in normalized):
            raise ValueError("Каждое ключевое слово — от 2 до 100 символов")
        return list(dict.fromkeys(normalized))  # убрать повторы, сохранив порядок

    @field_validator("sources")
    @classmethod
    def check_sources(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        unknown = [name for name in value if name not in SOURCES]
        if unknown:
            raise ValueError(f"Неизвестные источники: {', '.join(unknown)}")
        return list(dict.fromkeys(value))


class CollectTaskResponse(BaseModel):
    task_id: str
    status: str


class CollectTaskStatus(BaseModel):
    task_id: str
    # PENDING (в очереди или неизвестна), STARTED, RETRY, SUCCESS, FAILURE
    status: str
    result: dict[str, Any] | None = None
    error: str | None = None
