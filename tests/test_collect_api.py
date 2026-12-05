from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from kombu.exceptions import OperationalError as BrokerError

from app.api import collect as collect_api
from app.main import app


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def queued(monkeypatch):
    """Подменяет постановку задачи в очередь — Redis в юнит-тестах не нужен."""
    calls = []

    def fake_delay(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(id="task-123")

    monkeypatch.setattr(collect_api.collect_vacancies_task, "delay", fake_delay)
    return calls


def test_trigger_without_body_uses_defaults(client, queued):
    response = client.post("/collect/")
    assert response.status_code == 202
    assert response.json() == {"task_id": "task-123", "status": "queued"}
    assert queued == [{"keywords": None, "sources": None}]


def test_trigger_normalizes_keywords_and_deduplicates(client, queued):
    response = client.post("/collect/", json={"keywords": [" Python ", "python", "Go"], "sources": ["habr"]})
    assert response.status_code == 202
    assert queued == [{"keywords": ["python", "go"], "sources": ["habr"]}]


@pytest.mark.parametrize(
    "body",
    [{"sources": ["hh"]}, {"keywords": ["x"]}, {"keywords": []}],
)
def test_trigger_validates_input(client, queued, body):
    assert client.post("/collect/", json=body).status_code == 422
    assert queued == []


def test_trigger_returns_503_when_broker_is_down(client, monkeypatch):
    def broken_delay(**kwargs):
        raise BrokerError("redis down")

    monkeypatch.setattr(collect_api.collect_vacancies_task, "delay", broken_delay)
    assert client.post("/collect/").status_code == 503


class FakeAsyncResult:
    def __init__(self, status: str, result=None):
        self.status = status
        self.result = result

    def successful(self) -> bool:
        return self.status == "SUCCESS"

    def failed(self) -> bool:
        return self.status == "FAILURE"


@pytest.mark.parametrize(
    ("fake", "expected"),
    [
        (FakeAsyncResult("PENDING"), {"status": "PENDING", "result": None, "error": None}),
        (
            FakeAsyncResult("SUCCESS", {"status": "ok", "fetched": 10, "inserted": 2}),
            {"status": "SUCCESS", "result": {"status": "ok", "fetched": 10, "inserted": 2}, "error": None},
        ),
        (FakeAsyncResult("FAILURE", ValueError("boom")), {"status": "FAILURE", "result": None, "error": "ValueError('boom')"}),
    ],
)
def test_status_endpoint(client, monkeypatch, fake, expected):
    monkeypatch.setattr(collect_api, "AsyncResult", lambda task_id, app: fake)
    response = client.get("/collect/task-123")
    assert response.status_code == 200
    assert response.json() == {"task_id": "task-123", **expected}
