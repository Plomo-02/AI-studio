"""Granular non-blocking per-resource locks for workspace operations (in-process and cross-process)."""

from __future__ import annotations

import hashlib
import os
import re
import threading
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from pathlib import Path

from fastapi import HTTPException

from raglab.i18n import tr

try:
    import fcntl as _fcntl
except ImportError:  # pragma: no cover - Windows fallback
    _fcntl = None

try:
    import msvcrt as _msvcrt
except ImportError:  # pragma: no cover - POSIX path
    _msvcrt = None


class ResourceBusyError(RuntimeError):
    """Raised when a requested workspace resource lock is already held."""


def _acquire_file_lock(path: Path, key: str) -> int | None:
    """Acquire an OS-level non-blocking exclusive lock on `path` and record `key`."""
    flags = os.O_CREAT | os.O_RDWR
    fd = os.open(str(path), flags, 0o600)
    try:
        if _fcntl is not None:
            try:
                _fcntl.flock(fd, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
            except OSError:
                os.close(fd)
                return None
        elif _msvcrt is not None:  # pragma: no cover - Windows fallback
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                _msvcrt.locking(fd, _msvcrt.LK_NBLCK, 1)
            except OSError:
                os.close(fd)
                return None
        payload = key.encode("utf-8")
        try:
            os.ftruncate(fd, 0)
            os.lseek(fd, 0, os.SEEK_SET)
            os.write(fd, payload)
        except OSError:
            pass
        return fd
    except BaseException:
        os.close(fd)
        raise


def _release_file_lock(fd: int) -> None:
    """Release an OS-level lock and close its file descriptor without unlinking the file."""
    try:
        if _fcntl is not None:
            _fcntl.flock(fd, _fcntl.LOCK_UN)
        elif _msvcrt is not None:  # pragma: no cover - Windows fallback
            os.lseek(fd, 0, os.SEEK_SET)
            _msvcrt.locking(fd, _msvcrt.LK_UNLCK, 1)
    except OSError:
        pass
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


def _probe_file_locked(path: Path) -> bool:
    """Return True if another process currently holds an OS-level lock on `path`."""
    if not path.is_file():
        return False
    try:
        fd = os.open(str(path), os.O_RDWR, 0o600)
    except OSError:
        return False
    try:
        if _fcntl is not None:
            try:
                _fcntl.flock(fd, _fcntl.LOCK_EX | _fcntl.LOCK_NB)
            except OSError:
                return True
            try:
                _fcntl.flock(fd, _fcntl.LOCK_UN)
            except OSError:
                pass
            return False
        if _msvcrt is not None:  # pragma: no cover - Windows fallback
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                _msvcrt.locking(fd, _msvcrt.LK_NBLCK, 1)
            except OSError:
                return True
            try:
                os.lseek(fd, 0, os.SEEK_SET)
                _msvcrt.locking(fd, _msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
            return False
        return False
    finally:
        try:
            os.close(fd)
        except OSError:
            pass


class ResourceLockRegistry:
    """Thread-safe registry of non-blocking per-resource locks.

    When `lock_dir` is provided, each lock is backed by a POSIX `flock` (or
    Windows `msvcrt.locking`) file so separate OS processes sharing the same
    workspace (e.g. `raglab serve` and `raglab mcp`) coordinate safely.
    """

    def __init__(self, lock_dir: Path | None = None) -> None:
        self._guard = threading.Lock()
        self._locks: dict[str, threading.Lock] = {}
        self._lock_dir: Path | None = Path(lock_dir) if lock_dir is not None else None
        self._fds: dict[str, int] = {}

    def _lock_for(self, key: str) -> threading.Lock:
        with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._locks[key] = lock
            return lock

    def _lock_path(self, key: str) -> Path:
        assert self._lock_dir is not None
        self._lock_dir.mkdir(parents=True, exist_ok=True)
        raw_prefix = key.split(":", 1)[0]
        safe_prefix = re.sub(r"[^a-zA-Z0-9_-]", "_", raw_prefix)[:32] or "lock"
        digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:24]
        return self._lock_dir / f"{safe_prefix}__{digest}.lock"

    def try_acquire(self, key: str) -> bool:
        """Attempt to acquire the lock for `key` without blocking."""
        lock = self._lock_for(key)
        if not lock.acquire(blocking=False):
            return False
        if self._lock_dir is None:
            return True
        try:
            fd = _acquire_file_lock(self._lock_path(key), key)
        except OSError:
            lock.release()
            return False
        if fd is None:
            lock.release()
            return False
        with self._guard:
            self._fds[key] = fd
        return True

    def release(self, key: str) -> None:
        """Release the lock for `key`."""
        with self._guard:
            fd = self._fds.pop(key, None)
            lock = self._locks.get(key)
        if fd is not None:
            _release_file_lock(fd)
        if lock is not None:
            lock.release()

    def is_locked(self, key: str) -> bool:
        """Return True if `key` is currently held in this process or another process."""
        with self._guard:
            lock = self._locks.get(key)
        if lock is not None and lock.locked():
            return True
        if self._lock_dir is not None:
            return _probe_file_locked(self._lock_path(key))
        return False

    def has_prefix(self, prefix: str) -> bool:
        """Return True if any lock starting with `prefix` is currently held."""
        with self._guard:
            matches = [lock for name, lock in self._locks.items() if name.startswith(prefix)]
        if any(lock.locked() for lock in matches):
            return True
        if self._lock_dir is None or not self._lock_dir.is_dir():
            return False
        for path in self._lock_dir.glob("*.lock"):
            try:
                stored_key = path.read_text(encoding="utf-8", errors="ignore").strip()
            except OSError:
                continue
            if stored_key.startswith(prefix) and _probe_file_locked(path):
                return True
        return False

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
        detail: str | None = None,
        *,
        raise_http: bool = True,
    ) -> Iterator[None]:
        """Acquire one or more resource locks non-blockingly.

        Raises `HTTPException(409, detail)` when `raise_http=True` (default for
        FastAPI endpoints) or `ResourceBusyError(detail)` otherwise.
        """
        if detail is None:
            detail = tr(
                "Un'operazione su questa risorsa è già in corso",
                "An operation on this resource is already running",
            )
        keys = [key] if isinstance(key, str) else list(key)
        acquired = self.try_acquire_many(keys)
        if acquired is None:
            if raise_http:
                raise HTTPException(409, detail)
            raise ResourceBusyError(detail)
        try:
            yield
        finally:
            self.release_many(acquired)
