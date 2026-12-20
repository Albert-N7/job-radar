"""Консольные команды.

Запуск:
    uv run python -m app.cli collect                    # все источники, слова из подписок
    uv run python -m app.cli collect -k python -k go    # по указанным словам
    uv run python -m app.cli collect -s habr --days 7   # один источник, за неделю
    uv run python -m app.cli rates                      # обновить курсы валют ЦБ
    uv run python -m app.cli cleanup                    # удалить устаревшие вакансии
"""

import argparse
import asyncio
import logging
import sys

from app.config import settings
from app.services.collector import run_collection
from app.services.currency import CurrencyRatesError, update_currency_rates
from app.services.maintenance import delete_outdated_vacancies
from app.services.sources import SOURCES


async def run_collect(keywords: list[str] | None, source_names: list[str] | None, days: int) -> int:
    result = await run_collection(keywords, source_names, period_days=days)

    if not result.items:
        print("Нет ключевых слов: создайте подписку или передайте -k <слово>")
        return 0

    for r in result.items:
        status = (
            f"ошибка: {r.error}" if r.error else f"получено {r.fetched}, новых {r.inserted}, устаревших {r.outdated}"
        )
        print(f"  {r.source:<10} {r.keyword:<20} {status}")
    print(f"Итого: получено {result.total_fetched}, новых {result.total_inserted}")
    return 1 if result.has_errors else 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="Job Radar CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    collect = sub.add_parser("collect", help="Собрать вакансии из источников")
    collect.add_argument(
        "-k",
        "--keyword",
        action="append",
        dest="keywords",
        help="Ключевое слово (можно несколько). По умолчанию — слова из подписок",
    )
    collect.add_argument(
        "-s",
        "--source",
        action="append",
        dest="sources",
        choices=sorted(SOURCES),
        help="Источник (можно несколько). По умолчанию — VACANCY_SOURCES из настроек",
    )
    collect.add_argument(
        "--days",
        type=int,
        default=settings.SEARCH_PERIOD_DAYS,
        help="Брать вакансии за последние N дней (где источник это поддерживает)",
    )

    sub.add_parser("rates", help="Обновить курсы валют ЦБ РФ")
    sub.add_parser("cleanup", help=f"Удалить вакансии старше {settings.VACANCY_RETENTION_DAYS} дней")

    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx логирует каждый запрос на уровне INFO — это шум для консольной команды
    logging.getLogger("httpx").setLevel(logging.WARNING)

    if args.command == "collect":
        keywords = [k.strip().lower() for k in args.keywords] if args.keywords else None
        sys.exit(asyncio.run(run_collect(keywords, args.sources, args.days)))
    elif args.command == "rates":
        try:
            print(f"Курсы обновлены: {asyncio.run(update_currency_rates())} валют")
        except CurrencyRatesError as exc:
            sys.exit(f"Не удалось обновить курсы: {exc}")
    elif args.command == "cleanup":
        print(f"Удалено вакансий: {asyncio.run(delete_outdated_vacancies())}")


if __name__ == "__main__":
    main()
