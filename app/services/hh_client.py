"""Асинхронный клиент API hh.ru.

Что здесь показано:
- переиспользование одного httpx.AsyncClient (пул соединений) через async context manager;
- таймауты на каждый запрос;
- повторы (retries) с экспоненциальной задержкой только для временных ошибок:
  сетевые сбои, 429 Too Many Requests, 5xx. Ошибки 4xx (кроме 429) не повторяем — они не пройдут сами;
- учет заголовка Retry-After;
- обход страниц с учетом ограничения hh.ru на глубину выдачи (2000 вакансий).
"""

import asyncio
import logging
from collections.abc import AsyncIterator
from types import TracebackType
from typing import Self

import httpx

from app.config import settings
from app.schemas.hh import HHSearchResponse, HHVacancyItem

logger = logging.getLogger(__name__)

# hh.ru не отдает больше 2000 результатов: page * per_page должно быть < 2000
HH_MAX_DEPTH = 2000
RETRYABLE_STATUSES = {429, 500, 502, 503, 504}


class HHClientError(Exception):
    """Базовая ошибка клиента hh.ru."""


class HHAuthError(HHClientError):
    """hh.ru отказал в доступе (нет или неверный токен приложения)."""


class HHClient:
    def __init__(
        self,
        *,
        base_url: str = settings.HH_API_URL,
        user_agent: str = settings.HH_USER_AGENT,
        access_token: str | None = None,
        timeout: float = settings.HH_TIMEOUT_SECONDS,
        max_retries: int = settings.HH_MAX_RETRIES,
        backoff_base: float = 1.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if access_token is None and settings.HH_ACCESS_TOKEN is not None:
            access_token = settings.HH_ACCESS_TOKEN.get_secret_value() or None

        headers = {"User-Agent": user_agent}
        if access_token:
            headers["Authorization"] = f"Bearer {access_token}"

        self.max_retries = max_retries
        self.backoff_base = backoff_base
        # transport можно подменить в тестах; в проде — обычный сетевой
        self._client = httpx.AsyncClient(
            base_url=base_url,
            headers=headers,
            timeout=timeout,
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

    async def _get(self, path: str, params: dict) -> httpx.Response:
        """GET-запрос с повторами для временных ошибок."""
        for attempt in range(self.max_retries + 1):
            try:
                response = await self._client.get(path, params=params)
            except httpx.TransportError as exc:  # таймаут, обрыв соединения, DNS...
                if attempt == self.max_retries:
                    raise HHClientError(f"hh.ru недоступен: {exc!r}") from exc
                delay = self._backoff(attempt)
                logger.warning("hh.ru: сетевая ошибка %r, повтор через %.1f c", exc, delay)
                await asyncio.sleep(delay)
                continue

            if response.status_code in RETRYABLE_STATUSES and attempt < self.max_retries:
                delay = self._retry_after(response) or self._backoff(attempt)
                logger.warning("hh.ru: статус %s, повтор через %.1f c", response.status_code, delay)
                await asyncio.sleep(delay)
                continue

            if response.status_code in (401, 403):
                raise HHAuthError(
                    f"hh.ru отказал в доступе ({response.status_code}): {response.text[:200]}. "
                    "Проверьте HH_ACCESS_TOKEN (токен приложения с https://dev.hh.ru/admin) "
                    "и формат HH_USER_AGENT."
                )
            if response.is_error:
                raise HHClientError(f"hh.ru вернул {response.status_code}: {response.text[:200]}")
            return response

        raise AssertionError("unreachable")  # pragma: no cover

    def _backoff(self, attempt: int) -> float:
        # 1, 2, 4, 8... секунд
        return self.backoff_base * (2**attempt)

    @staticmethod
    def _retry_after(response: httpx.Response) -> float | None:
        value = response.headers.get("Retry-After")
        try:
            return float(value) if value else None
        except ValueError:
            return None

    async def search_vacancies(
        self,
        text: str,
        *,
        page: int = 0,
        per_page: int = settings.HH_PER_PAGE,
        period_days: int | None = settings.HH_SEARCH_PERIOD_DAYS,
    ) -> HHSearchResponse:
        """Одна страница поиска вакансий."""
        params: dict = {
            "text": text,
            "page": page,
            "per_page": per_page,
            "order_by": "publication_time",  # сначала свежие
        }
        if period_days:
            params["period"] = period_days
        response = await self._get("/vacancies", params)
        return HHSearchResponse.model_validate(response.json())

    async def iter_vacancies(
        self,
        text: str,
        *,
        max_pages: int = settings.HH_MAX_PAGES,
        per_page: int = settings.HH_PER_PAGE,
        period_days: int | None = settings.HH_SEARCH_PERIOD_DAYS,
    ) -> AsyncIterator[HHVacancyItem]:
        """Обходит страницы выдачи и отдает вакансии по одной (async generator)."""
        page = 0
        while page < max_pages and (page + 1) * per_page <= HH_MAX_DEPTH:
            result = await self.search_vacancies(
                text, page=page, per_page=per_page, period_days=period_days
            )
            for item in result.items:
                yield item
            page += 1
            if page >= result.pages:
                break
