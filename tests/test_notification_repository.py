"""SQL-подбор вакансий для подписки. Работает на настоящем PostgreSQL (см. conftest.py)."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import func, select

from app.models import CurrencyRate, SentNotification, Vacancy, VacancyKeyword
from app.repositories.currency import CurrencyRateRepository
from app.repositories.notification import NotificationRepository
from app.repositories.subscription import SubscriptionRepository
from app.repositories.vacancy import VacancyRepository

CHAT = 100


def vacancy_row(external_id: str, **fields: Any) -> dict[str, Any]:
    return {
        "source": "habr",
        "external_id": external_id,
        "title": f"Вакансия {external_id}",
        "company": "Компания",
        "salary_from": None,
        "salary_to": None,
        "salary_currency": None,
        "url": f"https://example.com/{external_id}",
        "published_at": datetime.now(UTC),
        **fields,
    }


@pytest.fixture
def subscriptions(session):
    return SubscriptionRepository(session)


@pytest.fixture
def vacancies(session):
    return VacancyRepository(session)


@pytest.fixture
def notifications(session):
    return NotificationRepository(session)


async def pending_ids(notifications, subscription, limit=10) -> list[str]:
    found, _ = await notifications.pending_for(subscription, limit=limit, fresh_days=3)
    return [vacancy.external_id for vacancy in found]


async def test_save_found_links_existing_vacancy_to_new_keyword(session, vacancies):
    assert await vacancies.save_found([vacancy_row("1"), vacancy_row("1")], "python") == 1
    assert await vacancies.save_found([vacancy_row("1")], "fastapi") == 0
    assert await vacancies.save_found([vacancy_row("1")], "fastapi") == 0

    assert await session.scalar(select(func.count()).select_from(Vacancy)) == 1
    keywords = await session.scalars(select(VacancyKeyword.keyword).order_by(VacancyKeyword.keyword))
    assert keywords.all() == ["fastapi", "python"]


async def test_save_found_refreshes_salary_of_known_vacancies(session, vacancies):
    async def stored_salaries() -> dict[str, tuple[Any, ...]]:
        rows = await session.execute(
            select(Vacancy.external_id, Vacancy.salary_from, Vacancy.salary_to, Vacancy.salary_currency)
        )
        return {external_id: tuple(salary) for external_id, *salary in rows.all()}

    await vacancies.save_found(
        [vacancy_row("1"), vacancy_row("2", salary_from=100_000, salary_currency="RUB")], "python"
    )

    # Зарплата появилась у первой и пропала у второй — новых вакансий при этом нет
    rows = [vacancy_row("1", salary_from=4_500, salary_to=6_000, salary_currency="USD"), vacancy_row("2")]
    assert await vacancies.save_found(rows, "python") == 0
    assert await stored_salaries() == {"1": (4_500, 6_000, "USD"), "2": (None, None, None)}

    # Ничего не изменилось — ни одна строка не переписывается
    assert await vacancies._refresh_salaries(rows) == 0


async def test_only_vacancies_found_by_subscription_keyword(subscriptions, vacancies, notifications):
    subscription = await subscriptions.create("python", CHAT, None)
    await vacancies.save_found([vacancy_row("py")], "python")
    await vacancies.save_found([vacancy_row("go")], "go")
    assert await pending_ids(notifications, subscription) == ["py"]


@pytest.mark.parametrize(
    ("salary", "suitable"),
    [
        ({"salary_from": 200_000, "salary_currency": "RUB"}, True),
        ({"salary_from": 100_000, "salary_to": 250_000, "salary_currency": "RUB"}, True),
        ({"salary_from": 100_000, "salary_to": 150_000, "salary_currency": "RUB"}, False),
        ({"salary_to": 199_999, "salary_currency": "RUB"}, False),
        ({"salary_from": 3_000, "salary_currency": "USD"}, True),  # 3000 × 80 = 240 тыс. ₽
        ({"salary_from": 2_000, "salary_currency": "USD"}, False),  # 160 тыс. ₽
        ({"salary_from": 10, "salary_currency": "XXX"}, True),  # курс неизвестен — не отбрасываем
        ({"salary_from": 3_000}, True),  # валюта неизвестна
        ({}, True),  # зарплата не указана
    ],
)
async def test_min_salary(session, subscriptions, vacancies, notifications, salary, suitable):
    await CurrencyRateRepository(session).save({"USD": Decimal("80"), "EUR": Decimal("90")})
    subscription = await subscriptions.create("python", CHAT, 200_000)
    await vacancies.save_found([vacancy_row("1", **salary)], "python")
    assert bool(await pending_ids(notifications, subscription)) is suitable


async def test_old_vacancies_are_not_sent_to_new_subscriber(subscriptions, vacancies, notifications):
    subscription = await subscriptions.create("python", CHAT, None)
    now = datetime.now(UTC)
    await vacancies.save_found(
        [
            vacancy_row("old", published_at=now - timedelta(days=4)),
            vacancy_row("recent", published_at=now - timedelta(days=2)),
            vacancy_row("no_date", published_at=None),  # считаем по дате сбора
        ],
        "python",
    )
    assert await pending_ids(notifications, subscription) == ["recent", "no_date"]


async def test_newest_first_with_limit_and_total(subscriptions, vacancies, notifications):
    subscription = await subscriptions.create("python", CHAT, None)
    now = datetime.now(UTC)
    await vacancies.save_found(
        [vacancy_row(str(hours), published_at=now - timedelta(hours=hours)) for hours in (3, 1, 2)], "python"
    )
    found, total = await notifications.pending_for(subscription, limit=2, fresh_days=3)
    assert [v.external_id for v in found] == ["1", "2"]
    assert total == 3


async def test_vacancy_is_sent_to_chat_once_but_to_every_chat(session, subscriptions, vacancies, notifications):
    python = await subscriptions.create("python", CHAT, None)
    fastapi = await subscriptions.create("fastapi", CHAT, None)
    neighbour = await subscriptions.create("python", CHAT + 1, None)
    await vacancies.save_found([vacancy_row("1")], "python")
    await vacancies.save_found([vacancy_row("1")], "fastapi")

    found, _ = await notifications.pending_for(python, limit=10, fresh_days=3)
    await notifications.mark_sent(python.id, [v.id for v in found])
    await notifications.mark_sent(python.id, [v.id for v in found])  # повтор безопасен

    assert await pending_ids(notifications, python) == []
    assert await pending_ids(notifications, fastapi) == []  # тот же чат — второй раз не шлем
    assert await pending_ids(notifications, neighbour) == ["1"]
    assert await session.scalar(select(func.count()).select_from(SentNotification)) == 1


async def test_inactive_subscriptions_are_excluded(subscriptions):
    await subscriptions.create("python", CHAT, None)
    await subscriptions.create("go", CHAT + 1, None)

    assert await subscriptions.set_active_for_chat(CHAT, False) == 1
    assert await subscriptions.distinct_keywords() == ["go"]
    assert [s.keyword for s in await subscriptions.list_active()] == ["go"]

    assert await subscriptions.set_active_for_chat(CHAT, True) == 1
    assert await subscriptions.distinct_keywords() == ["go", "python"]


async def test_currency_rates_are_upserted(session):
    repo = CurrencyRateRepository(session)
    await repo.save({"USD": Decimal("80"), "EUR": Decimal("90")})
    await repo.save({"USD": Decimal("81.5")})
    rates = dict((await session.execute(select(CurrencyRate.code, CurrencyRate.rub_per_unit))).all())
    assert rates == {"USD": Decimal("81.5"), "EUR": Decimal("90")}


async def test_delete_older_than_cascades(session, subscriptions, vacancies, notifications):
    now = datetime.now(UTC)
    subscription = await subscriptions.create("python", CHAT, None)
    await vacancies.save_found(
        [
            vacancy_row("old", published_at=now - timedelta(days=40)),
            vacancy_row("new", published_at=now - timedelta(days=1)),
            vacancy_row("no_date", published_at=None),  # считается по дате сбора — сейчас
        ],
        "python",
    )
    old_id = await session.scalar(select(Vacancy.id).where(Vacancy.external_id == "old"))
    assert old_id is not None
    await notifications.mark_sent(subscription.id, [old_id])

    assert await vacancies.delete_older_than(now - timedelta(days=30)) == 1
    remaining = await session.scalars(select(Vacancy.external_id).order_by(Vacancy.external_id))
    assert remaining.all() == ["new", "no_date"]
    assert await session.scalar(select(func.count()).select_from(SentNotification)) == 0
    assert await session.scalar(select(func.count()).select_from(VacancyKeyword)) == 2
