from datetime import datetime, timedelta, timezone

import httpx
import pytest
import respx

from app.services.sources.base import SourceError
from app.services.sources.habr import HABR_RSS_URL, PAGE_SIZE, HabrCareerSource, parse_habr_rss
from app.services.sources.http import RetryingHttpClient


def rss_item(guid: str, title: str = "Требуется «Python-разработчик» (Москва)", author: str | None = "ACME") -> str:
    author_tag = f"<author>{author}</author>" if author is not None else ""
    return f"""
    <item>
      <title>{title}</title>
      <description>Компания «Из Описания» ищет хорошего специалиста. Требуемые навыки: #Python.</description>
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
    assert vacancy.salary_from is None and vacancy.salary_to is None  # в RSS зарплаты нет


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
