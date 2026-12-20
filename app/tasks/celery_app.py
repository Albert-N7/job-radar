"""Celery-приложение: брокер и хранилище результатов — Redis, расписание — Celery Beat.

Запуск локально (на Windows нужен --pool=solo: prefork-пул Celery там не работает):
    uv run python -m celery -A app.tasks.celery_app worker --pool=solo -l info
    uv run python -m celery -A app.tasks.celery_app beat -l info
В Docker: docker compose up -d worker beat
"""

from typing import Any

from celery import Celery
from celery.signals import worker_ready

from app.config import settings

celery_app = Celery(
    "job_radar",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=["app.tasks.collect", "app.tasks.notify", "app.tasks.maintenance"],
)

collect_interval_seconds = settings.COLLECT_INTERVAL_MINUTES * 60
RATES_INTERVAL_SECONDS = 6 * 60 * 60
CLEANUP_INTERVAL_SECONDS = 24 * 60 * 60

celery_app.conf.update(
    # Только JSON: pickle позволил бы выполнить произвольный код из сообщения в очереди
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    result_expires=3600,  # результаты задач хранятся в Redis час
    # Подтверждать задачу ПОСЛЕ выполнения: если воркер упадет, задача вернется в очередь.
    # Безопасно: сбор идемпотентен (ON CONFLICT DO NOTHING), а рассылка пропускает уже отправленное.
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,  # не забирать задачи впрок: сбор долгий
    broker_connection_retry_on_startup=True,
    beat_schedule={
        "collect-vacancies": {
            "task": "app.tasks.collect.collect_vacancies_task",
            "schedule": collect_interval_seconds,
            # Если воркер долго лежал, устаревшие запуски не копятся: задача "протухает"
            # к следующему плановому запуску
            "options": {"expires": collect_interval_seconds},
        },
        # ЦБ обновляет курсы раз в день; несколько запусков в сутки — запас на случай сбоя
        "update-currency-rates": {
            "task": "app.tasks.maintenance.update_currency_rates_task",
            "schedule": RATES_INTERVAL_SECONDS,
            "options": {"expires": RATES_INTERVAL_SECONDS},
        },
        "cleanup-vacancies": {
            "task": "app.tasks.maintenance.cleanup_vacancies_task",
            "schedule": CLEANUP_INTERVAL_SECONDS,
            "options": {"expires": CLEANUP_INTERVAL_SECONDS},
        },
    },
)


@worker_ready.connect
def load_rates_on_start(**kwargs: Any) -> None:
    """Beat впервые обновит курсы только через RATES_INTERVAL_SECONDS — после старта воркера не ждем."""
    celery_app.send_task("app.tasks.maintenance.update_currency_rates_task")
