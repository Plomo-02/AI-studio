"""Explicit platform configuration for hosts, origins, public URL, and cookie policy."""

from __future__ import annotations

import os
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

DEFAULT_ALLOWED_HOSTS: tuple[str, ...] = ("localhost", "127.0.0.1", "testserver")


class LocalExecutionDisabledError(PermissionError):
    """Raised when local subprocess execution (MCP stdio or Python tools) is disabled."""


def _parse_csv(raw: str | None) -> tuple[str, ...]:
    if not raw:
        return ()
    items: list[str] = []
    for part in raw.split(","):
        cleaned = part.strip()
        if cleaned and cleaned not in items:
            items.append(cleaned)
    return tuple(items)


def _normalize_origin(value: str) -> str:
    parsed = urlsplit(value.strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError(f"Origine non valida: {value!r}")
    host = parsed.hostname.lower()
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    port = f":{parsed.port}" if parsed.port is not None else ""
    return f"{parsed.scheme.lower()}://{host}{port}"


def _parse_bool(raw: str | None) -> bool | None:
    if raw is None or not raw.strip():
        return None
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"Valore booleano non valido: {raw!r}")


@dataclass(frozen=True)
class PlatformConfig:
    """Runtime platform security and URL configuration."""

    allowed_hosts: tuple[str, ...] = DEFAULT_ALLOWED_HOSTS
    allowed_origins: tuple[str, ...] | None = None
    public_base_url: str | None = None
    cookie_samesite: Literal["lax", "strict", "none"] = "lax"
    cookie_secure: bool = False
    allow_private_provider_hosts: bool = False
    allow_local_execution: bool = False

    def __post_init__(self) -> None:
        if self.cookie_samesite not in {"lax", "strict", "none"}:
            raise ValueError(f"SameSite non valido: {self.cookie_samesite!r}")

    @classmethod
    def from_env(cls) -> PlatformConfig:
        raw_public = (os.getenv("RAGLAB_PUBLIC_BASE_URL") or "").strip().rstrip("/")
        public_base_url: str | None = None
        if raw_public:
            parsed = urlsplit(raw_public)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.query
                or parsed.fragment
            ):
                raise ValueError(
                    "RAGLAB_PUBLIC_BASE_URL deve essere un URL HTTP/HTTPS valido senza query o credenziali"
                )
            public_base_url = raw_public

        raw_hosts = _parse_csv(os.getenv("RAGLAB_ALLOWED_HOSTS"))
        if raw_hosts:
            allowed_hosts = tuple(host.lower() for host in raw_hosts)
        else:
            hosts = list(DEFAULT_ALLOWED_HOSTS)
            if public_base_url:
                pub_host = (urlsplit(public_base_url).hostname or "").lower()
                if pub_host and pub_host not in hosts:
                    hosts.append(pub_host)
            allowed_hosts = tuple(hosts)

        raw_origins = _parse_csv(os.getenv("RAGLAB_ALLOWED_ORIGINS"))
        allowed_origins = tuple(_normalize_origin(origin) for origin in raw_origins) if raw_origins else None

        raw_samesite = (os.getenv("RAGLAB_COOKIE_SAMESITE") or "lax").strip().lower()
        if raw_samesite not in {"lax", "strict", "none"}:
            raise ValueError(f"RAGLAB_COOKIE_SAMESITE non valido: {raw_samesite!r}")
        cookie_samesite: Literal["lax", "strict", "none"] = raw_samesite  # type: ignore[assignment]

        explicit_secure = _parse_bool(os.getenv("RAGLAB_COOKIE_SECURE"))
        cookie_secure = (
            explicit_secure
            if explicit_secure is not None
            else bool(public_base_url and public_base_url.startswith("https://"))
        )
        allow_private_provider_hosts = bool(_parse_bool(os.getenv("RAG_ALLOW_PRIVATE_PROVIDER_HOSTS")))
        allow_local_execution = bool(_parse_bool(os.getenv("RAG_ALLOW_LOCAL_EXECUTION")))

        return cls(
            allowed_hosts=allowed_hosts,
            allowed_origins=allowed_origins,
            public_base_url=public_base_url,
            cookie_samesite=cookie_samesite,
            cookie_secure=cookie_secure,
            allow_private_provider_hosts=allow_private_provider_hosts,
            allow_local_execution=allow_local_execution,
        )

    def is_origin_allowed(self, origin: str | None) -> bool:
        if not origin:
            return True
        try:
            normalized = _normalize_origin(origin)
        except ValueError:
            return False
        if self.allowed_origins is not None:
            return normalized in self.allowed_origins
        if self.public_base_url and normalized == _normalize_origin(self.public_base_url):
            return True
        hostname = (urlsplit(normalized).hostname or "").lower()
        return "*" in self.allowed_hosts or hostname in {host.lower() for host in self.allowed_hosts}


platform_config_var: ContextVar[PlatformConfig | None] = ContextVar("raglab_platform_config", default=None)


def effective_platform_config() -> PlatformConfig:
    """Return the active request/app PlatformConfig, falling back to environment settings."""
    return platform_config_var.get() or PlatformConfig.from_env()


def is_local_execution_enabled(
    explicit: bool | None = None,
    *,
    app_state: object | None = None,
) -> bool:
    """Resolve whether local execution (MCP stdio / custom Python tools) is allowed."""
    if explicit is not None:
        return explicit
    if app_state is not None:
        override = getattr(app_state, "local_execution_override", None)
        if override is not None:
            return bool(override)
    from raglab.runtime import local_execution as runtime_local_execution

    runtime_flag = runtime_local_execution.get()
    if runtime_flag is not None:
        return bool(runtime_flag)
    return bool(_parse_bool(os.getenv("RAG_ALLOW_LOCAL_EXECUTION")))


def require_local_execution(
    feature_label: str,
    *,
    explicit: bool | None = None,
    app_state: object | None = None,
) -> None:
    """Raise LocalExecutionDisabledError when local subprocess execution is opted out."""
    if not is_local_execution_enabled(explicit, app_state=app_state):
        raise LocalExecutionDisabledError(
            f"Esecuzione locale disabilitata per {feature_label}: "
            "imposta RAG_ALLOW_LOCAL_EXECUTION=1 per consentirla."
        )
