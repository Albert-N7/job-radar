"""Celery-приложение: брокер и хранилище результатов — Redis, расписание — Celery Beat.

Запуск локально (на Windows нужен --pool=solo: prefork-пул Celery там не работает):
    uv run python -m celery -A app.tasks.celery_app worker --pool=solo -l info
    uv run python -m celery -A app.tasks.celery_app beat -l info
В Docker: docker compose up -d worker beat
"""

from celery import Celery

from app.config import settings

celery_app = Celery(
    "job_radar",
    broker=settings.REDIS_URL,
    backend=settings.REDIS_URL,
    include=["app.tasks.collect", "app.tasks.notify"],
)

collect_interval_seconds = settings.COLLECT_INTERVAL_MINUTES * 60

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
    },
)
