"""Заглушки, общие для нескольких тестов."""

from redis.exceptions import LockError


class FakeLock:
    def __init__(self, acquired: bool = True, release_error: bool = False):
        self.acquired = acquired
        self.release_error = release_error
        self.released = False

    def acquire(self, blocking: bool = True) -> bool:
        assert blocking is False  # задача не должна ждать блокировку
        return self.acquired

    def release(self) -> None:
        self.released = True
        if self.release_error:
            raise LockError("expired")


class FakeRedis:
    def __init__(self, lock: FakeLock):
        self._lock = lock

    def lock(self, name: str, timeout: int) -> FakeLock:
        return self._lock
