"""Консольные команды.

Запуск:
    uv run python -m app.cli collect                    # все источники, слова из подписок
    uv run python -m app.cli collect -k python -k go    # по указанным словам
    uv run python -m app.cli collect -s habr --days 7   # один источник, за неделю
"""

import argparse
import asyncio
import logging
import sys

from app.config import settings
from app.database import async_session_maker, engine
from app.services.collector import collect_for_subscriptions
from app.services.sources import SOURCES, RetryingHttpClient, build_sources


async def run_collect(keywords: list[str] | None, source_names: list[str] | None, days: int) -> int:
    try:
        async with async_session_maker() as session, RetryingHttpClient() as http:
            sources = build_sources(http, source_names, period_days=days)
            result = await collect_for_subscriptions(session, sources, keywords)
    finally:
        await engine.dispose()

    if not result.items:
        print("Нет ключевых слов: создайте подписку или передайте -k <слово>")
        return 0

    for r in result.items:
        status = f"ошибка: {r.error}" if r.error else f"получено {r.fetched}, новых {r.inserted}"
        print(f"  {r.source:<10} {r.keyword:<20} {status}")
    print(f"Итого: получено {result.total_fetched}, новых {result.total_inserted}")
    return 1 if result.has_errors else 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="Job Radar CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    collect = sub.add_parser("collect", help="Собрать вакансии из источников")
    collect.add_argument(
        "-k", "--keyword", action="append", dest="keywords",
        help="Ключевое слово (можно несколько). По умолчанию — слова из подписок",
    )
    collect.add_argument(
        "-s", "--source", action="append", dest="sources", choices=sorted(SOURCES),
        help="Источник (можно несколько). По умолчанию — VACANCY_SOURCES из настроек",
    )
    collect.add_argument(
        "--days", type=int, default=settings.SEARCH_PERIOD_DAYS,
        help="Брать вакансии за последние N дней (где источник это поддерживает)",
    )

    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # httpx логирует каждый запрос на уровне INFO — это шум для консольной команды
    logging.getLogger("httpx").setLevel(logging.WARNING)

    if args.command == "collect":
        keywords = [k.strip().lower() for k in args.keywords] if args.keywords else None
        sys.exit(asyncio.run(run_collect(keywords, args.sources, args.days)))


if __name__ == "__main__":
    main()
