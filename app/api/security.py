"""Защита REST API ключом в заголовке X-API-Key.

Почему ключ, а не логин и пароль: API вызывают не люди, а скрипты и сервисы (админка, другой бэкенд).
Обычные пользователи управляют подписками через Telegram-бота: там личность подтверждает сам Telegram.
"""

import secrets
from typing import Annotated

from fastapi import HTTPException, Security, status
from fastapi.security import APIKeyHeader

from app.config import settings

# auto_error=False: на отсутствующий ключ отвечаем сами, понятным сообщением.
# Схема попадает в OpenAPI: в Swagger UI появляется кнопка Authorize
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="Ключ из настройки API_KEY")


def require_api_key(api_key: Annotated[str | None, Security(api_key_header)]) -> None:
    expected = settings.API_KEY.get_secret_value()
    if not expected:
        # Без ключа в настройках эндпоинты выключены: открытый по умолчанию API хуже, чем неработающий
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="API выключен: задайте API_KEY в настройках",
        )
    # compare_digest сравнивает за одинаковое время: по скорости ответа нельзя подбирать ключ посимвольно
    if api_key is None or not secrets.compare_digest(api_key.encode(), expected.encode()):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Нужен правильный ключ в заголовке X-API-Key",
            headers={"WWW-Authenticate": "ApiKey"},
        )
