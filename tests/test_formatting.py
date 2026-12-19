import re
from html import unescape

import pytest

from app.models import Subscription, Vacancy
from app.services.formatting import format_digest, format_salary, format_vacancy


def vacancy(**fields) -> Vacancy:
    return Vacancy(**{"source": "habr", "title": "Python", "company": "C", "url": "https://example.com"} | fields)


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        ((200000, 300000, "RUB"), "200 000 – 300 000 ₽"),
        ((200000, 200000, "RUB"), "200 000 ₽"),
        ((200000, None, "RUB"), "от 200 000 ₽"),
        ((None, 5000, "USD"), "до 5 000 $"),
        ((5000, None, "GEL"), "от 5 000 GEL"),
        ((5000, None, None), "от 5 000"),
        ((None, None, "RUB"), None),
    ],
)
def test_format_salary(args, expected):
    assert format_salary(*args) == expected


def test_external_text_is_escaped():
    text = format_vacancy(vacancy(title="C++ <b>&</b>", company="<script>", url='https://example.com/?a=1&b="2"'))
    assert "C++ &lt;b&gt;&amp;&lt;/b&gt;" in text
    assert "<script>" not in text
    assert 'href="https://example.com/?a=1&amp;b=&quot;2&quot;"' in text


def test_longest_digest_fits_telegram_limit():
    subscription = Subscription(keyword="k" * 100, min_salary=100_000_000)
    item = vacancy(
        source="trudvsem",
        title="&" * 500,
        company="&" * 500,
        salary_from=100_000_000,
        salary_to=200_000_000,
        salary_currency="RUB",
    )
    text = format_digest(subscription, [item] * 15, total=1000)
    # Telegram считает длину после разбора разметки: без тегов и с раскрытыми &amp;
    assert len(unescape(re.sub(r"<[^>]+>", "", text))) <= 4096
