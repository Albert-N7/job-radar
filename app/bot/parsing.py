"""Разбор аргументов команды /subscribe."""

import re

# Число в конце строки: 200000, "200 000", 200k, 200к
# "*?" — ленивый поиск: иначе из "python 200 000" в ключевое слово попало бы "python 200"
SALARY_RE = re.compile(
    r"^(?P<keyword>.*?\S)\s+(?P<number>\d{1,3}(?:[ _]\d{3})+|\d+)(?P<thousands>[kк])?$",
    re.IGNORECASE,
)

# Меньшие числа считаем частью запроса: "java 17", "python 3" — это не зарплата
MIN_REASONABLE_SALARY = 1000
MAX_SALARY = 100_000_000


def parse_subscribe_args(args: str) -> tuple[str, int | None]:
    """ "python backend 200к" → ("python backend", 200000); "java 17" → ("java 17", None)."""
    args = " ".join(args.split())
    match = SALARY_RE.match(args)
    if not match:
        return args, None

    salary = int(re.sub(r"[ _]", "", match["number"]))
    if match["thousands"]:
        salary *= 1000
    if not MIN_REASONABLE_SALARY <= salary <= MAX_SALARY:
        return args, None
    return match["keyword"], salary
