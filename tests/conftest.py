import os

# Настройки читаются при импорте app.config. Значения по умолчанию позволяют
# запускать юнит-тесты без .env (например, в CI). Реальный .env имеет приоритет.
for key, value in {
    "DB_HOST": "localhost",
    "DB_PORT": "5432",
    "DB_USER": "test",
    "DB_PASS": "test",
    "DB_NAME": "test",
}.items():
    os.environ.setdefault(key, value)
