import pytest
from pydantic import ValidationError

from app.config import Settings
from app.tasks import maintenance
from app.tasks.celery_app import celery_app


def test_maintenance_tasks_are_scheduled():
    schedule = celery_app.conf.beat_schedule
    assert schedule["update-currency-rates"]["task"] == maintenance.update_currency_rates_task.name
    assert schedule["cleanup-vacancies"]["task"] == maintenance.cleanup_vacancies_task.name


def test_tasks_report_results(monkeypatch):
    async def fake_rates():
        return 54

    async def fake_cleanup():
        return 7

    monkeypatch.setattr(maintenance, "update_currency_rates", fake_rates)
    monkeypatch.setattr(maintenance, "delete_outdated_vacancies", fake_cleanup)
    assert maintenance.update_currency_rates_task.run() == {"status": "ok", "currencies": 54}
    assert maintenance.cleanup_vacancies_task.run() == {"status": "ok", "deleted": 7}


def test_retention_must_exceed_notification_window():
    with pytest.raises(ValidationError, match="VACANCY_RETENTION_DAYS"):
        Settings(VACANCY_RETENTION_DAYS=3, NOTIFY_FRESH_DAYS=3)
