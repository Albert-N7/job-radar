from datetime import UTC, datetime, timedelta, timezone
from typing import Any

import httpx
import pytest
import respx

from app.services.sources.base import SourceError
from app.services.sources.http import RetryingHttpClient
from app.services.sources.trudvsem import (
    PAGE_SIZE,
    TRUDVSEM_URL,
    TrudvsemSource,
    TrudvsemVacancy,
    normalize_currency,
)


def tv_vacancy(vacancy_id: str = "abc-1", **overrides: Any) -> dict[str, Any]:
    data = {
        "id": vacancy_id,
        "job-name": "Программист Python",
        "vac_url": f"https://trudvsem.ru/vacancy/card/1/{vacancy_id}",
        "company": {"name": 'ООО "СЁРФ"', "inn": "3665812625"},
        "salary": "от 100000",
        "salary_min": 100000,
        "salary_max": 180000,
        "currency": "«руб.»",
        "creation-date": "2026-11-23",
        "date_modify": "2026-11-23T11:55:41+0300",
        "unknown_field": [1, 2, 3],
    }
    data.update(overrides)
    return data


def tv_response(vacancies: list[dict[str, Any]], total: int | None = None) -> dict[str, Any]:
    results = {"vacancies": [{"vacancy": v} for v in vacancies]} if vacancies else {}
    return {
        "status": "200",
        "meta": {"total": total if total is not None else len(vacancies), "limit": PAGE_SIZE},
        "results": results,
    }


def test_maps_fields():
    vacancy = TrudvsemVacancy.model_validate(tv_vacancy()).to_data()
    assert vacancy.source == "trudvsem"
    assert vacancy.external_id == "abc-1"
    assert vacancy.title == "Программист Python"
    assert vacancy.company == 'ООО "СЁРФ"'
    assert (vacancy.salary_from, vacancy.salary_to, vacancy.salary_currency) == (100000, 180000, "RUB")
    assert vacancy.published_at == datetime(2026, 11, 23, tzinfo=timezone(timedelta(hours=3)))


def test_zero_salary_means_not_specified():
    vacancy = TrudvsemVacancy.model_validate(tv_vacancy(salary_min=0, salary_max=300000)).to_data()
    assert vacancy.salary_from is None
    assert vacancy.salary_to == 300000


def test_missing_company_and_date():
    data = tv_vacancy(company=None)
    data["creation-date"] = None  # имя с дефисом нельзя передать как именованный аргумент
    vacancy = TrudvsemVacancy.model_validate(data).to_data()
    assert vacancy.company == "Не указана"
    assert vacancy.published_at is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("«руб.»", "RUB"), ("руб.", "RUB"), ("RUR", "RUB"), ("«USD»", "USD"), (None, None), ("", None)],
)
def test_normalize_currency(raw, expected):
    assert normalize_currency(raw) == expected


@respx.mock
async def test_fetch_uses_page_number_as_offset_and_stops_by_total():
    page0 = [tv_vacancy(f"a{i}") for i in range(PAGE_SIZE)]
    page1 = [tv_vacancy(f"b{i}") for i in range(20)]
    route = respx.get(TRUDVSEM_URL).mock(
        side_effect=[
            httpx.Response(200, json=tv_response(page0, total=120)),
            httpx.Response(200, json=tv_response(page1, total=120)),
        ]
    )
    async with RetryingHttpClient(backoff_base=0) as http:
        vacancies = [v async for v in TrudvsemSource(http, max_pages=10, period_days=7).fetch("python")]

    assert len(vacancies) == 120
    assert route.call_count == 2
    params = route.calls[0].request.url.params
    assert (params["text"], params["limit"], params["offset"]) == ("python", "100", "0")
    assert route.calls[1].request.url.params["offset"] == "1"
    # modifiedFrom ≈ сейчас минус 7 дней
    since = datetime.strptime(params["modifiedFrom"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    assert abs((datetime.now(UTC) - since) - timedelta(days=7)) < timedelta(minutes=1)


@respx.mock
async def test_fetch_without_period_has_no_date_filter():
    route = respx.get(TRUDVSEM_URL).mock(return_value=httpx.Response(200, json=tv_response([tv_vacancy()])))
    async with RetryingHttpClient(backoff_base=0) as http:
        _ = [v async for v in TrudvsemSource(http, max_pages=1, period_days=None).fetch("python")]
    assert "modifiedFrom" not in route.calls.last.request.url.params


@respx.mock
async def test_fetch_stops_on_empty_results():
    # За последней страницей API отдает "results": {}
    route = respx.get(TRUDVSEM_URL).mock(return_value=httpx.Response(200, json=tv_response([], total=500)))
    async with RetryingHttpClient(backoff_base=0) as http:
        vacancies = [v async for v in TrudvsemSource(http, max_pages=10).fetch("python")]
    assert vacancies == []
    assert route.call_count == 1


@respx.mock
async def test_unexpected_format_becomes_source_error():
    respx.get(TRUDVSEM_URL).mock(return_value=httpx.Response(200, json={"results": {"vacancies": [{"oops": 1}]}}))
    async with RetryingHttpClient(backoff_base=0) as http:
        with pytest.raises(SourceError, match="формат"):
            _ = [v async for v in TrudvsemSource(http, max_pages=1).fetch("python")]


@respx.mock
async def test_non_json_response_becomes_source_error():
    respx.get(TRUDVSEM_URL).mock(return_value=httpx.Response(200, text="<html>maintenance</html>"))
    async with RetryingHttpClient(backoff_base=0) as http:
        with pytest.raises(SourceError, match="Работа России"):
            _ = [v async for v in TrudvsemSource(http, max_pages=1).fetch("python")]
