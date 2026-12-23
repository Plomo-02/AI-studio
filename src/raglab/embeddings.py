from __future__ import annotations

import base64
import io
import json
import time
from datetime import UTC, datetime
from typing import Literal
from uuid import uuid4

import httpx
import numpy as np
from pydantic import Field, SecretStr, model_validator

from raglab.generation import OPENROUTER_BASE_URL, ConfigurationError, GenerationError, response_diagnostics
from raglab.http_client import pooled_client
from raglab.i18n import tr
from raglab.models import Contract, IndexSnapshot, digest
from raglab.pipeline_models import ProviderId
from raglab.runtime import api_key as runtime_key
from raglab.runtime import option, settings
from raglab.storage import Store, write_json

QUERY_TEMPLATE = (
    "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery: {}"
)


class EmbeddingConfig(Contract):
    model: str = Field(default="qwen/qwen3-embedding-8b", min_length=1, max_length=150, pattern=r"^\S+$")
    provider: str = "deepinfra/us"
    provider_id: ProviderId | None = None
    base_url: str | None = None
    dimensions: int | None = Field(default=None, ge=1, le=65536)
    max_embedding_tokens: int = Field(default=512, ge=64, le=32768)
    late_chunking_mode: Literal["off", "http", "local"] = "off"
    query_template: str = QUERY_TEMPLATE
    send_dimensions: bool = False
    multimodal_mode: Literal["text", "image", "joint"] = "text"
    max_image_bytes: int = Field(default=4 * 1024 * 1024, ge=1024, le=20 * 1024 * 1024)
    cache_revision: str = "qwen3-retrieval-v1"
    max_input_bytes: int = 32000
    max_batch_bytes: int = 24000
    batch_size: int = Field(default=16, ge=1, le=64)
    max_index_calls: int = Field(default=500, ge=1, le=10000)
    max_index_token_estimate: int = Field(default=5_000_000, ge=1)
    price_per_million_snapshot: float | None = 0.01
    price_date: str = "2026-10-29"

    @model_validator(mode="before")
    @classmethod
    def _default_legacy_dimensions(cls, value):
        if isinstance(value, dict) and "dimensions" not in value:
            model = value.get("model", "qwen/qwen3-embedding-8b")
            provider_id = value.get("provider_id")
            base_url = value.get("base_url")
            if model == "qwen/qwen3-embedding-8b" and not provider_id and not base_url:
                return {**value, "dimensions": 4096}
        return value

    def semantic_hash(self):
        identity = {
            "model": self.model,
            "provider": self.provider,
            "dimensions": self.dimensions,
            "revision": self.cache_revision,
            "normalization": "l2-float32-v1",
            "query_template": self.query_template,
        }
        if self.multimodal_mode != "text" or self.send_dimensions:
            identity.update(multimodal_mode=self.multimodal_mode, send_dimensions=self.send_dimensions)
        if self.provider_id is not None or self.base_url is not None or self.max_embedding_tokens != 512:
            identity.update(
                provider_id=self.provider_id,
                base_url=self.base_url,
                max_embedding_tokens=self.max_embedding_tokens,
            )
        if self.late_chunking_mode != "off":
            identity["late_chunking_mode"] = self.late_chunking_mode
        return digest(identity)

    @classmethod
    def from_env(cls):
        try:
            current = settings.get()
            if current is not None and "embedding" in current:
                return cls.model_validate(current["embedding"])
            model = option("RAG_EMBEDDING_MODEL", "qwen/qwen3-embedding-8b")
            raw_dims = option("RAG_EMBEDDING_DIMENSIONS", "").strip()
            dimensions: int | None = (
                int(raw_dims)
                if raw_dims and raw_dims.lower() != "auto"
                else (4096 if model == "qwen/qwen3-embedding-8b" else None)
            )
            raw_tokens = option("RAG_EMBEDDING_MAX_TOKENS", "").strip()
            max_tokens = int(raw_tokens) if raw_tokens else 512
            raw_max_calls = option("RAG_EMBEDDING_MAX_INDEX_CALLS", "").strip()
            max_index_calls = int(raw_max_calls) if raw_max_calls else 500
            raw_max_index_tokens = option("RAG_EMBEDDING_MAX_INDEX_TOKENS", "").strip()
            max_index_token_estimate = int(raw_max_index_tokens) if raw_max_index_tokens else 5_000_000
            late_mode = (option("RAG_LATE_CHUNKING_MODE", "off") or "off").strip().lower()
            return cls(
                model=model,
                provider=option(
                    "RAG_EMBEDDING_PROVIDER", "deepinfra/us" if model == "qwen/qwen3-embedding-8b" else ""
                ),
                provider_id=option("RAG_EMBEDDING_PROVIDER_ID", "").strip() or None,
                base_url=option("RAG_EMBEDDING_BASE_URL", "").strip() or None,
                dimensions=dimensions,
                max_embedding_tokens=max_tokens,
                max_index_calls=max_index_calls,
                max_index_token_estimate=max_index_token_estimate,
                late_chunking_mode=late_mode,
                query_template=QUERY_TEMPLATE if model == "qwen/qwen3-embedding-8b" else "{}",
                price_per_million_snapshot=0.01 if model == "qwen/qwen3-embedding-8b" else None,
                cache_revision=option("RAG_EMBEDDING_CACHE_REVISION", "qwen3-retrieval-v1"),
            )
        except ValueError:
            raise ConfigurationError(
                tr("Configurazione embedding non valida", "Invalid embedding configuration")
            ) from None


def normalized(array: np.ndarray, dimensions: int | None = None) -> np.ndarray:
    array = np.asarray(array, dtype=np.float32)
    if array.ndim != 2 or (dimensions is not None and array.shape[1] != dimensions):
        raise ValueError(tr("Dimensioni dei vettori incompatibili", "Incompatible vector dimensions"))
    norms = np.linalg.norm(array, axis=1, keepdims=True)
    if not np.isfinite(array).all() or not np.isfinite(norms).all() or np.any(norms == 0):
        raise ValueError(tr("Embedding non finiti o vettori nulli", "Non-finite embeddings or zero vectors"))
    return array / norms


def vector_bytes(array: np.ndarray) -> bytes:
    file = io.BytesIO()
    np.save(file, array.astype(np.float32), allow_pickle=False)
    return file.getvalue()


def read_vectors(store: Store, artifact: str) -> np.ndarray:
    return np.load(io.BytesIO(store.read_bytes(artifact)), allow_pickle=False)


def _dimensions_cache_key(config: EmbeddingConfig) -> str:
    return "embedding-dims:" + digest(
        {"provider_id": config.provider_id, "base_url": config.base_url, "model": config.model}
    )


def load_detected_dimensions(store: Store | None, config: EmbeddingConfig) -> int | None:
    """Load previously auto-detected embedding vector dimensionality for (provider_id, base_url, model)."""
    if store is None:
        return None
    key = _dimensions_cache_key(config)
    try:
        with store.connection() as db:
            row = db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        if row is None:
            return None
        dims = int(row[0])
        return dims if 1 <= dims <= 65536 else None
    except (ValueError, TypeError, OSError):
        return None


def save_detected_dimensions(store: Store | None, config: EmbeddingConfig, dimensions: int) -> None:
    """Persist auto-detected embedding vector dimensionality in workspace settings."""
    if store is None or not 1 <= dimensions <= 65536:
        return
    key = _dimensions_cache_key(config)
    with store.connection() as db:
        db.execute("INSERT OR REPLACE INTO settings VALUES (?,?)", (key, str(dimensions)))


def _profile_model_hints(profile, model: str) -> tuple[int | None, int | None]:
    dims_hint: int | None = None
    tokens_hint: int | None = None
    for item in getattr(profile, "models_cache", ()) or ():
        if not isinstance(item, dict) or item.get("id") != model:
            continue
        raw_dims = item.get("dimensions") or item.get("embedding_dimensions")
        if type(raw_dims) is int and 1 <= raw_dims <= 65536:
            dims_hint = raw_dims
        raw_ctx = item.get("context_length")
        if type(raw_ctx) is int and raw_ctx >= 64:
            tokens_hint = min(32768, raw_ctx)
        break
    return dims_hint, tokens_hint


def resolve_embedding_config(
    store: Store | None = None,
    *,
    provider_id: str | None = None,
    model: str | None = None,
    dimensions: int | None = None,
    max_embedding_tokens: int | None = None,
    late_chunking_mode: Literal["off", "http", "local"] | None = None,
) -> EmbeddingConfig:
    """Resolve effective EmbeddingConfig from workspace provider registry or legacy env defaults."""
    if store is None and provider_id is None and model is None:
        cfg = EmbeddingConfig.from_env()
        updates = {}
        if dimensions is not None:
            updates["dimensions"] = dimensions
        if max_embedding_tokens is not None:
            updates["max_embedding_tokens"] = max_embedding_tokens
        if late_chunking_mode is not None:
            updates["late_chunking_mode"] = late_chunking_mode
        return cfg.model_copy(update=updates) if updates else cfg

    from raglab.providers import (
        BUILTIN_OPENROUTER_ID,
        _pick_default_model,
        has_ai_settings,
        load_ai_settings,
        load_roles,
        resolve_provider_profile,
    )

    roles = load_roles(store)
    ai_cfg = load_ai_settings(store) if (store is not None and has_ai_settings(store)) else None
    try:
        profile = resolve_provider_profile(store, role="embedding", provider_id=provider_id)
    except ValueError as err:
        raise ConfigurationError(str(err)) from None

    def _apply_ai_overrides(cfg: EmbeddingConfig) -> EmbeddingConfig:
        updates: dict = {}
        if ai_cfg is not None:
            if dimensions is None and ai_cfg.embedding_dimensions is not None:
                updates["dimensions"] = ai_cfg.embedding_dimensions
            updates["multimodal_mode"] = ai_cfg.embedding_multimodal_mode
            updates["send_dimensions"] = ai_cfg.embedding_send_dimensions
            if ai_cfg.embedding_query_template is not None:
                updates["query_template"] = ai_cfg.embedding_query_template
            if ai_cfg.embedding_max_calls is not None:
                updates["max_index_calls"] = ai_cfg.embedding_max_calls
            if ai_cfg.embedding_max_tokens is not None:
                updates["max_index_token_estimate"] = ai_cfg.embedding_max_tokens
        if dimensions is not None:
            updates["dimensions"] = dimensions
        if max_embedding_tokens is not None:
            updates["max_embedding_tokens"] = max_embedding_tokens
        if late_chunking_mode is not None:
            updates["late_chunking_mode"] = late_chunking_mode
        return cfg.model_copy(update=updates) if updates else cfg

    if (
        profile.id == BUILTIN_OPENROUTER_ID
        and provider_id is None
        and not roles.embedding_provider_id
        and not roles.embedding_model
        and model is None
    ):
        return _apply_ai_overrides(EmbeddingConfig.from_env())

    roles_for_pick = (
        roles.model_copy(update={"embedding_model": None})
        if (
            provider_id is not None
            and roles.embedding_provider_id
            and provider_id != roles.embedding_provider_id
        )
        else roles
    )
    try:
        effective_model = (
            model
            or roles_for_pick.embedding_model
            or _pick_default_model(profile, "embedding", roles_for_pick)
        )
    except ValueError as err:
        raise ConfigurationError(str(err)) from None

    hint_dims, hint_tokens = _profile_model_hints(profile, effective_model)
    raw_env_dims = option("RAG_EMBEDDING_DIMENSIONS", "").strip()
    env_dims = int(raw_env_dims) if raw_env_dims and raw_env_dims.lower() != "auto" else None
    raw_env_tokens = option("RAG_EMBEDDING_MAX_TOKENS", "").strip()
    env_tokens = int(raw_env_tokens) if raw_env_tokens else None
    effective_dims = (
        dimensions
        if dimensions is not None
        else (
            ai_cfg.embedding_dimensions
            if ai_cfg is not None and ai_cfg.embedding_dimensions is not None
            else (hint_dims if hint_dims is not None else env_dims)
        )
    )
    effective_tokens = (
        max_embedding_tokens
        if max_embedding_tokens is not None
        else (hint_tokens or env_tokens or 512)
    )
    is_openrouter = profile.kind == "openrouter"
    effective_mode = (
        late_chunking_mode
        if late_chunking_mode is not None
        else ((option("RAG_LATE_CHUNKING_MODE", "off") or "off").strip().lower())
    )
    raw_env_max_calls = option("RAG_EMBEDDING_MAX_INDEX_CALLS", "").strip()
    env_max_calls = int(raw_env_max_calls) if raw_env_max_calls else None
    raw_env_max_index_tokens = option("RAG_EMBEDDING_MAX_INDEX_TOKENS", "").strip()
    env_max_index_tokens = int(raw_env_max_index_tokens) if raw_env_max_index_tokens else None
    effective_max_calls = (
        ai_cfg.embedding_max_calls
        if ai_cfg is not None and ai_cfg.embedding_max_calls is not None
        else (env_max_calls or 500)
    )
    effective_max_index_tokens = (
        ai_cfg.embedding_max_tokens
        if ai_cfg is not None and ai_cfg.embedding_max_tokens is not None
        else (env_max_index_tokens or 5_000_000)
    )
    cfg = EmbeddingConfig(
        model=effective_model,
        provider=("deepinfra/us" if effective_model == "qwen/qwen3-embedding-8b" else "")
        if is_openrouter
        else "",
        provider_id=profile.id,
        base_url=profile.base_url,
        dimensions=effective_dims,
        max_embedding_tokens=effective_tokens,
        max_index_calls=effective_max_calls,
        max_index_token_estimate=effective_max_index_tokens,
        late_chunking_mode=effective_mode,
        query_template=(
            ai_cfg.embedding_query_template
            if ai_cfg is not None and ai_cfg.embedding_query_template is not None
            else (QUERY_TEMPLATE if effective_model == "qwen/qwen3-embedding-8b" else "{}")
        ),
        multimodal_mode=ai_cfg.embedding_multimodal_mode if ai_cfg is not None else "text",
        send_dimensions=ai_cfg.embedding_send_dimensions if ai_cfg is not None else False,
        price_per_million_snapshot=(0.01 if effective_model == "qwen/qwen3-embedding-8b" else None)
        if is_openrouter
        else 0.0,
    )
    if cfg.dimensions is None and store is not None:
        detected = load_detected_dimensions(store, cfg)
        if detected is not None:
            cfg = cfg.model_copy(update={"dimensions": detected})
    return cfg


class OpenRouterEmbedder:
    def __init__(
        self,
        config: EmbeddingConfig | None = None,
        *,
        api_key: SecretStr | None = None,
        transport: httpx.BaseTransport | None = None,
        store: Store | None = None,
        profile=None,
    ):
        self.store = store
        self.profile = profile
        self.config = config or (
            resolve_embedding_config(store) if store is not None else EmbeddingConfig.from_env()
        )
        if self.config.dimensions is None and self.store is not None:
            detected = load_detected_dimensions(self.store, self.config)
            if detected is not None:
                self.config = self.config.model_copy(update={"dimensions": detected})
        key = runtime_key()
        self.api_key = api_key or SecretStr(key)
        self.transport = transport

    def _resolve_endpoint(self):
        from raglab import providers as provider_registry

        profile = self.profile
        if profile is None and self.store is not None and self.config.provider_id is not None:
            try:
                profile = provider_registry.resolve_provider_profile(
                    self.store, role="embedding", provider_id=self.config.provider_id
                )
            except ValueError as err:
                raise ConfigurationError(str(err)) from None

        if profile is not None:
            try:
                provider_registry.validate_provider_url(profile.base_url)
            except ValueError as err:
                raise ConfigurationError(str(err)) from None
            kind = profile.kind
            endpoint = provider_registry.provider_operation_url_parts(
                profile.base_url, kind, profile.embeddings_path
            )
            headers = dict(profile.custom_headers)
            key_val = profile.api_key.get_secret_value().strip()
            if not key_val and kind == "openrouter":
                key_val = self.api_key.get_secret_value().strip()
            if key_val:
                headers.setdefault("Authorization", "Bearer " + key_val)
            return kind, endpoint, headers, key_val, profile.timeout_seconds, profile.id

        if self.config.base_url:
            try:
                provider_registry.validate_provider_url(self.config.base_url)
            except ValueError as err:
                raise ConfigurationError(str(err)) from None
            kind = (
                "openrouter"
                if self.config.base_url.rstrip("/") == OPENROUTER_BASE_URL
                else "openai_compatible"
            )
            endpoint = provider_registry.provider_operation_url_parts(
                self.config.base_url, kind, "/embeddings"
            )
            key_val = self.api_key.get_secret_value().strip()
            headers = {"Authorization": "Bearer " + key_val} if key_val else {}
            return kind, endpoint, headers, key_val, 60.0, self.config.provider_id or kind

        key_val = self.api_key.get_secret_value().strip()
        return (
            "openrouter",
            OPENROUTER_BASE_URL + "/embeddings",
            {"Authorization": "Bearer " + key_val} if key_val else {},
            key_val,
            60.0,
            self.config.provider_id or "openrouter",
        )

    def embed(self, texts: list) -> tuple[np.ndarray, dict]:
        from raglab import providers as provider_registry

        provider_kind, endpoint, headers, key_val, timeout_seconds, profile_id = self._resolve_endpoint()
        if provider_kind == "openrouter" and not key_val:
            raise ConfigurationError(
                tr(
                    "OpenRouter non configurato: OPENROUTER_API_KEY",
                    "OpenRouter is not configured: OPENROUTER_API_KEY",
                )
            )
        if not texts or any(not text or input_estimate(text) > self.config.max_input_bytes for text in texts):
            raise ValueError(
                tr(
                    "Input embedding vuoto o oltre il limite conservativo; nessun troncamento",
                    "Embedding input is empty or exceeds the conservative limit; no truncation",
                )
            )
        estimated = sum(input_estimate(text) for text in texts)
        if estimated > self.config.max_batch_bytes:
            raise ValueError(
                tr(
                    "Batch embedding oltre il budget conservativo",
                    "Embedding batch exceeds the conservative budget",
                )
            )
        started = time.perf_counter()
        diagnostics = {
            "gateway": provider_kind,
            "provider_profile_id": profile_id,
            "provider_kind": provider_kind,
            "model": self.config.model,
            "provider_requested": self.config.provider if provider_kind == "openrouter" else None,
            "requests_attempted": 0,
            "input_token_upper_bound_estimate": estimated,
            "usage": None,
            "cost": None,
            "cache_hit": False,
        }
        formatted_input = (
            [{"content": [{"type": "text", "text": t}]} if isinstance(t, str) else t for t in texts]
            if any(isinstance(t, dict) for t in texts)
            else texts
        )
        if provider_kind == "openrouter":
            payload = {
                "model": self.config.model,
                "input": formatted_input,
                "encoding_format": "float",
                "provider": {
                    "allow_fallbacks": False,
                    **({"only": [self.config.provider]} if self.config.provider else {}),
                },
            }
        else:
            payload = {
                "model": self.config.model,
                "input": formatted_input,
            }
        if self.config.send_dimensions and self.config.dimensions is not None:
            payload["dimensions"] = self.config.dimensions
        if len(json.dumps(payload).encode()) > 32 * 1024 * 1024:
            raise ValueError(
                tr("Batch multimodale oltre 32 MiB", "Multimodal batch exceeds 32 MiB")
            )
        effective_transport = (
            self.transport if self.transport is not None else provider_registry._DEFAULT_TRANSPORT
        )
        try:
            with pooled_client(
                transport=effective_transport, timeout=timeout_seconds, follow_redirects=False
            ) as client:
                diagnostics["requests_attempted"] = 1
                response = client.post(endpoint, json=payload, headers=headers)
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPStatusError as error:
            if provider_kind != "openrouter":
                diagnostics.update(
                    {
                        "cost": 0.0,
                        "cost_currency": "USD",
                        "cost_source": "local",
                        "cost_note": "Locale ($0.00)",
                    }
                )
            try:
                message = str(error.response.json().get("error", {}).get("message", ""))[:500]
                if key_val:
                    message = message.replace(key_val, "[redacted]")
            except (ValueError, AttributeError):
                message = ""
            label = "OpenRouter" if provider_kind == "openrouter" else provider_kind
            raise GenerationError(
                tr(
                    f"Embedding {label} HTTP {error.response.status_code}: {message}; nessun retry",
                    f"Embedding {label} HTTP {error.response.status_code}: {message}; no retry",
                ),
                diagnostics,
            ) from None
        except (httpx.RequestError, ValueError):
            if provider_kind != "openrouter":
                diagnostics.update(
                    {
                        "cost": 0.0,
                        "cost_currency": "USD",
                        "cost_source": "local",
                        "cost_note": "Locale ($0.00)",
                    }
                )
            label = "OpenRouter" if provider_kind == "openrouter" else provider_kind
            raise GenerationError(
                tr(
                    f"Risposta embedding {label} non disponibile",
                    f"Embedding response from {label} unavailable",
                ),
                diagnostics,
            ) from None
        if not isinstance(data, dict):
            raise GenerationError(
                tr("Risposta embedding non valida", "Invalid embedding response"), diagnostics
            )
        diagnostics.update(response_diagnostics(data, provider_kind=provider_kind))
        diagnostics["duration_ms"] = (time.perf_counter() - started) * 1000
        try:
            items = data["data"]
            if len(items) != len(texts) or sorted(item["index"] for item in items) != list(range(len(texts))):
                raise ValueError(
                    tr(
                        "Indici degli embedding mancanti o duplicati",
                        "Missing or duplicate embedding indices",
                    )
                )
            if data.get("model") is not None:
                def _model_aliases(raw_name: str) -> set[str]:
                    folded = raw_name.strip().casefold()
                    aliases = {folded, folded.split(":", 1)[0]}
                    if "/" in folded:
                        tail = folded.rsplit("/", 1)[-1]
                        aliases.add(tail)
                        aliases.add(tail.split(":", 1)[0])
                    return {a for a in aliases if a}

                allowed_models = _model_aliases(self.config.model)
                returned_aliases = _model_aliases(str(data["model"]))
                if not (allowed_models & returned_aliases):
                    raise ValueError(
                        tr("Modello restituito incompatibile", "Returned model is incompatible")
                    )
            raw_vectors = np.array([item["embedding"] for item in sorted(items, key=lambda i: i["index"])])
            if self.config.dimensions is None:
                if raw_vectors.ndim != 2 or raw_vectors.shape[1] < 1:
                    raise ValueError(
                        tr("Dimensioni dei vettori non valide", "Invalid vector dimensions")
                    )
                detected = int(raw_vectors.shape[1])
                vectors = normalized(raw_vectors, detected)
                self.config = self.config.model_copy(update={"dimensions": detected})
                save_detected_dimensions(self.store, self.config, detected)
                diagnostics["dimensions"] = detected
                diagnostics["dimensions_auto_detected"] = True
            else:
                vectors = normalized(raw_vectors, self.config.dimensions)
                diagnostics["dimensions"] = self.config.dimensions
        except (KeyError, TypeError, ValueError):
            raise GenerationError(
                tr(
                    "Vettori embedding non validi o dimensioni incompatibili",
                    "Invalid embedding vectors or incompatible dimensions",
                ),
                diagnostics,
            ) from None
        usage = diagnostics.get("usage") or {}
        tokens = usage.get("prompt_tokens")
        if provider_kind != "openrouter" and diagnostics.get("cost_source") == "local":
            diagnostics["cost_estimate_usd"] = 0.0
        else:
            diagnostics["cost_estimate_usd"] = (
                tokens * self.config.price_per_million_snapshot / 1_000_000
                if type(tokens) is int and tokens >= 0 and self.config.price_per_million_snapshot is not None
                else None
            )
        return vectors, diagnostics


def cache_key(text: str, kind: str, config: EmbeddingConfig) -> str:
    return digest({"input": text, "kind": kind, "config": config.semantic_hash()})


def input_estimate(value):
    if isinstance(value, str):
        return len(value.encode("utf-8")) + 8
    return sum(
        len(p.get("text", "").encode("utf-8")) + (16000 if p.get("type") == "image_url" else 8)
        for p in value["content"]
    )


def chunk_input(chunk, store, config):
    chunk_text = (
        getattr(chunk, "effective_retrieval_text", None)
        or getattr(chunk, "retrieval_text", None)
        or chunk.text
    )
    artifact = chunk.metadata.get("image_artifact")
    if not artifact or config.multimodal_mode == "text":
        return chunk_text
    raw = store.read_bytes(artifact)
    if len(raw) > config.max_image_bytes:
        raise ValueError(
            tr("Immagine oltre il budget embedding", "Image exceeds the embedding budget")
        )
    content = []
    if config.multimodal_mode == "joint":
        content.append({"type": "text", "text": chunk_text})
    content.append(
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(raw).decode()}}
    )
    return {"content": content}


def indexing_plan(index: IndexSnapshot, store: Store, config: EmbeddingConfig) -> dict:
    if config.late_chunking_mode != "off":
        from raglab.late_chunking import validate_late_chunking_support

        validate_late_chunking_support(store, config)
    missing = []
    for chunk in index.chunks:
        if not store.get_embedding(cache_key(chunk_input(chunk, store, config), "document", config)):
            missing.append(chunk)
    batches, current, size = [], [], 0
    for chunk in missing:
        length = input_estimate(chunk_input(chunk, store, config))
        if length > min(config.max_input_bytes, config.max_batch_bytes):
            raise ValueError(
                tr(
                    "Un chunk supera il budget embedding; ridurre il chunking",
                    "A chunk exceeds the embedding budget; reduce chunk size",
                )
            )
        if current and (len(current) >= config.batch_size or size + length > config.max_batch_bytes):
            batches.append(current)
            current, size = [], 0
        current.append(chunk)
        size += length
    if current:
        batches.append(current)
    doc_calls = (
        len({c.source.document_id for c in missing})
        if config.late_chunking_mode == "http"
        else (0 if config.late_chunking_mode == "local" else len(batches))
    )
    token_estimate = sum(input_estimate(chunk_input(c, store, config)) for c in missing)
    return {
        "total_chunks": len(index.chunks),
        "cached_chunks": len(index.chunks) - len(missing),
        "missing_chunks": len(missing),
        "calls": doc_calls,
        "token_upper_bound_estimate": token_estimate,
        "cost_upper_bound_estimate_usd": (
            0.0
            if config.late_chunking_mode == "local"
            else (
                token_estimate * config.price_per_million_snapshot / 1_000_000
                if config.price_per_million_snapshot is not None
                else None
            )
        ),
        "price_per_million_snapshot": config.price_per_million_snapshot,
        "price_date": config.price_date,
        "within_budget": doc_calls <= config.max_index_calls
        and token_estimate <= config.max_index_token_estimate,
        "batches": batches,
    }


def prepare_vectors(
    index: IndexSnapshot,
    store: Store,
    embedder: OpenRouterEmbedder,
    *,
    cancel_check=None,
    on_progress=None,
) -> dict:
    from raglab.progress import ExecutionCancelledError

    config = embedder.config
    if config.dimensions is None:
        detected = load_detected_dimensions(store, config)
        if detected is not None:
            config = config.model_copy(update={"dimensions": detected})
            embedder.config = config
    existing = store.load_vector_index(index.id, config.semantic_hash())
    if existing:
        return {**existing, "reused": True}
    plan = indexing_plan(index, store, config)
    if not plan["within_budget"]:
        raise ValueError(
            tr(
                "Indicizzazione oltre il budget di chiamate/token; ridurre il corpus",
                "Indexing exceeds the call/token budget; reduce the corpus",
            )
        )
    preparation_id = uuid4().hex
    report = {
        "preparation_id": preparation_id,
        "index_id": index.id,
        "config": config.model_dump(),
        "started_at": datetime.now(UTC).isoformat(),
        "plan": {k: v for k, v in plan.items() if k != "batches"},
        "calls": [],
        "status": "running",
    }
    path = store.root / "embedding-preparations" / f"{preparation_id}.json"
    write_json(path, report)
    started = time.perf_counter()
    total_batches = len(plan["batches"])
    try:
        if config.late_chunking_mode != "off":
            from raglab.late_chunking import LateChunkingEmbedder, late_chunking_embedder_for

            lc_embedder = (
                embedder
                if isinstance(embedder, LateChunkingEmbedder)
                else late_chunking_embedder_for(
                    store, config, transport=getattr(embedder, "transport", None)
                )
            )
            docs_by_id = {d.id: d for d in index.documents}
            missing_ids = {c.id for batch in plan["batches"] for c in batch}
            grouped: dict[str, list] = {}
            for chunk in index.chunks:
                if chunk.id in missing_ids:
                    grouped.setdefault(chunk.source.document_id, []).append(chunk)
            total_groups = len(grouped)
            for doc_idx, (doc_id, doc_chunks) in enumerate(grouped.items(), 1):
                if cancel_check is not None:
                    cancel_check()
                if time.perf_counter() - started > 300:
                    raise ValueError(
                        tr(
                            "Tempo massimo di indicizzazione raggiunto; cache parziale conservata",
                            "Maximum indexing time reached; partial cache preserved",
                        )
                    )
                document = docs_by_id.get(doc_id)
                doc_text = document.text if document is not None else "\n\n".join(c.text for c in doc_chunks)
                vectors, diagnostics = lc_embedder.embed_document_chunks(doc_text, doc_chunks)
                if config.dimensions is None and lc_embedder.config.dimensions is not None:
                    config = lc_embedder.config
                    save_detected_dimensions(store, config, config.dimensions)
                    report["config"] = config.model_dump()
                report["calls"].append(diagnostics)
                for chunk, vector in zip(doc_chunks, vectors, strict=True):
                    store.cache_embedding(
                        cache_key(chunk_input(chunk, store, config), "document", config),
                        {
                            "vector_artifact": store.put_bytes(vector_bytes(vector.reshape(1, -1))),
                            "response": diagnostics,
                        },
                    )
                write_json(path, report)
                if on_progress is not None:
                    on_progress(doc_idx, total_groups)
        else:
            for batch_idx, batch in enumerate(plan["batches"], 1):
                if cancel_check is not None:
                    cancel_check()
                if time.perf_counter() - started > 300:
                    raise ValueError(
                        tr(
                            "Tempo massimo di indicizzazione raggiunto; cache parziale conservata",
                            "Maximum indexing time reached; partial cache preserved",
                        )
                    )
                vectors, diagnostics = embedder.embed([chunk_input(c, store, config) for c in batch])
                if config.dimensions is None and embedder.config.dimensions is not None:
                    config = embedder.config
                    save_detected_dimensions(store, config, config.dimensions)
                    report["config"] = config.model_dump()
                report["calls"].append(diagnostics)
                for chunk, vector in zip(batch, vectors, strict=True):
                    store.cache_embedding(
                        cache_key(chunk_input(chunk, store, config), "document", config),
                        {
                            "vector_artifact": store.put_bytes(vector_bytes(vector.reshape(1, -1))),
                            "response": diagnostics,
                        },
                    )
                write_json(path, report)
                if on_progress is not None:
                    on_progress(batch_idx, total_batches)
        if cancel_check is not None:
            cancel_check()
        matrix = np.concatenate(
            [
                read_vectors(
                    store,
                    store.get_embedding(cache_key(chunk_input(c, store, config), "document", config))[
                        "vector_artifact"
                    ],
                )
                for c in index.chunks
            ]
        )
        matrix = normalized(matrix, config.dimensions)
        artifact = store.put_bytes(vector_bytes(matrix))
        manifest = {
            "id": digest({"index": index.id, "config": config.semantic_hash(), "vectors": artifact}),
            "index_id": index.id,
            "config_hash": config.semantic_hash(),
            "config": config.model_dump(),
            "chunk_ids": [c.id for c in index.chunks],
            "dimensions": config.dimensions,
            "late_chunking_mode": config.late_chunking_mode,
            "vectors_artifact": artifact,
            "normalization": "l2-float32-v1",
            "created_at": datetime.now(UTC).isoformat(),
            "preparation_id": preparation_id,
        }
        store.save_vector_index(index.id, config.semantic_hash(), manifest)
        report.update(status="completed", vector_index_id=manifest["id"])
        return {**manifest, "reused": False}
    except ExecutionCancelledError as error:
        report.update(status="cancelled", error=str(error))
        raise
    except Exception as error:
        if isinstance(error, GenerationError):
            report["calls"].append(error.diagnostics)
        report.update(status="failed", error=str(error))
        raise
    finally:
        report["duration_ms"] = (time.perf_counter() - started) * 1000
        report["cost_reported_usd"] = (
            sum(c["cost"] for c in report["calls"])
            if all(c.get("cost") is not None for c in report["calls"])
            else None
        )
        write_json(path, report)


def query_vector(question: str, store: Store, embedder: OpenRouterEmbedder) -> tuple[np.ndarray, dict]:
    text = embedder.config.query_template.format(question)
    return cached_vector(text, "query", store, embedder)


def document_vector(text: str, store: Store, embedder: OpenRouterEmbedder) -> tuple[np.ndarray, dict]:
    return cached_vector(text, "document", store, embedder)


def cached_vector(
    text: str, kind: str, store: Store, embedder: OpenRouterEmbedder
) -> tuple[np.ndarray, dict]:
    if embedder.config.dimensions is None:
        detected = load_detected_dimensions(store, embedder.config)
        if detected is not None:
            embedder.config = embedder.config.model_copy(update={"dimensions": detected})
    key = cache_key(text, kind, embedder.config)
    cached = store.get_embedding(key) if embedder.config.dimensions is not None else None
    if cached:
        return read_vectors(store, cached["vector_artifact"])[0], {
            "cache_hit": True,
            "requests_attempted": 0,
            "cost": 0.0,
            "model": embedder.config.model,
            "usage": None,
            "cache_key": key,
            "cached_response": cached["response"],
        }
    vectors, diagnostics = embedder.embed([text])
    if embedder.config.dimensions is not None:
        save_detected_dimensions(store, embedder.config, embedder.config.dimensions)
    key = cache_key(text, kind, embedder.config)
    store.cache_embedding(
        key, {"vector_artifact": store.put_bytes(vector_bytes(vectors)), "response": diagnostics}
    )
    return vectors[0], {**diagnostics, "cache_key": key}
