import pytest
from redis.exceptions import LockError
from sqlalchemy.exc import OperationalError

from app.services.collector import CollectResult, FetchResult
from app.tasks import collect as collect_module
from app.tasks.celery_app import celery_app, collect_interval_seconds


class FakeLock:
    def __init__(self, acquired: bool = True, release_error: bool = False):
        self.acquired = acquired
        self.release_error = release_error
        self.released = False

    def acquire(self, blocking: bool = True) -> bool:
        assert blocking is False  # задача не должна ждать блокировку
        return self.acquired

    def release(self) -> None:
        self.released = True
        if self.release_error:
            raise LockError("expired")


class FakeRedis:
    def __init__(self, lock: FakeLock):
        self._lock = lock
        self.lock_args: tuple = ()

    def lock(self, name: str, timeout: int) -> FakeLock:
        self.lock_args = (name, timeout)
        return self._lock


@pytest.fixture
def fake_lock(monkeypatch):
    lock = FakeLock()
    fake_redis = FakeRedis(lock)
    monkeypatch.setattr(collect_module, "get_redis", lambda: fake_redis)
    return lock


def stub_collection(monkeypatch, result=None, error: Exception | None = None):
    calls = []

    async def fake_run_collection(keywords, sources):
        calls.append((keywords, sources))
        if error:
            raise error
        return result or CollectResult()

    monkeypatch.setattr(collect_module, "run_collection", fake_run_collection)
    return calls


def test_task_runs_collection_and_returns_report(monkeypatch, fake_lock):
    result = CollectResult(items=[FetchResult(source="habr", keyword="python", fetched=5, inserted=3)])
    calls = stub_collection(monkeypatch, result)

    report = collect_module.collect_vacancies_task.run(keywords=["python"], sources=["habr"])

    assert calls == [(["python"], ["habr"])]
    assert report["status"] == "ok"
    assert (report["fetched"], report["inserted"]) == (5, 3)
    assert report["items"][0] == {"source": "habr", "keyword": "python", "fetched": 5, "inserted": 3, "error": None}
    assert fake_lock.released


def test_task_is_skipped_when_collection_already_running(monkeypatch, fake_lock):
    fake_lock.acquired = False
    calls = stub_collection(monkeypatch)

    report = collect_module.collect_vacancies_task.run()

    assert report["status"] == "skipped"
    assert calls == []  # сбор не запускался
    assert not fake_lock.released  # чужую блокировку не трогаем


def test_lock_is_released_even_if_collection_fails(monkeypatch, fake_lock):
    stub_collection(monkeypatch, error=OperationalError("SELECT 1", {}, Exception("db down")))

    with pytest.raises(OperationalError):
        collect_module.collect_vacancies_task.run()
    assert fake_lock.released


def test_expired_lock_does_not_break_successful_collection(monkeypatch, fake_lock):
    fake_lock.release_error = True
    stub_collection(monkeypatch)
    assert collect_module.collect_vacancies_task.run()["status"] == "ok"


def test_task_retries_on_database_errors():
    task = collect_module.collect_vacancies_task
    assert any(issubclass(OperationalError, exc) for exc in task.autoretry_for)
    assert task.max_retries == 3


def test_beat_schedule_runs_collection_periodically():
    entry = celery_app.conf.beat_schedule["collect-vacancies"]
    assert entry["task"] == collect_module.collect_vacancies_task.name
    assert entry["schedule"] == collect_interval_seconds
    assert entry["options"]["expires"] == collect_interval_seconds


def test_celery_accepts_only_json():
    assert celery_app.conf.accept_content == ["json"]
    assert celery_app.conf.task_acks_late is True
