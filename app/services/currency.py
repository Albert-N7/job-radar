"""Курсы валют ЦБ РФ.

Источник — официальный XML: https://www.cbr.ru/scripts/XML_daily.asp (ключ не нужен, обновляется раз в день).
Фрагмент ответа (кодировка windows-1251, дробная часть через запятую):

    <Valute ID="R01235">
        <CharCode>USD</CharCode>
        <Nominal>1</Nominal>
        <Value>79,1234</Value>
        <VunitRate>79,1234</VunitRate>   ← курс за ОДНУ единицу (у иены Nominal=100, а VunitRate — за 1)
    </Valute>
"""

import logging
from decimal import Decimal, InvalidOperation

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from app.database import standalone_session
from app.repositories.currency import CurrencyRateRepository
from app.services.sources.http import HttpRequestError, RetryingHttpClient

logger = logging.getLogger(__name__)

CBR_DAILY_URL = "https://www.cbr.ru/scripts/XML_daily.asp"


class CurrencyRatesError(Exception):
    """Курсы получить не удалось. Не страшно: вакансии в неизвестной валюте просто не фильтруются по зарплате."""


def parse_cbr_rates(xml: bytes) -> dict[str, Decimal]:
    """{"USD": Decimal("79.1234"), ...}. Кодировку XML-парсер берет из заголовка документа."""
    try:
        root = ElementTree.fromstring(xml)
    except (ElementTree.ParseError, DefusedXmlException) as exc:
        raise CurrencyRatesError(f"ЦБ вернул некорректный XML: {exc}") from exc

    rates: dict[str, Decimal] = {}
    for valute in root.iter("Valute"):
        code = (valute.findtext("CharCode") or "").strip()
        value = (valute.findtext("VunitRate") or "").strip().replace(",", ".")
        try:
            rate = Decimal(value)
        except InvalidOperation:
            logger.warning("ЦБ: не удалось разобрать курс %s: %r", code, value)
            continue
        if code and rate > 0:
            rates[code] = rate

    if not rates:
        raise CurrencyRatesError("В ответе ЦБ нет ни одного курса")
    return rates


async def fetch_cbr_rates(http: RetryingHttpClient) -> dict[str, Decimal]:
    try:
        response = await http.get(CBR_DAILY_URL)
    except HttpRequestError as exc:
        raise CurrencyRatesError(str(exc)) from exc
    return parse_cbr_rates(response.content)


async def update_currency_rates() -> int:
    """Скачивает курсы и сохраняет в БД. Возвращает число валют."""
    async with RetryingHttpClient() as http:
        rates = await fetch_cbr_rates(http)
    async with standalone_session() as session:
        await CurrencyRateRepository(session).save(rates)
    logger.info("Курсы ЦБ обновлены: %d валют, USD = %s", len(rates), rates.get("USD"))
    return len(rates)
