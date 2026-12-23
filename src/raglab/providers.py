"""Workspace-scoped AI provider registry, SSRF guard, model discovery, and dialect adapters."""

from __future__ import annotations

import ipaddress
import json
import re
import socket
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from fastapi import Body, HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator

from raglab.config import effective_platform_config
from raglab.http_client import pooled_client
from raglab.i18n import tr
from raglab.models import Contract
from raglab.runtime import api_key as runtime_api_key
from raglab.runtime import option
from raglab.secrets import SecretStore
from raglab.storage import write_json

BUILTIN_OPENROUTER_ID = "openrouter"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_GENERATION_MODEL = "qwen/qwen3.7-flash"
DEFAULT_VISION_MODEL = "google/gemini-2.5-flash-lite"
MASK_SENTINEL = "••••••••"

_SENSITIVE_HEADER_RE = re.compile(
    r"(authorization|api.?key|token|secret|password|cookie|credential)",
    re.IGNORECASE,
)
_OPENROUTER_ONLY_FIELDS = (
    "provider",
    "reasoning",
    "plugins",
    "allow_fallbacks",
    "require_parameters",
    "transforms",
    "route",
    "models",
)
_PROVIDER_ID_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")
_DEFAULT_TRANSPORT: httpx.BaseTransport | None = None
_RECOMMENDED_EMBEDDING_DIMENSIONS: dict[str, int] = {
    "google/gemini-embedding-2": 3072,
    "google/gemini-embedding-2-preview": 3072,
    "amazon/titan-embed-image-v1": 1024,
    "qwen/qwen3-embedding-8b": 4096,
    "qwen/qwen3-embedding-4b": 2560,
    "openai/text-embedding-3-small": 1536,
    "openai/text-embedding-3-large": 3072,
}

ProviderKind = Literal["openrouter", "ollama", "openai_compatible"]
ProviderId = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]


class ProviderCapabilities(Contract):
    """Capabilities declared or discovered for an AI provider profile."""

    chat: bool = True
    embeddings: bool = False
    vision: bool = False
    rerank: bool = False
    late_chunking: bool = False


def _validate_relative_path(value: str) -> str:
    cleaned = value.strip()
    if (
        not cleaned
        or any(ch.isspace() for ch in cleaned)
        or ".." in cleaned
        or "?" in cleaned
        or "#" in cleaned
    ):
        raise ValueError(tr("Il path dell'endpoint non è valido", "Invalid endpoint path"))
    return cleaned if cleaned.startswith("/") else "/" + cleaned


def _validate_custom_headers(headers: dict[str, str]) -> dict[str, str]:
    if len(headers) > 20:
        raise ValueError(
            tr(
                "Massimo 20 header personalizzati per profilo",
                "Maximum 20 custom headers per profile",
            )
        )
    cleaned: dict[str, str] = {}
    for key, val in headers.items():
        if not isinstance(key, str) or not isinstance(val, str):
            raise ValueError(
                tr(
                    "Chiave e valore degli header devono essere stringhe",
                    "Header keys and values must be strings",
                )
            )
        k = key.strip()
        v = val.strip()
        if not k or len(k) > 120 or len(v) > 4096:
            raise ValueError(
                tr(
                    "Header HTTP personalizzato vuoto o troppo lungo",
                    "Custom HTTP header is empty or too long",
                )
            )
        if any(ch in k for ch in "\r\n\x00:") or any(ch in v for ch in "\r\n\x00"):
            raise ValueError(
                tr(
                    "Gli header HTTP non possono contenere caratteri di controllo o a capo",
                    "HTTP headers cannot contain control characters or newlines",
                )
            )
        cleaned[k] = v
    return cleaned


def _check_ip_allowed(
    ip: ipaddress.IPv4Address | ipaddress.IPv6Address, *, allow_private_hosts: bool
) -> None:
    if ip.is_loopback:
        return
    if ip.is_unspecified or ip.is_multicast or ip.is_link_local:
        raise ValueError(
            tr(
                "Indirizzo di rete non consentito per motivi di sicurezza",
                "Network address is not allowed for security reasons",
            )
        )
    if ip.is_private or ip.is_reserved or not ip.is_global:
        if not allow_private_hosts:
            raise ValueError(
                tr(
                    "Gli host privati/LAN richiedono opt-in esplicito "
                    "(RAG_ALLOW_PRIVATE_PROVIDER_HOSTS=true)",
                    "Private/LAN hosts require explicit opt-in (RAG_ALLOW_PRIVATE_PROVIDER_HOSTS=true)",
                )
            )


def validate_provider_url(url: str, *, allow_private_hosts: bool | None = None) -> str:
    """Validate provider base_url against SSRF, credential, fragment, and LAN policies."""
    allow_private = (
        effective_platform_config().allow_private_provider_hosts
        if allow_private_hosts is None
        else allow_private_hosts
    )
    cleaned = url.strip().rstrip("/")
    parsed = urlsplit(cleaned)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.fragment
        or parsed.query
    ):
        raise ValueError(
            tr(
                "Inserisci un URL HTTP/HTTPS valido senza credenziali, query string o frammenti",
                "Enter a valid HTTP/HTTPS URL without credentials, query string, or fragments",
            )
        )
    host = parsed.hostname.lower().rstrip(".")
    if host == "localhost" or host.endswith(".localhost"):
        return cleaned

    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None

    if ip is not None:
        _check_ip_allowed(ip, allow_private_hosts=allow_private)
        return cleaned

    if (host.endswith((".local", ".internal")) or "." not in host) and not allow_private:
        raise ValueError(
            tr(
                "Gli host privati/LAN richiedono opt-in esplicito (RAG_ALLOW_PRIVATE_PROVIDER_HOSTS=true)",
                "Private/LAN hosts require explicit opt-in (RAG_ALLOW_PRIVATE_PROVIDER_HOSTS=true)",
            )
        )

    try:
        infos = socket.getaddrinfo(host, None)
    except OSError:
        infos = []
    for info in infos:
        addr_raw = info[4][0].split("%", 1)[0]
        try:
            resolved_ip = ipaddress.ip_address(addr_raw)
        except ValueError:
            continue
        _check_ip_allowed(resolved_ip, allow_private_hosts=allow_private)

    return cleaned


class AIProviderProfile(BaseModel):
    """Configuration profile for OpenRouter, Ollama, or OpenAI-compatible AI endpoints."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default="", max_length=64)
    name: str = Field(min_length=1, max_length=120)
    kind: ProviderKind
    base_url: str = Field(min_length=1, max_length=2000)
    api_key: SecretStr = Field(default_factory=lambda: SecretStr(""), repr=False)
    custom_headers: dict[str, str] = Field(default_factory=dict)
    timeout_seconds: float = Field(default=60.0, gt=0, le=300)
    chat_path: str = Field(default="/chat/completions", min_length=1, max_length=200)
    embeddings_path: str = Field(default="/embeddings", min_length=1, max_length=200)
    rerank_path: str = Field(default="/rerank", min_length=1, max_length=200)
    default_temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    default_max_tokens: int = Field(default=768, ge=1, le=32768)
    capabilities: ProviderCapabilities = Field(default_factory=ProviderCapabilities)
    models_cache: list[dict[str, Any]] = Field(default_factory=list)
    builtin: bool = False

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError(
                tr("Il nome del profilo non può essere vuoto", "Profile name cannot be empty")
            )
        return cleaned

    @field_validator("base_url")
    @classmethod
    def _clean_base_url(cls, value: str) -> str:
        cleaned = value.strip().rstrip("/")
        parsed = urlsplit(cleaned)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.fragment
            or parsed.query
        ):
            raise ValueError(
                tr(
                    "Inserisci un URL HTTP/HTTPS valido senza credenziali, query string o frammenti",
                    "Enter a valid HTTP/HTTPS URL without credentials, query string, or fragments",
                )
            )
        return cleaned

    @field_validator("chat_path", "embeddings_path", "rerank_path")
    @classmethod
    def _clean_path(cls, value: str) -> str:
        return _validate_relative_path(value)

    @field_validator("custom_headers")
    @classmethod
    def _clean_headers(cls, value: dict[str, str]) -> dict[str, str]:
        return _validate_custom_headers(value)


class AIProviderUpdate(BaseModel):
    """Partial update payload for an existing AI provider profile."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=120)
    kind: ProviderKind | None = None
    base_url: str | None = Field(default=None, min_length=1, max_length=2000)
    api_key: SecretStr | None = Field(default=None, repr=False)
    clear_api_key: bool = False
    custom_headers: dict[str, str] | None = None
    clear_custom_headers: bool = False
    timeout_seconds: float | None = Field(default=None, gt=0, le=300)
    chat_path: str | None = Field(default=None, min_length=1, max_length=200)
    embeddings_path: str | None = Field(default=None, min_length=1, max_length=200)
    rerank_path: str | None = Field(default=None, min_length=1, max_length=200)
    default_temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    default_max_tokens: int | None = Field(default=None, ge=1, le=32768)
    capabilities: ProviderCapabilities | None = None
    models_cache: list[dict[str, Any]] | None = None


class RoleDefaults(BaseModel):
    """Workspace-level default provider and model assignment per functional role."""

    model_config = ConfigDict(extra="forbid")

    generation_provider_id: str | None = Field(default=None, max_length=64)
    generation_model: str | None = Field(default=None, max_length=150)
    embedding_provider_id: str | None = Field(default=None, max_length=64)
    embedding_model: str | None = Field(default=None, max_length=150)
    vision_provider_id: str | None = Field(default=None, max_length=64)
    vision_model: str | None = Field(default=None, max_length=150)
    rerank_provider_id: str | None = Field(default=None, max_length=64)
    rerank_model: str | None = Field(default=None, max_length=150)

    @field_validator(
        "generation_provider_id",
        "embedding_provider_id",
        "vision_provider_id",
        "rerank_provider_id",
    )
    @classmethod
    def _clean_provider_id(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if not _PROVIDER_ID_RE.fullmatch(cleaned):
            raise ValueError(tr("Identificatore profilo AI non valido", "Invalid AI profile identifier"))
        return cleaned

    @field_validator("generation_model", "embedding_model", "vision_model", "rerank_model")
    @classmethod
    def _clean_model_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if any(ch.isspace() for ch in cleaned):
            raise ValueError(
                tr("Il nome modello non può contenere spazi", "Model name cannot contain spaces")
            )
        return cleaned


class WorkspaceAISettings(BaseModel):
    """Workspace-level advanced generation and embedding settings."""

    model_config = ConfigDict(extra="forbid")

    reasoning: Literal["false", "default", "true"] = "false"
    max_output_tokens: int | None = Field(default=None, ge=128, le=32768)
    max_total_tokens: int = Field(default=40000, ge=2000, le=500000)
    openrouter_providers: str = Field(default="", max_length=500)
    embedding_dimensions: int | None = Field(default=None, ge=1, le=65536)
    embedding_multimodal_mode: Literal["text", "image", "joint"] = "text"
    embedding_query_template: str | None = Field(default=None, max_length=1000)
    embedding_send_dimensions: bool = False
    embedding_max_calls: int | None = Field(default=None, ge=1, le=10000)
    embedding_max_tokens: int | None = Field(default=None, ge=1000, le=50_000_000)

    @field_validator("openrouter_providers")
    @classmethod
    def _clean_openrouter_providers(cls, value: str) -> str:
        return value.strip()

    @field_validator("embedding_query_template")
    @classmethod
    def _clean_query_template(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        if (
            value.count("{}") != 1
            or "{" in value.replace("{}", "")
            or "}" in value.replace("{}", "")
        ):
            raise ValueError(
                tr(
                    "Il template embedding deve contenere un solo segnaposto {}",
                    "Embedding template must contain a single {} placeholder",
                )
            )
        return value


class ProviderClientConfig(Contract):
    """Resolved runtime configuration for invoking a specific AI provider endpoint."""

    provider_id: str
    provider_kind: ProviderKind
    base_url: str
    chat_path: str = "/chat/completions"
    embeddings_path: str = "/embeddings"
    rerank_path: str = "/rerank"
    model: str
    api_key: SecretStr = Field(default_factory=lambda: SecretStr(""), repr=False, exclude=True)
    custom_headers: dict[str, str] = Field(default_factory=dict, repr=False, exclude=True)
    timeout_seconds: float = Field(default=60.0, gt=0, le=300)
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    max_output_tokens: int = Field(default=768, gt=0)
    max_total_tokens: int = Field(default=12000, gt=0)
    reasoning_enabled: bool | None = False
    reasoning_effort: Literal["minimal", "low", "medium", "high", "xhigh", "max"] | None = None
    providers: tuple[str, ...] = ()
    capabilities: ProviderCapabilities = Field(default_factory=ProviderCapabilities)

    @property
    def chat_endpoint(self) -> str:
        return provider_operation_url_parts(self.base_url, self.provider_kind, self.chat_path)

    @property
    def embeddings_endpoint(self) -> str:
        return provider_operation_url_parts(self.base_url, self.provider_kind, self.embeddings_path)

    @property
    def rerank_endpoint(self) -> str:
        return provider_operation_url_parts(self.base_url, self.provider_kind, self.rerank_path)

    def build_headers(self) -> dict[str, str]:
        headers = dict(self.custom_headers)
        key = self.api_key.get_secret_value().strip()
        if key:
            headers.setdefault("Authorization", f"Bearer {key}")
        return headers


def _providers_dir(store) -> Path:
    path = store.root / ".providers"
    path.mkdir(exist_ok=True)
    return path


def _secret_store(store) -> SecretStore:
    return SecretStore(_providers_dir(store) / "master.key")


def _check_provider_id(provider_id: str) -> str:
    if not provider_id or not _PROVIDER_ID_RE.fullmatch(provider_id):
        raise ValueError(tr("Identificatore profilo AI non valido", "Invalid AI profile identifier"))
    return provider_id


def _load_stored_profile(store, provider_id: str, *, private: bool = False) -> AIProviderProfile:
    path = _providers_dir(store) / f"{provider_id}.json"
    if not path.is_file():
        raise ValueError(
            tr(
                f"Profilo AI non presente in questo workspace: {provider_id}",
                f"AI profile not found in this workspace: {provider_id}",
            )
        )
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(tr("Profilo AI non valido", "Invalid AI profile"))

    secrets = _secret_store(store) if private else None
    enc_key = raw.pop("encrypted_api_key", "")
    enc_headers = raw.pop("encrypted_headers", "")

    api_key_val = ""
    headers_val: dict[str, str] = {}
    if enc_headers:
        decrypted_headers = _secret_store(store).decrypt(enc_headers)
        parsed_headers = json.loads(decrypted_headers)
        if isinstance(parsed_headers, dict):
            if private:
                headers_val = {str(k): str(v) for k, v in parsed_headers.items()}
            else:
                headers_val = {
                    str(k): (MASK_SENTINEL if _SENSITIVE_HEADER_RE.search(str(k)) else str(v))
                    for k, v in parsed_headers.items()
                }
    if private and enc_key and secrets is not None:
        api_key_val = secrets.decrypt(enc_key)

    raw["id"] = provider_id
    raw["api_key"] = SecretStr(api_key_val)
    raw["custom_headers"] = headers_val
    profile = AIProviderProfile.model_validate(raw)
    # Keep track of whether an encrypted key exists even in public mode
    object.__setattr__(profile, "_has_encrypted_key", bool(enc_key))
    object.__setattr__(profile, "_has_encrypted_headers", bool(enc_headers and headers_val))
    return profile


def builtin_openrouter_profile(store=None, *, private: bool = False) -> AIProviderProfile:
    """Return the built-in OpenRouter profile, merged with any workspace metadata overrides."""
    base = AIProviderProfile(
        id=BUILTIN_OPENROUTER_ID,
        name="OpenRouter",
        kind="openrouter",
        base_url=OPENROUTER_BASE_URL,
        timeout_seconds=60.0,
        chat_path="/chat/completions",
        embeddings_path="/embeddings",
        rerank_path="/rerank",
        default_temperature=0.0,
        default_max_tokens=768,
        capabilities=ProviderCapabilities(
            chat=True,
            embeddings=True,
            vision=True,
            rerank=True,
            late_chunking=False,
        ),
        builtin=True,
    )
    if store is None:
        return base
    override_path = _providers_dir(store) / f"{BUILTIN_OPENROUTER_ID}.json"
    if not override_path.is_file():
        return base
    try:
        loaded = _load_stored_profile(store, BUILTIN_OPENROUTER_ID, private=private)
        merged = loaded.model_copy(
            update={
                "id": BUILTIN_OPENROUTER_ID,
                "kind": "openrouter",
                "base_url": OPENROUTER_BASE_URL,
                "builtin": True,
            }
        )
        object.__setattr__(
            merged, "_has_encrypted_key", getattr(loaded, "_has_encrypted_key", False)
        )
        object.__setattr__(
            merged, "_has_encrypted_headers", getattr(loaded, "_has_encrypted_headers", False)
        )
        return merged
    except (ValueError, ValidationError, json.JSONDecodeError, OSError):
        return base


def get_provider(store, provider_id: str, *, private: bool = False) -> AIProviderProfile:
    """Load a provider profile by ID, supporting the built-in OpenRouter profile."""
    _check_provider_id(provider_id)
    if provider_id == BUILTIN_OPENROUTER_ID:
        return builtin_openrouter_profile(store, private=private)
    return _load_stored_profile(store, provider_id, private=private)


def list_providers(store, *, private: bool = False) -> list[AIProviderProfile]:
    """List built-in OpenRouter followed by all valid workspace-saved provider profiles."""
    items: list[AIProviderProfile] = [builtin_openrouter_profile(store, private=private)]
    directory = _providers_dir(store)
    custom: list[AIProviderProfile] = []
    for path in sorted(directory.glob("*.json")):
        if not path.is_file() or path.stem in {BUILTIN_OPENROUTER_ID, "roles", "settings"}:
            continue
        try:
            custom.append(_load_stored_profile(store, path.stem, private=private))
        except (ValueError, ValidationError, json.JSONDecodeError, OSError):
            continue
    custom.sort(key=lambda item: (item.name.casefold(), item.id))
    return items + custom


def public_profile(profile: AIProviderProfile) -> dict[str, Any]:
    """Serialize a provider profile for API responses with all secrets masked or omitted."""
    has_key = bool(profile.api_key.get_secret_value()) or bool(
        getattr(profile, "_has_encrypted_key", False)
    )
    if profile.id == BUILTIN_OPENROUTER_ID and runtime_api_key():
        has_key = True
    masked_headers = {
        k: (MASK_SENTINEL if _SENSITIVE_HEADER_RE.search(k) else v)
        for k, v in profile.custom_headers.items()
    }
    data = profile.model_dump(mode="json", exclude={"api_key"})
    data["has_api_key"] = has_key
    data["custom_headers"] = masked_headers
    data["has_custom_headers"] = bool(masked_headers) or bool(
        getattr(profile, "_has_encrypted_headers", False)
    )
    return data


def _persist_profile(store, profile: AIProviderProfile) -> AIProviderProfile:
    secrets = _secret_store(store)
    key_plain = profile.api_key.get_secret_value().strip()
    headers_plain = profile.custom_headers
    payload = profile.model_dump(mode="json", exclude={"api_key", "custom_headers"})
    payload["encrypted_api_key"] = secrets.encrypt(key_plain) if key_plain else ""
    payload["encrypted_headers"] = (
        secrets.encrypt(json.dumps(headers_plain, ensure_ascii=False)) if headers_plain else ""
    )
    write_json(_providers_dir(store) / f"{profile.id}.json", payload)
    return get_provider(store, profile.id, private=True)


def save_provider(
    store,
    profile: AIProviderProfile,
    *,
    allow_private_hosts: bool | None = None,
) -> AIProviderProfile:
    """Validate and save a new custom AI provider profile with encrypted secrets."""
    pid = profile.id.strip() if profile.id else uuid4().hex
    _check_provider_id(pid)
    if pid == BUILTIN_OPENROUTER_ID:
        raise ValueError(
            tr(
                "L'ID 'openrouter' è riservato al profilo integrato",
                "The 'openrouter' ID is reserved for the built-in profile",
            )
        )
    validated_url = validate_provider_url(profile.base_url, allow_private_hosts=allow_private_hosts)
    if any(p.name.casefold() == profile.name.casefold() and p.id != pid for p in list_providers(store)):
        raise ValueError(
            tr("Esiste già un profilo AI con questo nome", "An AI profile with this name already exists")
        )
    clean = profile.model_copy(update={"id": pid, "base_url": validated_url, "builtin": False})
    return _persist_profile(store, clean)


def update_provider(
    store,
    provider_id: str,
    patch: AIProviderUpdate,
    *,
    allow_private_hosts: bool | None = None,
) -> AIProviderProfile:
    """Apply a partial update to an existing profile while preserving masked secrets."""
    current = get_provider(store, provider_id, private=True)
    updates = patch.model_dump(exclude_unset=True)
    clear_api_key = updates.pop("clear_api_key", False)
    clear_custom_headers = updates.pop("clear_custom_headers", False)

    if current.id == BUILTIN_OPENROUTER_ID:
        for locked_field in ("kind", "base_url"):
            if locked_field in updates and updates[locked_field] != getattr(current, locked_field):
                raise ValueError(
                    tr(
                        "Tipo e URL base del profilo OpenRouter integrato non sono modificabili",
                        "Type and base URL of the built-in OpenRouter profile cannot be modified",
                    )
                )

    if "base_url" in updates and updates["base_url"] is not None:
        updates["base_url"] = validate_provider_url(
            updates["base_url"], allow_private_hosts=allow_private_hosts
        )
    else:
        validate_provider_url(current.base_url, allow_private_hosts=allow_private_hosts)

    if "name" in updates and updates["name"] is not None:
        candidate_name = updates["name"].strip()
        if any(
            p.name.casefold() == candidate_name.casefold() and p.id != current.id
            for p in list_providers(store)
        ):
            raise ValueError(
                tr("Esiste già un profilo AI con questo nome", "An AI profile with this name already exists")
            )
        updates["name"] = candidate_name

    if clear_api_key:
        updates["api_key"] = SecretStr("")
    elif "api_key" in updates:
        incoming = updates["api_key"]
        incoming_val = incoming.get_secret_value() if isinstance(incoming, SecretStr) else str(incoming or "")
        if incoming_val.strip():
            updates["api_key"] = SecretStr(incoming_val.strip())
        else:
            updates["api_key"] = current.api_key

    if clear_custom_headers:
        updates["custom_headers"] = {}
    elif "custom_headers" in updates and updates["custom_headers"] is not None:
        merged_headers: dict[str, str] = {}
        for k, v in updates["custom_headers"].items():
            if v == MASK_SENTINEL and k in current.custom_headers:
                merged_headers[k] = current.custom_headers[k]
            else:
                merged_headers[k] = v
        updates["custom_headers"] = merged_headers

    if "capabilities" in updates and isinstance(updates["capabilities"], dict):
        updates["capabilities"] = ProviderCapabilities.model_validate(updates["capabilities"])
    merged_data = current.model_dump()
    merged_data.update(updates)
    next_profile = AIProviderProfile.model_validate(merged_data)
    return _persist_profile(store, next_profile)


def delete_provider(store, provider_id: str) -> None:
    """Delete a custom workspace provider profile and clear role references to it."""
    _check_provider_id(provider_id)
    if provider_id == BUILTIN_OPENROUTER_ID:
        raise ValueError(
            tr(
                "Il profilo OpenRouter predefinito non può essere eliminato",
                "The default OpenRouter profile cannot be deleted",
            )
        )
    path = _providers_dir(store) / f"{provider_id}.json"
    if not path.is_file():
        raise ValueError(
            tr(
                f"Profilo AI non presente in questo workspace: {provider_id}",
                f"AI profile not found in this workspace: {provider_id}",
            )
        )
    path.unlink()

    roles = load_roles(store)
    role_updates: dict[str, Any] = {}
    for field_name in (
        "generation_provider_id",
        "embedding_provider_id",
        "vision_provider_id",
        "rerank_provider_id",
    ):
        if getattr(roles, field_name) == provider_id:
            role_updates[field_name] = None
    if role_updates:
        save_roles(store, roles.model_copy(update=role_updates))


def load_roles(store) -> RoleDefaults:
    """Load workspace role defaults, returning empty defaults when not yet configured."""
    if store is None:
        return RoleDefaults()
    path = _providers_dir(store) / "roles.json"
    if not path.is_file():
        return RoleDefaults()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return RoleDefaults.model_validate(data)
    except (ValueError, ValidationError, json.JSONDecodeError, OSError):
        return RoleDefaults()


def save_roles(store, roles: RoleDefaults) -> RoleDefaults:
    """Validate and save workspace role defaults."""
    for field_name in (
        "generation_provider_id",
        "embedding_provider_id",
        "vision_provider_id",
        "rerank_provider_id",
    ):
        pid = getattr(roles, field_name)
        if pid is not None:
            get_provider(store, pid)
    write_json(_providers_dir(store) / "roles.json", roles.model_dump(mode="json"))
    return roles


def _ai_settings_path(store) -> Path:
    return _providers_dir(store) / "settings.json"


def has_ai_settings(store) -> bool:
    """Return True if workspace advanced AI settings have been persisted."""
    return store is not None and _ai_settings_path(store).is_file()


def load_ai_settings(store) -> WorkspaceAISettings:
    """Load workspace advanced AI settings, returning safe defaults when absent or corrupt."""
    if store is None:
        return WorkspaceAISettings()
    path = _ai_settings_path(store)
    if not path.is_file():
        return WorkspaceAISettings()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return WorkspaceAISettings.model_validate(data)
    except (ValueError, ValidationError, json.JSONDecodeError, OSError):
        return WorkspaceAISettings()


def save_ai_settings(store, settings_obj: WorkspaceAISettings) -> WorkspaceAISettings:
    """Validate and atomically save workspace advanced AI settings."""
    validated = (
        settings_obj
        if isinstance(settings_obj, WorkspaceAISettings)
        else WorkspaceAISettings.model_validate(settings_obj)
    )
    write_json(_ai_settings_path(store), validated.model_dump(mode="json"))
    return validated


def workspace_runtime_settings(store) -> dict[str, Any]:
    """Build explicit workspace runtime overrides without shadowing unset env vars."""
    if store is None:
        return {}
    result: dict[str, Any] = {}
    openrouter = builtin_openrouter_profile(store, private=True)
    key_val = openrouter.api_key.get_secret_value().strip()
    if key_val:
        result["OPENROUTER_API_KEY"] = key_val
    roles = load_roles(store)
    if (
        roles.generation_model
        and roles.generation_provider_id in (None, "", BUILTIN_OPENROUTER_ID)
        and "/" in roles.generation_model
    ):
        result["RAG_LLM_MODEL"] = roles.generation_model
    if roles.vision_model:
        result["vision_model"] = roles.vision_model
    if has_ai_settings(store):
        ai_cfg = load_ai_settings(store)
        result["RAG_LLM_REASONING_ENABLED"] = ai_cfg.reasoning
        result["RAG_LLM_MAX_TOTAL_TOKENS"] = str(ai_cfg.max_total_tokens)
        if ai_cfg.max_output_tokens is not None:
            result["RAG_LLM_MAX_OUTPUT_TOKENS"] = str(ai_cfg.max_output_tokens)
        if ai_cfg.openrouter_providers:
            result["RAG_LLM_PROVIDERS"] = ai_cfg.openrouter_providers
    if (store.root / "parsing-defaults.json").is_file():
        result["parsing_defaults"] = store.load_parsing_defaults().model_dump(mode="json")
    return result


def provider_operation_url_parts(base_url: str, kind: ProviderKind, path: str) -> str:
    """Join a provider base_url and relative endpoint path cleanly across dialects."""
    base = base_url.rstrip("/")
    rel = path if path.startswith("/") else "/" + path
    if kind == "ollama" and rel in {"/chat/completions", "/embeddings"} and not base.endswith("/v1"):
        return f"{base}/v1{rel}"
    if base.endswith("/v1") and rel.startswith("/v1/"):
        return f"{base}{rel[3:]}"
    return f"{base}{rel}"


def _models_endpoints(profile: AIProviderProfile) -> list[str]:
    base = profile.base_url.rstrip("/")
    if base.endswith("/v1") or profile.kind == "openrouter":
        return [f"{base}/models"]
    if profile.kind == "ollama":
        return [f"{base}/v1/models"]
    return [f"{base}/v1/models", f"{base}/models"]


def _ollama_tags_endpoint(base_url: str) -> str:
    base = base_url.rstrip("/")
    if base.endswith("/v1"):
        base = base[:-3]
    return f"{base}/api/tags"


def _infer_model_capabilities(raw: dict[str, Any], model_id: str) -> dict[str, bool]:
    lower = model_id.lower()
    raw_caps = (
        {str(c).lower() for c in raw.get("capabilities", [])}
        if isinstance(raw.get("capabilities"), list)
        else set()
    )
    families = (
        {str(f).lower() for f in raw.get("details", {}).get("families", [])}
        if isinstance(raw.get("details"), dict) and isinstance(raw.get("details", {}).get("families"), list)
        else set()
    )
    modalities = (
        {str(m).lower() for m in raw.get("architecture", {}).get("input_modalities", [])}
        if isinstance(raw.get("architecture"), dict)
        and isinstance(raw.get("architecture", {}).get("input_modalities"), list)
        else set()
    )
    output_modalities = (
        {str(m).lower() for m in raw.get("architecture", {}).get("output_modalities", [])}
        if isinstance(raw.get("architecture"), dict)
        and isinstance(raw.get("architecture", {}).get("output_modalities"), list)
        else set()
    )

    is_rerank = (
        raw.get("kind") == "rerank"
        or "rerank" in raw_caps
        or "rerank" in output_modalities
        or any(tok in lower for tok in ("rerank", "bge-reranker", "qwen3-reranker"))
    )
    is_embedding = raw.get("kind") != "rerank" and (
        raw.get("kind") == "embedding"
        or raw.get("task") == "embed"
        or "embedding" in raw_caps
        or "embeddings" in raw_caps
        or (
            not is_rerank
            and any(
                tok in lower
                for tok in (
                    "embed",
                    "bge-",
                    "bge_",
                    "bge-m3",
                    "bge-large",
                    "bge-small",
                    "nomic",
                    "e5-",
                    "e5_",
                    "multilingual-e5",
                    "jina-",
                    "qwen3-embedding",
                    "minilm",
                    "mxbai",
                    "snowflake-arctic",
                    "arctic-embed",
                    "gte-",
                    "paraphrase-",
                    "granite-embedding",
                    "embeddinggemma",
                    "stella",
                )
            )
        )
    )
    is_vision = (
        "image" in modalities
        or "vision" in raw_caps
        or "clip" in families
        or "mllama" in families
        or any(
            tok in lower
            for tok in ("vision", "llava", "-vl", "pixtral", "minicpm-v", "moondream", "bakllava")
        )
    )
    is_late_chunking = (
        bool(raw.get("late_chunking"))
        or "late_chunking" in raw_caps
        or "jina-embeddings-v3" in lower
    )
    is_chat = (
        "chat" in raw_caps
        or "completion" in raw_caps
        or (not is_embedding and not is_rerank)
    )
    return {
        "chat": is_chat,
        "embeddings": is_embedding,
        "vision": is_vision,
        "rerank": is_rerank,
        "late_chunking": is_late_chunking,
    }


def _normalize_discovered_models(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    seen: set[str] = set()
    for raw in items:
        if not isinstance(raw, dict):
            continue
        model_id = str(raw.get("id") or raw.get("model") or raw.get("name") or "").strip()
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        caps = _infer_model_capabilities(raw, model_id)
        entry: dict[str, Any] = {
            "id": model_id,
            "name": str(raw.get("name") or model_id),
            "capabilities": caps,
            "context_length": raw.get("context_length") or raw.get("max_model_len"),
        }
        dims = raw.get("dimensions") or raw.get("embedding_dimensions")
        if type(dims) is not int and caps["embeddings"]:
            dims = _RECOMMENDED_EMBEDDING_DIMENSIONS.get(model_id)
        if type(dims) is int and 1 <= dims <= 65536:
            entry["dimensions"] = dims
        arch = raw.get("architecture")
        if isinstance(arch, dict) and isinstance(arch.get("input_modalities"), list):
            entry["input_modalities"] = [str(m).lower() for m in arch["input_modalities"]]
        normalized.append(entry)
    return normalized


def _extract_models_list(data: Any) -> list[dict[str, Any]] | None:
    if isinstance(data, dict) and isinstance(data.get("data"), list):
        return data["data"]
    if isinstance(data, dict) and isinstance(data.get("models"), list):
        return data["models"]
    if isinstance(data, list):
        return data
    return None


def discover_models(
    profile: AIProviderProfile,
    *,
    transport: httpx.BaseTransport | None = None,
    allow_private_hosts: bool | None = None,
) -> dict[str, Any]:
    """Query `/v1/models` (+ OpenRouter embeddings/rerank models or Ollama `/api/tags`) and infer caps."""
    validate_provider_url(profile.base_url, allow_private_hosts=allow_private_hosts)
    headers: dict[str, str] = {"Accept": "application/json", **profile.custom_headers}
    key = profile.api_key.get_secret_value().strip()
    if not key and profile.id == BUILTIN_OPENROUTER_ID:
        key = runtime_api_key()
    if key:
        headers.setdefault("Authorization", f"Bearer {key}")

    effective_transport = transport if transport is not None else _DEFAULT_TRANSPORT
    discovered_items: list[dict[str, Any]] | None = None
    source_used = "/v1/models"
    last_error: Exception | None = None

    with pooled_client(
        timeout=profile.timeout_seconds,
        transport=effective_transport,
        follow_redirects=False,
    ) as client:
        for url in _models_endpoints(profile):
            try:
                response = client.get(url, headers=headers)
                response.raise_for_status()
                raw_list = _extract_models_list(response.json())
                if raw_list is not None:
                    discovered_items = list(raw_list)
                    source_used = "/v1/models"
                    break
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as err:
                last_error = err

        if discovered_items is not None and profile.kind == "openrouter":
            emb_url = f"{profile.base_url.rstrip('/')}/embeddings/models"
            try:
                emb_resp = client.get(emb_url, headers=headers)
                emb_resp.raise_for_status()
                emb_list = _extract_models_list(emb_resp.json())
                if emb_list:
                    discovered_items.extend(
                        {**item, "kind": "embedding"} for item in emb_list if isinstance(item, dict)
                    )
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                pass
            rerank_url = f"{profile.base_url.rstrip('/')}/rerank/models"
            try:
                rerank_resp = client.get(rerank_url, headers=headers)
                rerank_resp.raise_for_status()
                rerank_list = _extract_models_list(rerank_resp.json())
                if rerank_list:
                    discovered_items.extend(
                        {**item, "kind": "rerank"} for item in rerank_list if isinstance(item, dict)
                    )
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                pass

        if discovered_items is None and profile.kind == "ollama":
            tags_url = _ollama_tags_endpoint(profile.base_url)
            try:
                response = client.get(tags_url, headers=headers)
                response.raise_for_status()
                data = response.json()
                raw_list = data.get("models") if isinstance(data, dict) else None
                if isinstance(raw_list, list):
                    discovered_items = raw_list
                    source_used = "/api/tags"
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as err:
                last_error = err

        if discovered_items and profile.kind == "ollama":
            show_base = profile.base_url.rstrip("/")
            if show_base.endswith("/v1"):
                show_base = show_base[:-3]
            show_url = f"{show_base}/api/show"
            enriched_items: list[dict[str, Any]] = []
            for idx, item in enumerate(discovered_items):
                if not isinstance(item, dict):
                    continue
                mid = str(item.get("id") or item.get("model") or item.get("name") or "").strip()
                if idx < 25 and mid:
                    try:
                        show_resp = client.post(
                            show_url,
                            json={"name": mid},
                            headers=headers,
                            timeout=min(float(profile.timeout_seconds), 5.0),
                        )
                        if show_resp.status_code == 200:
                            show_data = show_resp.json()
                            if isinstance(show_data, dict):
                                existing_caps = (
                                    list(item.get("capabilities", []))
                                    if isinstance(item.get("capabilities"), list)
                                    else []
                                )
                                extra_caps = (
                                    list(show_data.get("capabilities", []))
                                    if isinstance(show_data.get("capabilities"), list)
                                    else []
                                )
                                merged_caps = list(dict.fromkeys([*existing_caps, *extra_caps]))
                                merged_item = dict(item)
                                if merged_caps:
                                    merged_item["capabilities"] = merged_caps
                                if isinstance(show_data.get("details"), dict):
                                    merged_item["details"] = show_data["details"]
                                enriched_items.append(merged_item)
                                continue
                    except (httpx.HTTPError, ValueError, KeyError, TypeError):
                        pass
                enriched_items.append(item)
            discovered_items = enriched_items

    if discovered_items is None:
        detail = f" ({type(last_error).__name__})" if last_error is not None else ""
        raise ValueError(
            tr(
                f"Impossibile caricare i modelli dal provider {profile.name}{detail}",
                f"Could not load models from provider {profile.name}{detail}",
            )
        )

    models = _normalize_discovered_models(discovered_items)
    if models:
        caps = {
            "chat": any(m["capabilities"]["chat"] for m in models),
            "embeddings": any(m["capabilities"]["embeddings"] for m in models),
            "vision": any(m["capabilities"]["vision"] for m in models),
            "rerank": any(m["capabilities"]["rerank"] for m in models)
            or profile.kind == "openrouter",
            "late_chunking": any(m["capabilities"]["late_chunking"] for m in models)
            or bool(profile.capabilities.late_chunking),
        }
    else:
        caps = profile.capabilities.model_dump()

    return {
        "models": models,
        "capabilities": caps,
        "source": source_used,
    }


def normalize_chat_payload(kind: ProviderKind, payload: dict[str, Any]) -> dict[str, Any]:
    """Normalize chat-completion payloads per provider dialect, stripping OpenRouter extensions locally."""
    normalized = dict(payload)
    if kind != "openrouter":
        for field_name in _OPENROUTER_ONLY_FIELDS:
            normalized.pop(field_name, None)
    return normalized


def resolve_provider_profile(
    store,
    *,
    role: Literal["generation", "embedding", "vision", "rerank"] = "generation",
    provider_id: str | None = None,
) -> AIProviderProfile:
    """Resolve the active provider profile via node override -> workspace role default -> OpenRouter."""
    roles = load_roles(store)
    role_field = {
        "generation": "generation_provider_id",
        "embedding": "embedding_provider_id",
        "vision": "vision_provider_id",
        "rerank": "rerank_provider_id",
    }[role]
    target_id = provider_id or getattr(roles, role_field) or BUILTIN_OPENROUTER_ID
    if store is None:
        if target_id != BUILTIN_OPENROUTER_ID:
            raise ValueError(
                tr(
                    f"Profilo AI non disponibile senza workspace: {target_id}",
                    f"AI profile unavailable without a workspace: {target_id}",
                )
            )
        return builtin_openrouter_profile(None, private=True)
    return get_provider(store, target_id, private=True)


def _pick_default_model(
    profile: AIProviderProfile,
    role: Literal["generation", "vision", "embedding", "rerank"],
    roles: RoleDefaults,
) -> str:
    role_model = {
        "generation": roles.generation_model,
        "vision": roles.vision_model,
        "embedding": roles.embedding_model,
        "rerank": roles.rerank_model,
    }[role]
    if role_model:
        return role_model
    if profile.kind == "openrouter":
        if role == "vision":
            return option("vision_model", DEFAULT_VISION_MODEL).strip() or DEFAULT_VISION_MODEL
        if role == "embedding":
            return option("RAG_EMBEDDING_MODEL", "").strip() or "qwen/qwen3-embedding-8b"
        if role == "rerank":
            return "qwen/qwen3-reranker-8b"
        return option("RAG_LLM_MODEL", "").strip() or DEFAULT_GENERATION_MODEL
    cap_key = {"vision": "vision", "embedding": "embeddings", "rerank": "rerank"}.get(role, "chat")
    for item in profile.models_cache:
        if isinstance(item, dict) and item.get("id"):
            caps = item.get("capabilities") or {}
            if caps.get(cap_key):
                return str(item["id"])
    for item in profile.models_cache:
        if isinstance(item, dict) and item.get("id"):
            return str(item["id"])
    raise ValueError(
        tr(
            f"Specifica un modello per il profilo {profile.name}",
            f"Specify a model for profile {profile.name}",
        )
    )


def resolve_client_config(
    store,
    *,
    role: Literal["generation", "vision", "embedding", "rerank"] = "generation",
    provider_id: str | None = None,
    model: str | None = None,
    max_output_tokens: int | None = None,
    allow_private_hosts: bool | None = None,
) -> ProviderClientConfig:
    """Resolve full runtime client configuration for generation, vision, embedding, or rerank calls."""
    from raglab.generation import ConfigurationError, LLMConfig

    roles = load_roles(store)
    ai_cfg = load_ai_settings(store) if has_ai_settings(store) else None
    try:
        profile = resolve_provider_profile(store, role=role, provider_id=provider_id)
    except ValueError as err:
        raise ConfigurationError(str(err)) from None

    try:
        validate_provider_url(profile.base_url, allow_private_hosts=allow_private_hosts)
    except ValueError as err:
        raise ConfigurationError(str(err)) from None

    ai_reasoning = (
        None if ai_cfg.reasoning == "default" else ai_cfg.reasoning == "true"
    ) if ai_cfg is not None else None
    ai_providers = (
        tuple(dict.fromkeys(v.strip() for v in ai_cfg.openrouter_providers.split(",") if v.strip()))
        if ai_cfg is not None and ai_cfg.openrouter_providers
        else ()
    )

    if (
        profile.kind == "openrouter"
        and profile.id == BUILTIN_OPENROUTER_ID
        and not profile.api_key.get_secret_value()
    ):
        llm = LLMConfig.from_env()
        effective_model = model or (
            roles.vision_model
            if role == "vision" and roles.vision_model
            else roles.embedding_model
            if role == "embedding" and roles.embedding_model
            else roles.rerank_model
            if role == "rerank" and roles.rerank_model
            else roles.generation_model
            if role == "generation" and roles.generation_model
            else option("vision_model", DEFAULT_VISION_MODEL)
            if role == "vision"
            else option("RAG_EMBEDDING_MODEL", "qwen/qwen3-embedding-8b")
            if role == "embedding"
            else "qwen/qwen3-reranker-8b"
            if role == "rerank"
            else llm.model
        )
        return ProviderClientConfig(
            provider_id=profile.id,
            provider_kind="openrouter",
            base_url=profile.base_url,
            chat_path=profile.chat_path,
            embeddings_path=profile.embeddings_path,
            rerank_path=profile.rerank_path,
            model=effective_model,
            api_key=llm.api_key,
            custom_headers=profile.custom_headers,
            timeout_seconds=llm.timeout_seconds,
            temperature=profile.default_temperature,
            max_output_tokens=(
                max_output_tokens
                or (ai_cfg.max_output_tokens if ai_cfg and ai_cfg.max_output_tokens else None)
                or llm.max_output_tokens
            ),
            max_total_tokens=ai_cfg.max_total_tokens if ai_cfg is not None else llm.max_total_tokens,
            reasoning_enabled=ai_reasoning if ai_cfg is not None else llm.reasoning_enabled,
            reasoning_effort=llm.reasoning_effort,
            providers=ai_providers or llm.providers,
            capabilities=profile.capabilities,
        )

    key_val = profile.api_key.get_secret_value().strip()
    if not key_val and profile.kind == "openrouter":
        key_val = runtime_api_key()
    if profile.kind == "openrouter" and not key_val:
        raise ConfigurationError(
            tr(
                "OpenRouter non configurato: OPENROUTER_API_KEY",
                "OpenRouter is not configured: OPENROUTER_API_KEY",
            )
        )

    try:
        effective_model = model or _pick_default_model(profile, role, roles)
    except ValueError as err:
        raise ConfigurationError(str(err)) from None

    if ai_cfg is not None:
        reasoning_enabled = ai_reasoning
        providers_tuple = ai_providers
        max_total = ai_cfg.max_total_tokens
    else:
        reasoning_raw = option("RAG_LLM_REASONING_ENABLED", "false").strip().lower()
        reasoning_enabled = None if reasoning_raw in {"", "default"} else reasoning_raw == "true"
        providers_tuple = tuple(
            dict.fromkeys(v.strip() for v in option("RAG_LLM_PROVIDERS", "").split(",") if v.strip())
        )
        try:
            max_total = int(option("RAG_LLM_MAX_TOTAL_TOKENS", "40000"))
        except ValueError:
            max_total = 40000

    return ProviderClientConfig(
        provider_id=profile.id,
        provider_kind=profile.kind,
        base_url=profile.base_url,
        chat_path=profile.chat_path,
        embeddings_path=profile.embeddings_path,
        rerank_path=profile.rerank_path,
        model=effective_model,
        api_key=SecretStr(key_val),
        custom_headers=profile.custom_headers,
        timeout_seconds=profile.timeout_seconds,
        temperature=profile.default_temperature,
        max_output_tokens=(
            max_output_tokens
            or (ai_cfg.max_output_tokens if ai_cfg and ai_cfg.max_output_tokens else None)
            or profile.default_max_tokens
        ),
        max_total_tokens=max_total,
        reasoning_enabled=reasoning_enabled if profile.kind == "openrouter" else None,
        providers=providers_tuple if profile.kind == "openrouter" else (),
        capabilities=profile.capabilities,
    )


def resolve_vision_identity(store, config=None) -> dict[str, str]:
    """Resolve active vision provider_id, kind, model, and routing allowlist without requiring API keys."""
    roles = load_roles(store)
    provider_id = getattr(config, "provider_id", None)
    try:
        profile = resolve_provider_profile(store, role="vision", provider_id=provider_id)
    except ValueError:
        profile = builtin_openrouter_profile(store, private=False)

    explicit_model = getattr(config, "model", None)
    if explicit_model:
        model = str(explicit_model)
    else:
        try:
            model = _pick_default_model(profile, "vision", roles)
        except ValueError:
            model = DEFAULT_VISION_MODEL

    providers_str = ""
    if profile.kind == "openrouter":
        if has_ai_settings(store):
            providers_str = load_ai_settings(store).openrouter_providers
        else:
            providers_str = option("RAG_LLM_PROVIDERS", "").strip()

    return {
        "provider_id": profile.id,
        "provider_kind": profile.kind,
        "model": model,
        "providers": providers_str,
    }


class DetectOllamaRequest(Contract):
    """Optional request payload for one-click local Ollama detection."""

    locale: Literal["it", "en"] = "en"


class DetectVllmRequest(Contract):
    """Optional request payload for one-click local vLLM detection."""

    locale: Literal["it", "en"] = "en"
    base_url: str | None = Field(default=None, max_length=2000)


def install(app, store) -> None:
    """Install /api/providers and /api/providers/roles workspace endpoints."""

    def _allow_private() -> bool:
        cfg = getattr(app.state, "config", None)
        if cfg is not None and hasattr(cfg, "allow_private_provider_hosts"):
            return bool(cfg.allow_private_provider_hosts)
        return effective_platform_config().allow_private_provider_hosts

    @app.get("/api/providers")
    def get_providers():
        return [public_profile(p) for p in list_providers(store)]

    @app.get("/api/providers/roles")
    def get_roles():
        return load_roles(store).model_dump(mode="json")

    @app.put("/api/providers/roles")
    def put_roles(body: RoleDefaults):
        try:
            saved = save_roles(store, body)
            return saved.model_dump(mode="json")
        except ValueError as err:
            raise HTTPException(422, str(err)) from None

    @app.get("/api/providers/settings")
    def get_ai_settings():
        return load_ai_settings(store).model_dump(mode="json")

    @app.put("/api/providers/settings")
    def put_ai_settings(body: WorkspaceAISettings):
        try:
            saved = save_ai_settings(store, body)
            return saved.model_dump(mode="json")
        except ValueError as err:
            raise HTTPException(422, str(err)) from None

    @app.post("/api/providers")
    def create_provider(body: AIProviderProfile):
        try:
            saved = save_provider(store, body, allow_private_hosts=_allow_private())
            return public_profile(saved)
        except ValueError as err:
            raise HTTPException(422, str(err)) from None

    @app.patch("/api/providers/{provider_id}")
    def patch_provider(provider_id: str, body: AIProviderUpdate):
        try:
            _check_provider_id(provider_id)
            if (
                provider_id != BUILTIN_OPENROUTER_ID
                and not (_providers_dir(store) / f"{provider_id}.json").is_file()
            ):
                raise HTTPException(
                    404,
                    tr(
                        f"Profilo AI non trovato: {provider_id}",
                        f"AI profile not found: {provider_id}",
                    ),
                )
            saved = update_provider(store, provider_id, body, allow_private_hosts=_allow_private())
            return public_profile(saved)
        except HTTPException:
            raise
        except ValueError as err:
            raise HTTPException(422, str(err)) from None

    @app.delete("/api/providers/{provider_id}")
    def remove_provider(provider_id: str):
        try:
            _check_provider_id(provider_id)
            if provider_id == BUILTIN_OPENROUTER_ID:
                raise HTTPException(
                    422,
                    tr(
                        "Il profilo OpenRouter predefinito non può essere eliminato",
                        "The default OpenRouter profile cannot be deleted",
                    ),
                )
            if not (_providers_dir(store) / f"{provider_id}.json").is_file():
                raise HTTPException(
                    404,
                    tr(
                        f"Profilo AI non trovato: {provider_id}",
                        f"AI profile not found: {provider_id}",
                    ),
                )
            delete_provider(store, provider_id)
            return {"deleted": True}
        except HTTPException:
            raise
        except ValueError as err:
            raise HTTPException(422, str(err)) from None

    @app.post("/api/providers/{provider_id}/test")
    def test_provider(provider_id: str, _body: Annotated[dict[str, Any] | None, Body()] = None):
        try:
            _check_provider_id(provider_id)
            if (
                provider_id != BUILTIN_OPENROUTER_ID
                and not (_providers_dir(store) / f"{provider_id}.json").is_file()
            ):
                raise HTTPException(
                    404,
                    tr(
                        f"Profilo AI non trovato: {provider_id}",
                        f"AI profile not found: {provider_id}",
                    ),
                )
            profile = get_provider(store, provider_id, private=True)
            validate_provider_url(profile.base_url, allow_private_hosts=_allow_private())
        except HTTPException:
            raise
        except ValueError as err:
            raise HTTPException(422, str(err)) from None

        transport = getattr(app.state, "provider_transport", None)
        try:
            discovered = discover_models(
                profile,
                transport=transport,
                allow_private_hosts=_allow_private(),
            )
            updated = update_provider(
                store,
                provider_id,
                AIProviderUpdate(
                    models_cache=discovered["models"],
                    capabilities=ProviderCapabilities.model_validate(discovered["capabilities"]),
                ),
                allow_private_hosts=_allow_private(),
            )
        except ValueError as err:
            raise HTTPException(502, str(err)) from None

        return {
            "ok": True,
            "provider_id": provider_id,
            "source": discovered["source"],
            "models": discovered["models"],
            "capabilities": discovered["capabilities"],
            "profile": public_profile(updated),
        }

    @app.post("/api/providers/detect-ollama")
    def detect_ollama(body: Annotated[DetectOllamaRequest | None, Body()] = None):
        locale = body.locale if body is not None else "en"
        transport = getattr(app.state, "provider_transport", None)
        probe = AIProviderProfile(
            name="Local Ollama" if locale == "en" else "Ollama Locale",
            kind="ollama",
            base_url="http://127.0.0.1:11434/v1",
            capabilities=ProviderCapabilities(chat=True, embeddings=True, vision=True),
        )
        try:
            discovered = discover_models(
                probe,
                transport=transport,
                allow_private_hosts=_allow_private(),
            )
        except ValueError as err:
            detail = (
                f"Ollama was not detected at http://127.0.0.1:11434/v1. "
                f"Start Ollama (`ollama serve`) and try again. ({err})"
                if locale == "en"
                else f"Ollama non rilevato su http://127.0.0.1:11434/v1. "
                f"Avvia Ollama (`ollama serve`) e riprova. ({err})"
            )
            raise HTTPException(503, detail) from None

        models = discovered["models"]
        caps = ProviderCapabilities.model_validate(discovered["capabilities"])
        existing = next(
            (
                item
                for item in list_providers(store)
                if item.kind == "ollama" and item.base_url.rstrip("/") == probe.base_url.rstrip("/")
            ),
            None,
        )
        if existing is None:
            saved = save_provider(
                store,
                probe.model_copy(update={"capabilities": caps, "models_cache": models}),
                allow_private_hosts=_allow_private(),
            )
        else:
            saved = update_provider(
                store,
                existing.id,
                AIProviderUpdate(capabilities=caps, models_cache=models),
                allow_private_hosts=_allow_private(),
            )

        roles = load_roles(store)

        def _first_model(capability: str) -> str | None:
            return next((m["id"] for m in models if m["capabilities"].get(capability)), None)

        openrouter_profile = builtin_openrouter_profile(store, private=True)
        openrouter_configured = bool(
            openrouter_profile.api_key.get_secret_value().strip() or runtime_api_key()
        )
        role_candidates = (
            ("generation", _first_model("chat")),
            ("embedding", _first_model("embeddings")),
            ("vision", _first_model("vision")),
            ("rerank", _first_model("rerank") if caps.rerank else None),
        )
        role_updates: dict[str, Any] = {}
        for role_name, candidate_model in role_candidates:
            current_pid = getattr(roles, f"{role_name}_provider_id")
            should_assign = not current_pid or (
                current_pid == BUILTIN_OPENROUTER_ID and not openrouter_configured
            )
            if candidate_model and should_assign:
                role_updates[f"{role_name}_provider_id"] = saved.id
                role_updates[f"{role_name}_model"] = candidate_model
        if role_updates:
            roles = save_roles(store, roles.model_copy(update=role_updates))

        return {
            "ok": True,
            "detected": True,
            "profile": public_profile(saved),
            "roles": roles.model_dump(mode="json"),
            "models_count": len(models),
            "source": discovered["source"],
            "base_url": saved.base_url,
            "assigned_roles": list(role_updates.keys()),
            "missing_embedding_model": not bool(_first_model("embeddings")),
        }

    @app.post("/api/providers/detect-vllm")
    def detect_vllm(body: Annotated[DetectVllmRequest | None, Body()] = None):
        locale = body.locale if body is not None else "en"
        requested_url = (body.base_url or "").strip() if body is not None else ""
        transport = getattr(app.state, "provider_transport", None)
        allow_private = _allow_private()

        if requested_url:
            try:
                normalized_url = validate_provider_url(requested_url, allow_private_hosts=allow_private)
            except ValueError as err:
                raise HTTPException(422, str(err)) from None
            candidate_urls = [normalized_url]
        else:
            candidate_urls = [
                "http://127.0.0.1:8000/v1",
                "http://127.0.0.1:8001/v1",
                "http://127.0.0.1:8080/v1",
                "http://127.0.0.1:8002/v1",
            ]

        discovered: dict[str, Any] | None = None
        detected_url: str | None = None
        last_err: Exception | None = None
        for url in candidate_urls:
            probe = AIProviderProfile(
                name="Local vLLM" if locale == "en" else "vLLM Locale",
                kind="openai_compatible",
                base_url=url,
                timeout_seconds=3.0 if not requested_url else 10.0,
                capabilities=ProviderCapabilities(chat=True, embeddings=True, vision=True, rerank=True),
            )
            try:
                result = discover_models(probe, transport=transport, allow_private_hosts=allow_private)
                if result["models"]:
                    discovered = result
                    detected_url = url
                    break
            except ValueError as err:
                last_err = err

        if discovered is None or detected_url is None:
            checked = ", ".join(candidate_urls)
            detail = (
                f"vLLM was not detected on ({checked}). "
                f"Start vLLM (e.g. `vllm serve <model> --port 8001`) and try again."
                + (f" ({last_err})" if last_err else "")
                if locale == "en"
                else f"vLLM non rilevato su ({checked}). "
                f"Avvia vLLM (es. `vllm serve <modello> --port 8001`) e riprova."
                + (f" ({last_err})" if last_err else "")
            )
            raise HTTPException(503, detail) from None

        models = discovered["models"]
        caps = ProviderCapabilities.model_validate(discovered["capabilities"])
        existing = next(
            (
                item
                for item in list_providers(store)
                if item.kind == "openai_compatible"
                and (
                    item.base_url.rstrip("/") == detected_url.rstrip("/")
                    or item.name.casefold() in {"vllm locale", "local vllm"}
                )
            ),
            None,
        )
        if existing is None:
            saved = save_provider(
                store,
                AIProviderProfile(
                    name="Local vLLM" if locale == "en" else "vLLM Locale",
                    kind="openai_compatible",
                    base_url=detected_url,
                    capabilities=caps,
                    models_cache=models,
                ),
                allow_private_hosts=allow_private,
            )
        else:
            saved = update_provider(
                store,
                existing.id,
                AIProviderUpdate(
                    base_url=detected_url,
                    capabilities=caps,
                    models_cache=models,
                ),
                allow_private_hosts=allow_private,
            )

        roles = load_roles(store)

        def _first_vllm_model(capability: str) -> str | None:
            return next((m["id"] for m in models if m["capabilities"].get(capability)), None)

        openrouter_profile = builtin_openrouter_profile(store, private=True)
        openrouter_configured = bool(
            openrouter_profile.api_key.get_secret_value().strip() or runtime_api_key()
        )
        role_candidates = (
            ("generation", _first_vllm_model("chat")),
            ("embedding", _first_vllm_model("embeddings")),
            ("vision", _first_vllm_model("vision")),
            ("rerank", _first_vllm_model("rerank") if caps.rerank else None),
        )
        role_updates: dict[str, Any] = {}
        for role_name, candidate_model in role_candidates:
            current_pid = getattr(roles, f"{role_name}_provider_id")
            should_assign = not current_pid or (
                current_pid == BUILTIN_OPENROUTER_ID and not openrouter_configured
            )
            if candidate_model and should_assign:
                role_updates[f"{role_name}_provider_id"] = saved.id
                role_updates[f"{role_name}_model"] = candidate_model
        if role_updates:
            roles = save_roles(store, roles.model_copy(update=role_updates))

        return {
            "ok": True,
            "detected": True,
            "profile": public_profile(saved),
            "roles": roles.model_dump(mode="json"),
            "models_count": len(models),
            "source": discovered["source"],
            "base_url": saved.base_url,
            "assigned_roles": list(role_updates.keys()),
            "missing_embedding_model": not bool(_first_vllm_model("embeddings")),
        }
