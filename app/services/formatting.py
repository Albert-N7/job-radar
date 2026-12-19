"""Тексты сообщений Telegram (HTML-разметка).

Названия вакансий и компаний приходят с чужих сайтов, поэтому всё экранируется через html.escape:
иначе "<" в названии сломало бы разметку и Telegram отклонил бы сообщение целиком.
"""

from collections.abc import Sequence
from html import escape

from app.models.subscription import Subscription
from app.models.vacancy import Vacancy

SOURCE_TITLES = {"habr": "Хабр Карьера", "trudvsem": "Работа России"}
CURRENCY_SIGNS = {"RUB": "₽", "USD": "$", "EUR": "€", "KZT": "₸"}

# Лимит Telegram — 4096 символов на сообщение. С такой обрезкой 15 вакансий всегда помещаются
MAX_TITLE = 120
MAX_COMPANY = 60


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def format_amount(value: int) -> str:
    return f"{value:,}".replace(",", " ")  # 200000 → 200 000


def format_salary(salary_from: int | None, salary_to: int | None, currency: str | None) -> str | None:
    if salary_from is None and salary_to is None:
        return None
    if salary_from is not None and salary_to is not None and salary_from != salary_to:
        amount = f"{format_amount(salary_from)} – {format_amount(salary_to)}"
    elif salary_from is not None and salary_to is not None:
        amount = format_amount(salary_from)
    elif salary_from is not None:
        amount = f"от {format_amount(salary_from)}"
    else:
        amount = f"до {format_amount(salary_to)}"
    sign = CURRENCY_SIGNS.get(currency, currency) if currency else None
    return f"{amount} {sign}" if sign else amount


def format_subscription(subscription: Subscription) -> str:
    text = f"«{escape(subscription.keyword)}»"
    if subscription.min_salary:
        text += f" от {format_amount(subscription.min_salary)} ₽"
    return text


def format_vacancy(vacancy: Vacancy) -> str:
    title = escape(_cut(vacancy.title, MAX_TITLE))
    company = escape(_cut(vacancy.company, MAX_COMPANY))
    salary = format_salary(vacancy.salary_from, vacancy.salary_to, vacancy.salary_currency)
    source = SOURCE_TITLES.get(vacancy.source, vacancy.source)
    return (
        f'<b><a href="{escape(vacancy.url, quote=True)}">{title}</a></b>\n'
        f"{company}\n"
        f"{escape(salary) if salary else 'Зарплата не указана'} · {escape(source)}"
    )


def format_digest(subscription: Subscription, vacancies: Sequence[Vacancy], total: int) -> str:
    parts = [f"Новые вакансии по подписке {format_subscription(subscription)}"]
    parts += [format_vacancy(vacancy) for vacancy in vacancies]
    rest = total - len(vacancies)
    if rest > 0:
        parts.append(f"Ещё {rest} пришлю после следующей проверки.")
    return "\n\n".join(parts)
