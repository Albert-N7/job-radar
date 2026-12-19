"""Распределенная блокировка на Redis: видна всем воркерам, даже на разных машинах."""

import logging
from collections.abc import Iterator
from contextlib import contextmanager

import redis
from redis.exceptions import LockError

from app.config import settings

logger = logging.getLogger(__name__)


def get_redis() -> redis.Redis:
    return redis.Redis.from_url(settings.REDIS_URL)


@contextmanager
def redis_lock(name: str, timeout: int) -> Iterator[bool]:
    """Пытается взять блокировку, не дожидаясь ее. Отдает True, если получилось.

    timeout — через сколько секунд Redis снимет блокировку сам, если воркер упал
    и не успел ее отпустить. Должен быть больше самого долгого выполнения задачи.
    """
    lock = get_redis().lock(f"job_radar:lock:{name}", timeout=timeout)
    if not lock.acquire(blocking=False):
        yield False
        return
    try:
        yield True
    finally:
        try:
            lock.release()
        except LockError:
            logger.warning("Блокировка '%s' истекла раньше, чем закончилась задача — увеличьте timeout", name)
