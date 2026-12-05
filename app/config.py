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
    HTTP_TIMEOUT_SECONDS: float = 10.0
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

    @property
    def DATABASE_URL(self) -> str:
        # Формируем ссылку для асинхронного подключения к PostgreSQL через драйвер asyncpg
        return f"postgresql+asyncpg://{self.DB_USER}:{self.DB_PASS}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"

    @property
    def enabled_sources(self) -> list[str]:
        return [name.strip().lower() for name in self.VACANCY_SOURCES.split(",") if name.strip()]

    # extra="ignore": лишние переменные в .env (например, от старых версий) не роняют запуск
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()
