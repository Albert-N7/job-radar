"""Ручной запуск сбора вакансий через API.

Паттерн "асинхронная операция": POST не ждет окончания сбора (это минуты),
а ставит задачу в очередь и сразу отвечает 202 Accepted с id задачи.
Клиент потом проверяет статус через GET /collect/{task_id}.

Эндпоинты объявлены через обычный def, а не async def: вызовы Celery (.delay, AsyncResult)
синхронно ходят в Redis. FastAPI выполняет def-эндпоинты в пуле потоков,
поэтому они не блокируют цикл событий и другие запросы.
"""

from celery.result import AsyncResult
from fastapi import APIRouter, Depends, HTTPException, status
from kombu.exceptions import OperationalError as BrokerError

from app.api.security import require_api_key
from app.schemas.collect import CollectRequest, CollectTaskResponse, CollectTaskStatus
from app.tasks.celery_app import celery_app
from app.tasks.collect import collect_vacancies_task

# Без ключа любой мог бы заставлять сервис раз за разом нагружать сайты-источники
router = APIRouter(prefix="/collect", tags=["Collect"], dependencies=[Depends(require_api_key)])


@router.post("/", response_model=CollectTaskResponse, status_code=status.HTTP_202_ACCEPTED)
def trigger_collect(payload: CollectRequest | None = None) -> CollectTaskResponse:
    payload = payload or CollectRequest()
    try:
        task = collect_vacancies_task.delay(keywords=payload.keywords, sources=payload.sources)
    except BrokerError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Очередь задач недоступна (Redis не отвечает)",
        ) from exc
    return CollectTaskResponse(task_id=task.id, status="queued")


@router.get("/{task_id}", response_model=CollectTaskStatus)
def get_collect_status(task_id: str) -> CollectTaskStatus:
    result = AsyncResult(task_id, app=celery_app)
    response = CollectTaskStatus(task_id=task_id, status=result.status)
    if result.successful():
        response.result = result.result
    elif result.failed():
        response.error = repr(result.result)
    return response
