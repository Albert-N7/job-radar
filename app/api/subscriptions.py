from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.security import require_api_key
from app.database import get_db
from app.models.subscription import Subscription
from app.repositories.subscription import SubscriptionRepository
from app.schemas.common import Page
from app.schemas.subscription import SubscriptionCreate, SubscriptionResponse, SubscriptionUpdate

# Ключ проверяется для всех эндпоинтов роутера: в подписках — chat_id пользователей
router = APIRouter(prefix="/subscriptions", tags=["Subscriptions"], dependencies=[Depends(require_api_key)])


# --- Зависимости (Dependency Injection) ---


def get_repository(db: Annotated[AsyncSession, Depends(get_db)]) -> SubscriptionRepository:
    return SubscriptionRepository(db)


RepoDep = Annotated[SubscriptionRepository, Depends(get_repository)]


async def get_subscription_or_404(subscription_id: int, repo: RepoDep) -> Subscription:
    subscription = await repo.get_by_id(subscription_id)
    if subscription is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Подписка не найдена")
    return subscription


SubscriptionDep = Annotated[Subscription, Depends(get_subscription_or_404)]


# --- Эндпоинты ---


@router.post("/", response_model=SubscriptionResponse, status_code=status.HTTP_201_CREATED)
async def create_subscription(payload: SubscriptionCreate, repo: RepoDep) -> Subscription:
    try:
        return await repo.create(
            keyword=payload.keyword,
            telegram_chat_id=payload.telegram_chat_id,
            min_salary=payload.min_salary,
        )
    except IntegrityError:
        # Дубликат поймал UniqueConstraint в БД — это надежно даже при параллельных запросах
        await repo.session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Такая подписка уже существует",
        ) from None  # для клиента это ожидаемый ответ, а не сбой: исходная ошибка не нужна


@router.get("/", response_model=Page[SubscriptionResponse])
async def list_subscriptions(
    repo: RepoDep,
    telegram_chat_id: Annotated[int | None, Query(description="Фильтр по чату")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[SubscriptionResponse]:
    items, total = await repo.paginate(telegram_chat_id=telegram_chat_id, limit=limit, offset=offset)
    return Page[SubscriptionResponse](
        items=[SubscriptionResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{subscription_id}", response_model=SubscriptionResponse)
async def get_subscription(subscription: SubscriptionDep) -> Subscription:
    return subscription


@router.patch("/{subscription_id}", response_model=SubscriptionResponse)
async def update_subscription(
    payload: SubscriptionUpdate, subscription: SubscriptionDep, repo: RepoDep
) -> Subscription:
    # exclude_unset=True: меняем только те поля, которые клиент реально прислал
    return await repo.update(subscription, **payload.model_dump(exclude_unset=True))


@router.delete("/{subscription_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_subscription(subscription: SubscriptionDep, repo: RepoDep) -> Response:
    await repo.delete(subscription)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
