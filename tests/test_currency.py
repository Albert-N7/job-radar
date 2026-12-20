from decimal import Decimal

import httpx
import pytest
import respx

from app.services.currency import CBR_DAILY_URL, CurrencyRatesError, fetch_cbr_rates, parse_cbr_rates
from app.services.sources.http import RetryingHttpClient

# Как настоящий ответ ЦБ: кодировка windows-1251, запятая в дробях, у иены Nominal=100
CBR_XML = """<?xml version="1.0" encoding="windows-1251"?>
<ValCurs Date="19.12.2026" name="Foreign Currency Market">
  <Valute ID="R01235"><NumCode>840</NumCode><CharCode>USD</CharCode><Nominal>1</Nominal>
    <Name>Доллар США</Name><Value>83,4458</Value><VunitRate>83,4458</VunitRate></Valute>
  <Valute ID="R01820"><NumCode>392</NumCode><CharCode>JPY</CharCode><Nominal>100</Nominal>
    <Name>Японских иен</Name><Value>51,7333</Value><VunitRate>0,517333</VunitRate></Valute>
  <Valute ID="R00000"><CharCode>BAD</CharCode><VunitRate>н/д</VunitRate></Valute>
  <Valute ID="R00001"><CharCode>ZERO</CharCode><VunitRate>0</VunitRate></Valute>
</ValCurs>""".encode("cp1251")


def test_parses_rate_per_one_unit():
    assert parse_cbr_rates(CBR_XML) == {"USD": Decimal("83.4458"), "JPY": Decimal("0.517333")}


@pytest.mark.parametrize(
    "xml",
    [
        b"not xml",
        b"<ValCurs/>",  # ни одного курса
        b'<!DOCTYPE x [<!ENTITY a "aaaa">]><ValCurs>&a;</ValCurs>',  # сущности запрещены (defusedxml)
    ],
)
def test_bad_responses_raise(xml):
    with pytest.raises(CurrencyRatesError):
        parse_cbr_rates(xml)


@respx.mock
async def test_fetch_rates():
    respx.get(CBR_DAILY_URL).mock(return_value=httpx.Response(200, content=CBR_XML))
    async with RetryingHttpClient(max_retries=0) as http:
        assert (await fetch_cbr_rates(http))["USD"] == Decimal("83.4458")


@respx.mock
async def test_unavailable_cbr_raises_rates_error():
    respx.get(CBR_DAILY_URL).mock(return_value=httpx.Response(503))
    async with RetryingHttpClient(max_retries=0) as http:
        with pytest.raises(CurrencyRatesError):
            await fetch_cbr_rates(http)
