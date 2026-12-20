"""HTTP-клиент с повторами, общий для всех источников.

Что здесь показано:
- один httpx.AsyncClient на все источники: пул соединений переиспользуется;
- таймауты на каждый запрос;
- повторы (retries) с экспоненциальной задержкой только для временных ошибок:
  сетевые сбои, 429 Too Many Requests, 5xx. Ошибки 4xx (кроме 429) не повторяем — сами они не пройдут;
- учет заголовка Retry-After.
"""

import asyncio
import logging
from types import TracebackType
from typing import Any, Self

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

RETRYABLE_STATUSES = {429, 500, 502, 503, 504}


class HttpRequestError(Exception):
    """Запрос не удался даже после повторов (или ошибка, которую повторять бессмысленно)."""


class RetryingHttpClient:
    def __init__(
        self,
        *,
        user_agent: str = settings.HTTP_USER_AGENT,
        timeout: float = settings.HTTP_TIMEOUT_SECONDS,
        max_retries: int = settings.HTTP_MAX_RETRIES,
        backoff_base: float = 1.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.max_retries = max_retries
        self.backoff_base = backoff_base
        # transport можно подменить в тестах; в проде — обычный сетевой
        self._client = httpx.AsyncClient(
            headers={"User-Agent": user_agent},
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
        )

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.close()

    async def close(self) -> None:
        await self._client.aclose()

    async def get(
        self, url: str, params: dict[str, Any] | None = None, *, request_timeout: float | None = None
    ) -> httpx.Response:
        """request_timeout — таймаут ОДНОЙ попытки для медленного сайта (повторы идут поверх него).

        По умолчанию — общий таймаут клиента.
        """
        timeout = httpx.Timeout(request_timeout) if request_timeout is not None else httpx.USE_CLIENT_DEFAULT
        for attempt in range(self.max_retries + 1):
            try:
                response = await self._client.get(url, params=params, timeout=timeout)
            except httpx.TransportError as exc:  # таймаут, обрыв соединения, DNS...
                if attempt == self.max_retries:
                    raise HttpRequestError(f"{url} недоступен: {exc!r}") from exc
                delay = self._backoff(attempt)
                logger.warning("%s: сетевая ошибка %r, повтор через %.1f c", url, exc, delay)
                await asyncio.sleep(delay)
                continue

            if response.status_code in RETRYABLE_STATUSES and attempt < self.max_retries:
                delay = self._retry_after(response) or self._backoff(attempt)
                logger.warning("%s: статус %s, повтор через %.1f c", url, response.status_code, delay)
                await asyncio.sleep(delay)
                continue

            if response.is_error:
                raise HttpRequestError(f"{url} вернул {response.status_code}: {response.text[:200]}")
            return response

        raise AssertionError("unreachable")  # pragma: no cover

    def _backoff(self, attempt: int) -> float:
        # 1, 2, 4, 8... секунд
        return self.backoff_base * 2.0**attempt

    @staticmethod
    def _retry_after(response: httpx.Response) -> float | None:
        value = response.headers.get("Retry-After")
        try:
            return float(value) if value else None
        except ValueError:
            return None
