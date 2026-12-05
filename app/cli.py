"""Консольные команды.

Запуск:
    uv run python -m app.cli collect                  # по ключевым словам всех подписок
    uv run python -m app.cli collect -k python -k go  # по указанным словам
"""

import argparse
import asyncio
import logging
import sys

from app.database import async_session_maker, engine
from app.services.collector import collect_vacancies
from app.services.hh_client import HHAuthError, HHClient


async def run_collect(keywords: list[str] | None) -> int:
    try:
        async with async_session_maker() as session, HHClient() as client:
            result = await collect_vacancies(session, client, keywords)
    except HHAuthError as exc:
        print(f"Ошибка доступа к hh.ru: {exc}", file=sys.stderr)
        return 1
    finally:
        await engine.dispose()

    if not result.keywords:
        print("Нет ключевых слов: создайте подписку или передайте -k <слово>")
        return 0

    for k in result.keywords:
        status = f"ошибка: {k.error}" if k.error else f"получено {k.fetched}, новых {k.inserted}"
        print(f"  {k.keyword:<20} {status}")
    print(f"Итого: получено {result.total_fetched}, новых {result.total_inserted}")
    return 1 if any(k.error for k in result.keywords) else 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="Job Radar CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    collect = sub.add_parser("collect", help="Собрать вакансии с hh.ru")
    collect.add_argument(
        "-k", "--keyword", action="append", dest="keywords",
        help="Ключевое слово (можно несколько). По умолчанию — слова из подписок",
    )

    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.command == "collect":
        keywords = [k.strip().lower() for k in args.keywords] if args.keywords else None
        sys.exit(asyncio.run(run_collect(keywords)))


if __name__ == "__main__":
    main()
