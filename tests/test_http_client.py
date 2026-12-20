import httpx
import pytest
import respx

from app.services.sources.http import HttpRequestError, RetryingHttpClient

URL = "https://example.test/data"


def make_client(**kwargs) -> RetryingHttpClient:
    # backoff_base=0 — тесты не ждут реальных пауз между повторами
    return RetryingHttpClient(user_agent="Test/1.0", backoff_base=0, **kwargs)


@respx.mock
async def test_sends_user_agent_and_params():
    route = respx.get(URL).mock(return_value=httpx.Response(200, text="ok"))
    async with make_client() as client:
        response = await client.get(URL, params={"q": "python"})
    assert response.text == "ok"
    request = route.calls.last.request
    assert request.headers["User-Agent"] == "Test/1.0"
    assert request.url.params["q"] == "python"


@respx.mock
async def test_retries_on_server_error_and_429_then_succeeds():
    route = respx.get(URL).mock(
        side_effect=[
            httpx.Response(503),
            httpx.Response(429, headers={"Retry-After": "0"}),
            httpx.Response(200, text="ok"),
        ]
    )
    async with make_client(max_retries=3) as client:
        response = await client.get(URL)
    assert response.status_code == 200
    assert route.call_count == 3


@respx.mock
async def test_gives_up_after_max_retries_on_server_error():
    route = respx.get(URL).mock(return_value=httpx.Response(500))
    async with make_client(max_retries=2) as client:
        with pytest.raises(HttpRequestError, match="500"):
            await client.get(URL)
    assert route.call_count == 3  # 1 попытка + 2 повтора


@respx.mock
async def test_retries_on_network_error_and_gives_up():
    route = respx.get(URL).mock(side_effect=httpx.ConnectTimeout("timeout"))
    async with make_client(max_retries=2) as client:
        with pytest.raises(HttpRequestError, match="недоступен"):
            await client.get(URL)
    assert route.call_count == 3


@respx.mock
@pytest.mark.parametrize("status", [400, 403, 404])
async def test_client_errors_are_not_retried(status):
    route = respx.get(URL).mock(return_value=httpx.Response(status))
    async with make_client(max_retries=3) as client:
        with pytest.raises(HttpRequestError, match=str(status)):
            await client.get(URL)
    assert route.call_count == 1


@respx.mock
async def test_per_request_timeout_overrides_client_default():
    route = respx.get(URL).mock(return_value=httpx.Response(200))
    async with RetryingHttpClient(timeout=15) as client:
        await client.get(URL)
        await client.get(URL, request_timeout=90)
    timeouts = [call.request.extensions["timeout"]["read"] for call in route.calls]
    assert timeouts == [15, 90]
