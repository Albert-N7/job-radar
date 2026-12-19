from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    DB_HOST: str
    DB_PORT: int
    DB_USER: str
    DB_PASS: str
    DB_NAME: str

    # Включает логирование SQL-запросов. В продакшене должно быть False.
    DEBUG: bool = False

    # --- HTTP-запросы к источникам вакансий ---
    # Вежливо представляемся сайтам; можно дописать контакт: "JobRadar/0.1 (you@example.com)"
    HTTP_USER_AGENT: str = "JobRadar/0.1"
    # С запасом: API «Работы России» временами отвечает по 15 секунд
    HTTP_TIMEOUT_SECONDS: float = 30.0
    HTTP_MAX_RETRIES: int = 3

    # --- Источники вакансий ---
    # Через запятую: habr, trudvsem
    VACANCY_SOURCES: str = "habr,trudvsem"
    # Сколько страниц выдачи обходить на одно ключевое слово в каждом источнике
    SOURCE_MAX_PAGES: int = 3
    # Брать вакансии, обновленные за последние N дней (если источник умеет фильтровать по дате)
    SEARCH_PERIOD_DAYS: int = 1
    # Сколько запросов к источникам выполнять одновременно
    COLLECT_CONCURRENCY: int = 4

    # --- Фоновые задачи (Celery + Redis) ---
    REDIS_URL: str = "redis://localhost:6379/0"
    # Как часто Celery Beat запускает сбор вакансий
    COLLECT_INTERVAL_MINUTES: int = 15
    # Время жизни блокировки сбора: должно быть больше самого долгого сбора.
    # Если воркер упадет посреди сбора, блокировка снимется сама через это время.
    COLLECT_LOCK_TIMEOUT_SECONDS: int = 600

    # --- Telegram ---
    # Токен от @BotFather. SecretStr не дает ему случайно попасть в логи и repr().
    # Пустой токен = бот и уведомления выключены, остальное работает.
    TELEGRAM_BOT_TOKEN: SecretStr = SecretStr("")
    # Свой адрес нужен для локального Bot API сервера или для тестов
    TELEGRAM_API_URL: str = "https://api.telegram.org"
    # Сколько вакансий слать по одной подписке за раз; остальные придут после следующего сбора.
    # Больше 15 нельзя: сообщение может превысить лимит Telegram в 4096 символов
    NOTIFY_BATCH_SIZE: int = Field(10, ge=1, le=15)
    # Новому подписчику присылаем вакансии не старше N дней до подписки, а не весь архив
    NOTIFY_FRESH_DAYS: int = 3
    # Каждое новое слово — это лишние запросы к сайтам, поэтому число подписок ограничено
    MAX_SUBSCRIPTIONS_PER_CHAT: int = 10

    @property
    def DATABASE_URL(self) -> str:
        # Формируем ссылку для асинхронного подключения к PostgreSQL через драйвер asyncpg
        return f"postgresql+asyncpg://{self.DB_USER}:{self.DB_PASS}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"

    @property
    def enabled_sources(self) -> list[str]:
        return [name.strip().lower() for name in self.VACANCY_SOURCES.split(",") if name.strip()]

    @property
    def telegram_enabled(self) -> bool:
        return bool(self.TELEGRAM_BOT_TOKEN.get_secret_value())

    # extra="ignore": лишние переменные в .env (например, от старых версий) не роняют запуск
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
