import pytest
from pydantic import SecretStr

from app.config import settings
from app.services.notifier import NotifyResult
from app.tasks import locks
from app.tasks import notify as notify_module
from tests.fakes import FakeLock, FakeRedis


@pytest.fixture
def runs(monkeypatch):
    calls = []

    async def fake_run_notifications():
        calls.append(1)
        return NotifyResult(messages=2, vacancies=5)

    monkeypatch.setattr(notify_module, "run_notifications", fake_run_notifications)
    monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", SecretStr("1:token"))
    return calls


@pytest.mark.parametrize(("acquired", "status", "run_count"), [(True, "ok", 1), (False, "skipped", 0)])
def test_parallel_mailing_is_skipped(monkeypatch, runs, acquired, status, run_count):
    lock = FakeLock(acquired=acquired)
    monkeypatch.setattr(locks, "get_redis", lambda: FakeRedis(lock))
    assert notify_module.send_notifications_task.run()["status"] == status
    assert len(runs) == run_count
    assert lock.released is acquired


def test_nothing_is_sent_without_token(monkeypatch, runs):
    monkeypatch.setattr(settings, "TELEGRAM_BOT_TOKEN", SecretStr(""))
    assert notify_module.send_notifications_task.run()["status"] == "skipped"
    assert runs == []
