from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    DB_HOST: str
    DB_PORT: int
    DB_USER: str
    DB_PASS: str
    DB_NAME: str

    # Включает логирование SQL-запросов. В продакшене должно быть False.
    DEBUG: bool = False

    @property
    def DATABASE_URL(self) -> str:
        # Формируем ссылку для асинхронного подключения к PostgreSQL через драйвер asyncpg
        return f"postgresql+asyncpg://{self.DB_USER}:{self.DB_PASS}@{self.DB_HOST}:{self.DB_PORT}/{self.DB_NAME}"

    model_config = SettingsConfigDict(env_file=".env")


settings = Settings()
