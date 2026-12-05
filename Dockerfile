# Один образ для всех процессов приложения: API, Celery worker, Celery beat, миграции.
# Какой процесс запустить, задает command в docker-compose.yml.
FROM python:3.12-slim

# uv — из официального образа, версия зафиксирована
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /uvx /bin/

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONPATH=/app \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Сначала только зависимости: этот слой кешируется и пересобирается,
# лишь когда меняются pyproject.toml / uv.lock, а не при каждой правке кода
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-install-project

COPY . .

# Не запускаем приложение от root
RUN useradd --create-home --uid 1000 appuser
USER appuser

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
