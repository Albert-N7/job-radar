from typing import Annotated

from fastapi import Depends, FastAPI
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.collect import router as collect_router
from app.api.subscriptions import router as subscriptions_router
from app.api.vacancies import router as vacancies_router
from app.database import get_db

app = FastAPI(
    title="Job Radar API",
    description="Умный радар IT-вакансий",
    version="0.1.0",
)

app.include_router(subscriptions_router)
app.include_router(vacancies_router)
app.include_router(collect_router)


# response_model=None: функция возвращает то словарь, то готовый JSONResponse, и строить схему по аннотации не нужно
@app.get("/health", tags=["System"], response_model=None)
async def health_check(db: Annotated[AsyncSession, Depends(get_db)]) -> dict[str, str] | JSONResponse:
    # Тестовый SQL-запрос: если база недоступна, честно отвечаем 503, а не падаем с 500
    try:
        await db.execute(text("SELECT 1"))
    except (SQLAlchemyError, OSError):
        return JSONResponse(
            status_code=503,
            content={"status": "degraded", "database": "unavailable"},
        )
    return {"status": "ok", "database": "connected"}
