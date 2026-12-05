import httpx
import pytest
import respx

from app.services.hh_client import HHAuthError, HHClient, HHClientError
from tests.factories import hh_item, hh_page

BASE = "https://hh.test"


def make_client(**kwargs) -> HHClient:
    # backoff_base=0 — тесты не ждут реальных пауз между повторами
    return HHClient(base_url=BASE, user_agent="Test/1.0", backoff_base=0, **kwargs)


@respx.mock
async def test_search_sends_headers_and_params():
    route = respx.get(f"{BASE}/vacancies").mock(
        return_value=httpx.Response(200, json=hh_page([hh_item("1")]))
    )
    async with make_client(access_token="secret-token") as client:
        result = await client.search_vacancies("python", page=2, per_page=50, period_days=1)

    assert result.items[0].id == "1"
    request = route.calls.last.request
    assert request.headers["User-Agent"] == "Test/1.0"
    assert request.headers["Authorization"] == "Bearer secret-token"
    assert request.url.params["text"] == "python"
    assert request.url.params["page"] == "2"
    assert request.url.params["per_page"] == "50"
    assert request.url.params["period"] == "1"


@respx.mock
async def test_no_authorization_header_without_token():
    route = respx.get(f"{BASE}/vacancies").mock(return_value=httpx.Response(200, json=hh_page([])))
    async with make_client(access_token="") as client:
        await client.search_vacancies("python")
    assert "Authorization" not in route.calls.last.request.headers


@respx.mock
async def test_retries_on_server_error_then_succeeds():
    route = respx.get(f"{BASE}/vacancies").mock(
        side_effect=[
            httpx.Response(503),
            httpx.Response(429, headers={"Retry-After": "0"}),
            httpx.Response(200, json=hh_page([hh_item("1")])),
        ]
    )
    async with make_client(max_retries=3) as client:
        result = await client.search_vacancies("python")
    assert route.call_count == 3
    assert len(result.items) == 1


@respx.mock
async def test_retries_on_network_error_and_gives_up():
    route = respx.get(f"{BASE}/vacancies").mock(side_effect=httpx.ConnectTimeout("timeout"))
    async with make_client(max_retries=2) as client:
        with pytest.raises(HHClientError, match="недоступен"):
            await client.search_vacancies("python")
    assert route.call_count == 3  # 1 попытка + 2 повтора


@respx.mock
async def test_forbidden_raises_auth_error_without_retries():
    route = respx.get(f"{BASE}/vacancies").mock(
        return_value=httpx.Response(403, json={"errors": [{"type": "forbidden"}]})
    )
    async with make_client(max_retries=3) as client:
        with pytest.raises(HHAuthError, match="HH_ACCESS_TOKEN"):
            await client.search_vacancies("python")
    assert route.call_count == 1  # 4xx не повторяем


@respx.mock
async def test_bad_request_is_not_retried():
    route = respx.get(f"{BASE}/vacancies").mock(return_value=httpx.Response(400, text="bad"))
    async with make_client(max_retries=3) as client:
        with pytest.raises(HHClientError, match="400"):
            await client.search_vacancies("python")
    assert route.call_count == 1


@respx.mock
async def test_iter_vacancies_walks_pages_until_last():
    route = respx.get(f"{BASE}/vacancies").mock(
        side_effect=[
            httpx.Response(200, json=hh_page([hh_item("1"), hh_item("2")], page=0, pages=2)),
            httpx.Response(200, json=hh_page([hh_item("3")], page=1, pages=2)),
        ]
    )
    async with make_client() as client:
        ids = [v.id async for v in client.iter_vacancies("python", max_pages=10)]
    assert ids == ["1", "2", "3"]
    assert route.call_count == 2


@respx.mock
async def test_iter_vacancies_respects_max_pages():
    route = respx.get(f"{BASE}/vacancies").mock(
        return_value=httpx.Response(200, json=hh_page([hh_item("1")], pages=50))
    )
    async with make_client() as client:
        items = [v async for v in client.iter_vacancies("python", max_pages=3)]
    assert len(items) == 3
    assert route.call_count == 3


@respx.mock
async def test_iter_vacancies_respects_hh_depth_limit():
    # hh.ru отдает не больше 2000 результатов: при per_page=100 — максимум 20 страниц
    route = respx.get(f"{BASE}/vacancies").mock(
        return_value=httpx.Response(200, json=hh_page([hh_item("1")], pages=100))
    )
    async with make_client() as client:
        _ = [v async for v in client.iter_vacancies("python", max_pages=1000, per_page=100)]
    assert route.call_count == 20
