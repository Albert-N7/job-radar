from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    DB_HOST: str
    DB_PORT: int
    DB_USER: str
    DB_PASS: str
    DB_NAME: str

    # Включает логирование SQL-запросов. В продакшене должно быть False.
    DEBUG: bool = False

    # --- hh.ru API ---
    HH_API_URL: str = "https://api.hh.ru"
    # hh.ru требует User-Agent вида "AppName/1.0 (contact@email)"
    HH_USER_AGENT: str = "JobRadar/0.1"
    # Токен приложения с https://dev.hh.ru/admin. Без него поиск упирается в капчу (403).
    # SecretStr не дает токену случайно попасть в логи и repr()
    HH_ACCESS_TOKEN: SecretStr | None = None
    HH_TIMEOUT_SECONDS: float = 10.0
    HH_MAX_RETRIES: int = 3
    HH_PER_PAGE: int = 100  # максимум по документации hh.ru
    HH_MAX_PAGES: int = 5
    # Искать вакансии, опубликованные за последние N дней (параметр period, максимум 30)
    HH_SEARCH_PERIOD_DAYS: int = 1

    @property
    def DATABASE_URL(self) -> str:
        # Формируем ссылку для асинхронного подключения к PostgreSQL через драйвер asyncpg
        return f"postgresql+asyncpg://{self.DB_USER}:{self.DB_PASS}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"

    model_config = SettingsConfigDict(env_file=".env")


settings = Settings()
