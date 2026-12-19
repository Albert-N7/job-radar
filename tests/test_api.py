"""REST API целиком: HTTP-запрос → FastAPI → репозиторий → PostgreSQL → JSON.

Зависимость get_db подменяется сессией тестовой базы (app.dependency_overrides),
поэтому проверяются настоящие SQL-запросы и ограничения БД, а не заглушки.
"""

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import OperationalError

from app.database import get_db
from app.main import app
from app.repositories.vacancy import VacancyRepository


@pytest.fixture
async def api(session_maker) -> AsyncIterator[AsyncClient]:
    async def test_db():
        async with session_maker() as session:
            yield session

    app.dependency_overrides[get_db] = test_db
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


async def create(api: AsyncClient, **fields: Any) -> dict[str, Any]:
    payload = {"keyword": "python", "telegram_chat_id": 100} | fields
    response = await api.post("/subscriptions/", json=payload)
    assert response.status_code == 201, response.text
    data: dict[str, Any] = response.json()
    return data


async def test_health(api):
    assert (await api.get("/health")).json() == {"status": "ok", "database": "connected"}


async def test_health_reports_unavailable_database(api):
    class BrokenSession:
        async def execute(self, *args):
            raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    async def broken_db():
        yield BrokenSession()

    app.dependency_overrides[get_db] = broken_db
    response = await api.get("/health")
    assert response.status_code == 503
    assert response.json()["database"] == "unavailable"


# --- Подписки ---


async def test_create_normalizes_keyword(api):
    data = await create(api, keyword="  Python ", min_salary=200_000)
    assert (data["keyword"], data["min_salary"], data["is_active"]) == ("python", 200_000, True)
    assert data["id"] > 0 and data["created_at"]


async def test_duplicate_is_conflict_but_other_chat_is_fine(api):
    await create(api, keyword="python")
    duplicate = await api.post("/subscriptions/", json={"keyword": "PYTHON", "telegram_chat_id": 100})
    assert duplicate.status_code == 409
    await create(api, keyword="python", telegram_chat_id=200)


@pytest.mark.parametrize(
    "payload",
    [
        {"keyword": "a", "telegram_chat_id": 1},
        {"keyword": "  a  ", "telegram_chat_id": 1},  # после обрезки пробелов — 1 символ
        {"keyword": "python", "telegram_chat_id": 1, "min_salary": -1},
        {"keyword": "python"},
    ],
)
async def test_create_validation(api, payload):
    assert (await api.post("/subscriptions/", json=payload)).status_code == 422


async def test_list_filters_by_chat_and_paginates(api):
    for keyword in ("go", "java", "python"):
        await create(api, keyword=keyword)
    await create(api, keyword="rust", telegram_chat_id=200)

    page = (await api.get("/subscriptions/", params={"telegram_chat_id": 100, "limit": 2, "offset": 1})).json()
    assert [item["keyword"] for item in page["items"]] == ["java", "python"]
    assert (page["total"], page["limit"], page["offset"]) == (3, 2, 1)
    assert (await api.get("/subscriptions/")).json()["total"] == 4


@pytest.mark.parametrize("params", [{"limit": 0}, {"limit": 101}, {"offset": -1}])
async def test_list_validates_pagination(api, params):
    assert (await api.get("/subscriptions/", params=params)).status_code == 422


async def test_get_update_delete(api):
    subscription_id = (await create(api, min_salary=100_000))["id"]
    url = f"/subscriptions/{subscription_id}"

    assert (await api.get(url)).json()["min_salary"] == 100_000

    # PATCH меняет только присланные поля: пустое тело ничего не трогает
    assert (await api.patch(url, json={})).json()["min_salary"] == 100_000
    assert (await api.patch(url, json={"min_salary": 250_000})).json()["min_salary"] == 250_000
    assert (await api.patch(url, json={"min_salary": None})).json()["min_salary"] is None

    assert (await api.delete(url)).status_code == 204
    assert (await api.get(url)).status_code == 404
    assert (await api.delete(url)).status_code == 404
    assert (await api.patch(url, json={})).status_code == 404


# --- Вакансии ---


@pytest.fixture
async def vacancies(session):
    now = datetime.now(UTC)

    def row(external_id: str, title: str, source: str = "habr", hours_ago: int = 0, **salary: Any) -> dict[str, Any]:
        return {
            "source": source,
            "external_id": external_id,
            "title": title,
            "company": "Компания",
            "salary_from": salary.get("salary_from"),
            "salary_to": salary.get("salary_to"),
            "salary_currency": "RUB" if salary else None,
            "url": f"https://example.com/{external_id}",
            "published_at": now - timedelta(hours=hours_ago),
        }

    await VacancyRepository(session).save_found(
        [
            row("1", "Senior Python Developer", hours_ago=1, salary_from=300_000),
            row("2", "Python-разработчик", source="trudvsem", hours_ago=2, salary_from=80_000, salary_to=120_000),
            row("3", "Go Developer", hours_ago=3),
            row("4", "Скидка 100% на Python-курсы", source="trudvsem", hours_ago=4),
        ],
        "python",
    )


async def vacancy_ids(api: AsyncClient, **params: Any) -> list[str]:
    response = await api.get("/vacancies/", params=params)
    assert response.status_code == 200, response.text
    return [item["external_id"] for item in response.json()["items"]]


async def test_vacancies_newest_first(api, vacancies):
    assert await vacancy_ids(api) == ["1", "2", "3", "4"]


@pytest.mark.parametrize(
    ("params", "expected"),
    [
        ({"search": "PYTHON"}, ["1", "2", "4"]),  # без учета регистра
        ({"search": "100%"}, ["4"]),  # "%" ищется как символ, а не как шаблон
        ({"search": "__"}, []),  # без экранирования "__" совпало бы с любым названием
        ({"source": "trudvsem"}, ["2", "4"]),
        ({"min_salary": 100_000}, ["1", "2"]),  # вилка 80–120 тыс. подходит по верхней границе
        ({"min_salary": 200_000, "source": "habr"}, ["1"]),
        ({"limit": 1, "offset": 2}, ["3"]),
    ],
)
async def test_vacancy_filters(api, vacancies, params, expected):
    assert await vacancy_ids(api, **params) == expected


async def test_vacancy_search_needs_two_characters(api):
    assert (await api.get("/vacancies/", params={"search": "p"})).status_code == 422
