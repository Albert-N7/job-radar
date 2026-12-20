from collections.abc import AsyncIterator, Set
from datetime import UTC, datetime, timedelta
from typing import Any

from app.services.collector import collect_vacancies
from app.services.sources.base import SourceError, VacancyData, VacancySource


class FakeSource(VacancySource):
    """Источник-заглушка: отдает заранее заданные вакансии или падает."""

    def __init__(
        self,
        name: str,
        data: dict[str, list[str]],
        fail_on: Set[str] = frozenset(),
        published: dict[str, datetime] | None = None,
    ):
        super().__init__(http=None, max_pages=1)  # type: ignore[arg-type]
        self.name = name  # type: ignore[misc]
        self.data = data
        self.fail_on = fail_on
        self.published = published or {}

    async def fetch(self, keyword: str) -> AsyncIterator[VacancyData]:
        if keyword in self.fail_on:
            raise SourceError(f"{self.name} недоступен")
        for external_id in self.data.get(keyword, []):
            yield VacancyData(
                source=self.name,
                external_id=external_id,
                title="T",
                company="C",
                url="https://x",
                published_at=self.published.get(external_id),
            )


class FakeVacancyRepository:
    """Хранит строки в памяти и, как настоящая БД, игнорирует дубли (source, external_id)."""

    def __init__(self):
        self.rows: dict[tuple[str, str], dict[str, Any]] = {}
        self.found_by: set[tuple[str, str, str]] = set()

    async def save_found(self, rows: list[dict[str, Any]], keyword: str) -> int:
        inserted = 0
        for row in rows:
            key = (row["source"], row["external_id"])
            self.found_by.add((keyword, *key))
            if key not in self.rows:
                self.rows[key] = row
                inserted += 1
        return inserted


async def test_collects_from_all_sources_and_keywords():
    habr = FakeSource("habr", {"python": ["1", "2"], "go": ["3"]})
    trudvsem = FakeSource("trudvsem", {"python": ["1"]})  # тот же id, но другой источник — не дубль
    repo = FakeVacancyRepository()

    result = await collect_vacancies(sources=[habr, trudvsem], keywords=["python", "go"], vacancy_repo=repo)

    summary = {(r.source, r.keyword): (r.fetched, r.inserted, r.error) for r in result.items}
    assert summary == {
        ("habr", "python"): (2, 2, None),
        ("trudvsem", "python"): (1, 1, None),
        ("habr", "go"): (1, 1, None),
        ("trudvsem", "go"): (0, 0, None),
    }
    assert result.total_inserted == 4
    assert ("trudvsem", "1") in repo.rows and ("habr", "1") in repo.rows


async def test_failing_source_does_not_stop_others():
    broken = FakeSource("habr", {}, fail_on={"python"})
    working = FakeSource("trudvsem", {"python": ["10", "11"]})
    repo = FakeVacancyRepository()

    result = await collect_vacancies(sources=[broken, working], keywords=["python"], vacancy_repo=repo)

    by_source = {r.source: r for r in result.items}
    assert by_source["habr"].error == "habr недоступен"
    assert by_source["trudvsem"].inserted == 2
    assert result.has_errors


async def test_repeated_collection_inserts_nothing_new():
    source = FakeSource("habr", {"python": ["1", "2"]})
    repo = FakeVacancyRepository()

    await collect_vacancies(sources=[source], keywords=["python"], vacancy_repo=repo)
    second = await collect_vacancies(sources=[source], keywords=["python"], vacancy_repo=repo)

    assert second.total_fetched == 2
    assert second.total_inserted == 0


async def test_vacancy_is_linked_to_every_keyword_that_found_it():
    source = FakeSource("habr", {"python": ["1"], "fastapi": ["1"]})
    repo = FakeVacancyRepository()

    result = await collect_vacancies(sources=[source], keywords=["python", "fastapi"], vacancy_repo=repo)

    assert result.total_inserted == 1
    assert repo.found_by == {("python", "habr", "1"), ("fastapi", "habr", "1")}


async def test_outdated_vacancies_are_not_saved():
    now = datetime.now(UTC)
    source = FakeSource(
        "trudvsem",
        {"python": ["fresh", "old", "naive_old", "no_date"]},
        published={
            "fresh": now - timedelta(days=29),
            "old": now - timedelta(days=31),
            "naive_old": (now - timedelta(days=31)).replace(tzinfo=None),  # дата без часового пояса
        },
    )
    repo = FakeVacancyRepository()

    result = await collect_vacancies(sources=[source], keywords=["python"], vacancy_repo=repo, retention_days=30)

    [item] = result.items
    assert (item.fetched, item.inserted, item.outdated) == (4, 2, 2)
    assert set(repo.rows) == {("trudvsem", "fresh"), ("trudvsem", "no_date")}


async def test_no_keywords_means_no_requests():
    result = await collect_vacancies(
        sources=[FakeSource("habr", {})], keywords=[], vacancy_repo=FakeVacancyRepository()
    )
    assert result.items == []
