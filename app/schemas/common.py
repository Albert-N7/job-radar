from pydantic import BaseModel


class Page[T](BaseModel):
    """Универсальный ответ с пагинацией (generic-синтаксис Python 3.12)."""

    items: list[T]
    total: int
    limit: int
    offset: int
