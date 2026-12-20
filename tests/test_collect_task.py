import pytest
from pydantic import SecretStr
from sqlalchemy.exc import OperationalError

from app.config import settings
from app.services.collector import CollectResult, FetchResult
from app.tasks import collect as collect_module
from app.tasks import locks
from app.tasks.celery_app import celery_app, collect_interval_seconds
from app.tasks.notify import send_notifications_task
from tests.fakes import FakeLock, FakeRedis


@pytest.fixture
def fake_lock(monkeypatch):
    lock = FakeLock()
    monkeypatch.setattr(locks, "get_redis", lambda: FakeRedis(lock))
    return lock


@pytest.fixture
def queued_notifications(monkeypatch):
    """Вместо постановки в очередь Redis запоминает, что рассылку запустили."""
    calls = []
    monkeypatch.setattr(send_notifications_task, "delay", lambda: calls.append(1))
    return calls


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
    assert report["items"][0] == {
        "source": "habr",
        "keyword": "python",
        "fetched": 5,
        "inserted": 3,
        "outdated": 0,
        "error": None,
    }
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


def test_notifications_are_queued_after_collection(monkeypatch, fake_lock, queued_notifications):
    monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", SecretStr("1:token"))
    stub_collection(monkeypatch)
    collect_module.collect_vacancies_task.run()
    assert len(queued_notifications) == 1


def test_notifications_are_not_queued_without_token(monkeypatch, fake_lock, queued_notifications):
    stub_collection(monkeypatch)
    collect_module.collect_vacancies_task.run()
    assert queued_notifications == []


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
