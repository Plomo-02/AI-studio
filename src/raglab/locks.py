"""Granular non-blocking per-resource locks for workspace operations."""

from __future__ import annotations

import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager

from fastapi import HTTPException


class ResourceLockRegistry:
    """Thread-safe registry of non-blocking per-resource locks."""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}

    def _lock_for(self, key: str) -> threading.Lock:
        with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._locks[key] = lock
            return lock

    def try_acquire(self, key: str) -> bool:
        """Attempt to acquire the lock for `key` without blocking."""
        return self._lock_for(key).acquire(blocking=False)

    def release(self, key: str) -> None:
        """Release the lock for `key`."""
        with self._guard:
            lock = self._locks.get(key)
        if lock is not None:
            lock.release()

    def is_locked(self, key: str) -> bool:
        """Return True if `key` is currently held."""
        with self._guard:
            lock = self._locks.get(key)
        return bool(lock is not None and lock.locked())

    def has_prefix(self, prefix: str) -> bool:
        """Return True if any lock starting with `prefix` is currently held."""
        with self._guard:
            matches = [lock for name, lock in self._locks.items() if name.startswith(prefix)]
        return any(lock.locked() for lock in matches)

    def try_acquire_many(self, keys: Iterable[str]) -> list[str] | None:
        """Acquire all distinct `keys` non-blockingly, rolling back on conflict."""
        ordered = sorted(set(keys))
        acquired: list[str] = []
        for key in ordered:
            if not self.try_acquire(key):
                for prev in reversed(acquired):
                    self.release(prev)
                return None
            acquired.append(key)
        return acquired

    def release_many(self, keys: Iterable[str]) -> None:
        """Release locks previously acquired by `try_acquire_many`."""
        for key in reversed(list(keys)):
            self.release(key)

    @contextmanager
    def hold(
        self,
        key: str | Iterable[str],
        detail: str = "Un'operazione su questa risorsa è già in corso",
    ) -> Iterator[None]:
        """Acquire one or more resource locks non-blockingly, raising HTTP 409 if busy."""
        keys = [key] if isinstance(key, str) else list(key)
        acquired = self.try_acquire_many(keys)
        if acquired is None:
            raise HTTPException(409, detail)
        try:
            yield
        finally:
            self.release_many(acquired)
