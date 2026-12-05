"""Тестовые данные в формате ответа hh.ru."""


def hh_item(
    hh_id: str = "1",
    *,
    salary_range: dict | None = None,
    salary: dict | None = None,
    employer: dict | None = None,
) -> dict:
    return {
        "id": hh_id,
        "name": f"Python Developer {hh_id}",
        "alternate_url": f"https://hh.ru/vacancy/{hh_id}",
        "published_at": "2026-12-01T10:00:00+0300",
        "employer": employer if employer is not None else {"name": "ACME"},
        "salary_range": salary_range,
        "salary": salary,
        "some_unknown_field": {"ignored": True},
    }


def hh_page(items: list[dict], *, page: int = 0, pages: int = 1, per_page: int = 100) -> dict:
    return {
        "items": items,
        "found": len(items) * pages,
        "page": page,
        "pages": pages,
        "per_page": per_page,
    }
