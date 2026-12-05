"""Хабр Карьера — вакансии из официальной RSS-ленты.

Пример: https://career.habr.com/vacancies/rss?q=python&type=all&page=1
Особенности источника:
- формат RSS 2.0 (XML), по 50 вакансий на страницу, ключ не нужен;
- зарплаты в ленте нет — salary_* остаются пустыми;
- заголовок вида: Требуется «Python-разработчик» (Москва).
"""

import logging
import re
from collections.abc import AsyncIterator
from email.utils import parsedate_to_datetime
from xml.etree.ElementTree import Element, ParseError

# defusedxml защищает от атак через XML (billion laughs, внешние сущности):
# разбираем данные из интернета, поэтому стандартный парсер напрямую не используем
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from app.services.sources.base import SourceError, VacancyData, VacancySource
from app.services.sources.http import HttpRequestError

logger = logging.getLogger(__name__)

HABR_RSS_URL = "https://career.habr.com/vacancies/rss"
PAGE_SIZE = 50

# Жадный .* захватывает до последней »: «Разработчик «1С»» → Разработчик «1С»
TITLE_RE = re.compile(r"«(.*)»")
COMPANY_RE = re.compile(r"Компания «(.+?)» ищет")


def _text(item: Element, tag: str) -> str | None:
    value = item.findtext(tag)
    return value.strip() if value and value.strip() else None


def parse_habr_rss(content: bytes) -> list[VacancyData]:
    try:
        root = ElementTree.fromstring(content)
    except (ParseError, DefusedXmlException) as exc:
        raise SourceError(f"Хабр Карьера: не удалось разобрать RSS: {exc}") from exc

    vacancies = []
    for item in root.iter("item"):
        guid, link, raw_title = _text(item, "guid"), _text(item, "link"), _text(item, "title")
        if not (guid and link and raw_title):
            logger.warning("Хабр Карьера: пропущен элемент без guid/link/title")
            continue

        title_match = TITLE_RE.search(raw_title)
        title = title_match.group(1) if title_match else raw_title

        company = _text(item, "author")
        if not company:
            company_match = COMPANY_RE.search(_text(item, "description") or "")
            company = company_match.group(1) if company_match else "Не указана"

        pub_date = _text(item, "pubDate")
        try:
            published_at = parsedate_to_datetime(pub_date) if pub_date else None
        except (TypeError, ValueError):
            published_at = None

        vacancies.append(
            VacancyData(
                source=HabrCareerSource.name,
                external_id=guid,
                title=title,
                company=company,
                url=link,
                published_at=published_at,
            )
        )
    return vacancies


class HabrCareerSource(VacancySource):
    name = "habr"

    async def fetch(self, keyword: str) -> AsyncIterator[VacancyData]:
        seen: set[str] = set()
        for page in range(1, self.max_pages + 1):
            try:
                response = await self.http.get(
                    HABR_RSS_URL, params={"q": keyword, "type": "all", "page": page}
                )
            except HttpRequestError as exc:
                raise SourceError(f"Хабр Карьера: {exc}") from exc

            items = parse_habr_rss(response.content)
            new_items = [item for item in items if item.external_id not in seen]
            for item in new_items:
                seen.add(item.external_id)
                yield item

            # Неполная страница — выдача закончилась. Страница без новых вакансий —
            # защита от зацикливания, если сайт начнет отдавать одну и ту же страницу.
            if len(items) < PAGE_SIZE or not new_items:
                break
