"""Thread-safe shared HTTP client pool with clean lifecycle management."""

from __future__ import annotations

import atexit
import threading
from contextlib import contextmanager
from typing import Any

import httpx

_ORIGINAL_HTTPX_CLIENT = httpx.Client
DEFAULT_LIMITS = httpx.Limits(max_connections=100, max_keepalive_connections=20)
_LOCK = threading.RLock()
_SHARED_CLIENTS: dict[bool, httpx.Client] = {}


class _TimeoutClientProxy:
    """Delegates to a shared pooled httpx.Client with per-call timeout and redirect defaults."""

    def __init__(self, client: httpx.Client, timeout: float | httpx.Timeout | None, follow_redirects: bool):
        self._client = client
        self._timeout = timeout
        self._follow_redirects = follow_redirects

    def _inject(self, kwargs: dict[str, Any]) -> dict[str, Any]:
        merged = dict(kwargs)
        if self._timeout is not None and "timeout" not in merged:
            merged["timeout"] = self._timeout
        if "follow_redirects" not in merged:
            merged["follow_redirects"] = self._follow_redirects
        return merged

    def request(self, method: str, url: str | httpx.URL, **kwargs: Any) -> httpx.Response:
        return self._client.request(method, url, **self._inject(kwargs))

    def stream(self, method: str, url: str | httpx.URL, **kwargs: Any):
        return self._client.stream(method, url, **self._inject(kwargs))

    def get(self, url: str | httpx.URL, **kwargs: Any) -> httpx.Response:
        return self._client.get(url, **self._inject(kwargs))

    def post(self, url: str | httpx.URL, **kwargs: Any) -> httpx.Response:
        return self._client.post(url, **self._inject(kwargs))

    def put(self, url: str | httpx.URL, **kwargs: Any) -> httpx.Response:
        return self._client.put(url, **self._inject(kwargs))

    def delete(self, url: str | httpx.URL, **kwargs: Any) -> httpx.Response:
        return self._client.delete(url, **self._inject(kwargs))

    def head(self, url: str | httpx.URL, **kwargs: Any) -> httpx.Response:
        return self._client.head(url, **self._inject(kwargs))

    def options(self, url: str | httpx.URL, **kwargs: Any) -> httpx.Response:
        return self._client.options(url, **self._inject(kwargs))

    def __getattr__(self, name: str) -> Any:
        return getattr(self._client, name)


def get_http_client(*, follow_redirects: bool = False) -> httpx.Client:
    """Return the thread-safe shared pooled httpx.Client instance."""
    with _LOCK:
        client = _SHARED_CLIENTS.get(follow_redirects)
        if client is None or client.is_closed:
            client = _ORIGINAL_HTTPX_CLIENT(
                limits=DEFAULT_LIMITS,
                follow_redirects=follow_redirects,
            )
            _SHARED_CLIENTS[follow_redirects] = client
        return client


@contextmanager
def pooled_client(
    *,
    timeout: float | httpx.Timeout | None = 30.0,
    transport: httpx.BaseTransport | None = None,
    follow_redirects: bool = False,
    client_cls: Any = None,
):
    """Yield a pooled HTTP client, or an ephemeral one when a transport or mock is supplied."""
    factory = client_cls or httpx.Client
    if transport is not None or factory is not _ORIGINAL_HTTPX_CLIENT:
        kwargs: dict[str, Any] = {"timeout": timeout, "follow_redirects": follow_redirects}
        if transport is not None:
            kwargs["transport"] = transport
        with factory(**kwargs) as client:
            yield client
        return
    shared = get_http_client(follow_redirects=follow_redirects)
    yield _TimeoutClientProxy(shared, timeout=timeout, follow_redirects=follow_redirects)


def close_http_clients() -> None:
    """Close all shared pooled HTTP clients cleanly."""
    with _LOCK:
        clients = list(_SHARED_CLIENTS.values())
        _SHARED_CLIENTS.clear()
    for client in clients:
        if not client.is_closed:
            client.close()


atexit.register(close_http_clients)
