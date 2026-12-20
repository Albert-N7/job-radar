from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx

from app.services.sources.base import MAX_SALARY, SourceError, VacancyData
from app.services.sources.habr import HABR_RSS_URL, PAGE_SIZE, HabrCareerSource, parse_habr_rss, parse_salary
from app.services.sources.http import RetryingHttpClient

DESCRIPTION = "Компания «Из Описания» ищет хорошего специалиста. Требуемые навыки: #Python."


def rss_item(
    guid: str,
    title: str = "Требуется «Python-разработчик» (Москва)",
    author: str | None = "ACME",
    description: str = DESCRIPTION,
) -> str:
    author_tag = f"<author>{author}</author>" if author is not None else ""
    return f"""
    <item>
      <title>{title}</title>
      <description>{description}</description>
      {author_tag}
      <pubDate>Sat, 05 Dec 2026 12:27:14 +0300</pubDate>
      <link>https://career.habr.com/vacancies/{guid}</link>
      <guid>{guid}</guid>
    </item>"""


def rss(*items: str) -> bytes:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>Вакансии — Хабр Карьера</title>{"".join(items)}</channel></rss>
    """.encode()


def test_parses_item_fields():
    [vacancy] = parse_habr_rss(rss(rss_item("1000168937")))
    assert vacancy.source == "habr"
    assert vacancy.external_id == "1000168937"
    assert vacancy.title == "Python-разработчик"  # без «Требуется» и города
    assert vacancy.company == "ACME"
    assert vacancy.url == "https://career.habr.com/vacancies/1000168937"
    assert vacancy.published_at == datetime(2026, 12, 5, 12, 27, 14, tzinfo=timezone(timedelta(hours=3)))
    assert (vacancy.salary_from, vacancy.salary_to, vacancy.salary_currency) == (None, None, None)


def test_parses_salary_from_description():
    description = (
        "Компания «CodeScout» ищет хорошего специалиста на вакансию «Python-разработчик». "
        "От 50 000 ₽ до 60 000 ₽. Полный рабочий день. Можно удалённо. Требуемые навыки: #Python."
    )
    title = "Требуется «Python-разработчик» (от 50 000 до 60 000 ₽)"
    [vacancy] = parse_habr_rss(rss(rss_item("1", title=title, description=description)))
    assert vacancy.title == "Python-разработчик"
    assert (vacancy.salary_from, vacancy.salary_to, vacancy.salary_currency) == (50_000, 60_000, "RUB")


# Форматы из настоящей ленты Хабра (декабрь 2026)
@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("на вакансию «X». От 50 000 ₽ до 60 000 ₽. Полный рабочий день.", (50_000, 60_000, "RUB")),
        ("на вакансию «X». До 420 000 ₽. Можно удалённо.", (None, 420_000, "RUB")),
        ("на вакансию «X». От 75 000 ₽. Полный рабочий день.", (75_000, None, "RUB")),
        ("на вакансию «X». От 4 500 $ до 6 000 $. Можно удалённо.", (4_500, 6_000, "USD")),
        ("на вакансию «X». До 8 000 €. Можно удалённо.", (None, 8_000, "EUR")),
        ("на вакансию «X». От\u00a0300\u00a0000\u00a0₸.", (300_000, None, "KZT")),  # неразрывные пробелы
        ("на вакансию «X». Опыт от 3 лет, до 5 человек в команде.", (None, None, None)),  # нет знака валюты
        ("на вакансию «X». Полный рабочий день.", (None, None, None)),
    ],
)
def test_parse_salary(text, expected):
    assert parse_salary(text) == expected


@pytest.mark.parametrize("bad_salary", [0, -1, MAX_SALARY + 1])
def test_as_row_drops_salary_outside_integer_column(bad_salary):
    row = VacancyData("habr", "1", "X", "Y", "https://x", salary_to=bad_salary, salary_currency="RUB").as_row()
    assert (row["salary_to"], row["salary_currency"]) == (None, None)


def test_as_row_keeps_valid_salary():
    row = VacancyData("habr", "1", "X", "Y", "https://x", salary_from=1, salary_currency="USD").as_row()
    assert (row["salary_from"], row["salary_currency"]) == (1, "USD")


def test_title_with_nested_quotes_and_parentheses():
    [vacancy] = parse_habr_rss(rss(rss_item("1", title="Требуется «Разработчик «1С» (офис)» (Пермь)")))
    assert vacancy.title == "Разработчик «1С» (офис)"


def test_company_falls_back_to_description():
    [vacancy] = parse_habr_rss(rss(rss_item("1", author=None)))
    assert vacancy.company == "Из Описания"


def test_skips_items_without_required_fields():
    broken = "<item><title>Требуется «X»</title></item>"
    vacancies = parse_habr_rss(rss(broken, rss_item("2")))
    assert [v.external_id for v in vacancies] == ["2"]


def test_malformed_xml_raises_source_error():
    with pytest.raises(SourceError, match="RSS"):
        parse_habr_rss(b"<rss><channel><item>")


def test_xml_entity_attack_is_rejected():
    # "Billion laughs": defusedxml не дает раскрыть вложенные сущности
    payload = b"""<?xml version="1.0"?>
    <!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;&lol;&lol;">]>
    <rss><channel><item><title>&lol2;</title></item></channel></rss>"""
    with pytest.raises(SourceError):
        parse_habr_rss(payload)


def full_page(start: int) -> bytes:
    return rss(*(rss_item(str(start + i)) for i in range(PAGE_SIZE)))


@respx.mock
async def test_fetch_walks_pages_until_partial_page():
    route = respx.get(HABR_RSS_URL).mock(
        side_effect=[httpx.Response(200, content=full_page(0)), httpx.Response(200, content=rss(rss_item("999")))]
    )
    async with RetryingHttpClient(backoff_base=0) as http:
        source = HabrCareerSource(http, max_pages=10)
        vacancies = [v async for v in source.fetch("python")]

    assert len(vacancies) == PAGE_SIZE + 1
    assert route.call_count == 2
    first = route.calls[0].request.url.params
    assert (first["q"], first["page"]) == ("python", "1")
    assert route.calls[1].request.url.params["page"] == "2"


@respx.mock
async def test_fetch_respects_max_pages():
    route = respx.get(HABR_RSS_URL).mock(
        side_effect=lambda request: httpx.Response(200, content=full_page(int(request.url.params["page"]) * 1000))
    )
    async with RetryingHttpClient(backoff_base=0) as http:
        vacancies = [v async for v in HabrCareerSource(http, max_pages=2).fetch("python")]
    assert len(vacancies) == 2 * PAGE_SIZE
    assert route.call_count == 2


@respx.mock
async def test_fetch_stops_when_page_repeats():
    # Защита от зацикливания: сайт отдает одну и ту же полную страницу
    route = respx.get(HABR_RSS_URL).mock(return_value=httpx.Response(200, content=full_page(0)))
    async with RetryingHttpClient(backoff_base=0) as http:
        vacancies = [v async for v in HabrCareerSource(http, max_pages=10).fetch("python")]
    assert len(vacancies) == PAGE_SIZE
    assert route.call_count == 2


@respx.mock
async def test_http_failure_becomes_source_error():
    respx.get(HABR_RSS_URL).mock(return_value=httpx.Response(404))
    async with RetryingHttpClient(backoff_base=0) as http:
        with pytest.raises(SourceError, match="Хабр"):
            _ = [v async for v in HabrCareerSource(http, max_pages=1).fetch("python")]
