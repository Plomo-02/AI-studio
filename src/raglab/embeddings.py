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
from pydantic import Field, SecretStr

from raglab.generation import OPENROUTER_BASE_URL, ConfigurationError, GenerationError, response_diagnostics
from raglab.http_client import pooled_client
from raglab.models import Contract, IndexSnapshot, digest
from raglab.runtime import api_key as runtime_key
from raglab.runtime import option, settings
from raglab.storage import Store, write_json

QUERY_TEMPLATE = (
    "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery: {}"
)


class EmbeddingConfig(Contract):
    model: str = Field(default="qwen/qwen3-embedding-8b", pattern=r"^[^\s/]+/[^\s]+$")
    provider: str = "deepinfra/us"
    dimensions: int = Field(default=4096, ge=1, le=65536)
    query_template: str = QUERY_TEMPLATE
    send_dimensions: bool = False
    multimodal_mode: Literal["text", "image", "joint"] = "text"
    max_image_bytes: int = Field(default=4 * 1024 * 1024, ge=1024, le=20 * 1024 * 1024)
    cache_revision: str = "qwen3-retrieval-v1"
    max_input_bytes: int = 32000
    max_batch_bytes: int = 24000
    batch_size: int = Field(default=16, ge=1, le=64)
    max_index_calls: int = Field(default=50, ge=1, le=100)
    max_index_token_estimate: int = Field(default=500000, ge=1)
    price_per_million_snapshot: float | None = 0.01
    price_date: str = "2026-10-29"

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
        return digest(identity)

    @classmethod
    def from_env(cls):
        try:
            current = settings.get()
            if current is not None and "embedding" in current:
                return cls.model_validate(current["embedding"])
            model = option("RAG_EMBEDDING_MODEL", "qwen/qwen3-embedding-8b")
            return cls(
                model=model,
                provider=option(
                    "RAG_EMBEDDING_PROVIDER", "deepinfra/us" if model == "qwen/qwen3-embedding-8b" else ""
                ),
                dimensions=int(option("RAG_EMBEDDING_DIMENSIONS", "4096")),
                query_template=QUERY_TEMPLATE if model == "qwen/qwen3-embedding-8b" else "{}",
                price_per_million_snapshot=0.01 if model == "qwen/qwen3-embedding-8b" else None,
                cache_revision=option("RAG_EMBEDDING_CACHE_REVISION", "qwen3-retrieval-v1"),
            )
        except ValueError:
            raise ConfigurationError("Configurazione embedding non valida") from None


def normalized(array: np.ndarray, dimensions: int | None = None) -> np.ndarray:
    array = np.asarray(array, dtype=np.float32)
    if array.ndim != 2 or (dimensions is not None and array.shape[1] != dimensions):
        raise ValueError("Dimensioni dei vettori incompatibili")
    norms = np.linalg.norm(array, axis=1, keepdims=True)
    if not np.isfinite(array).all() or not np.isfinite(norms).all() or np.any(norms == 0):
        raise ValueError("Embedding non finiti o vettori nulli")
    return array / norms


def vector_bytes(array: np.ndarray) -> bytes:
    file = io.BytesIO()
    np.save(file, array.astype(np.float32), allow_pickle=False)
    return file.getvalue()


def read_vectors(store: Store, artifact: str) -> np.ndarray:
    return np.load(io.BytesIO(store.read_bytes(artifact)), allow_pickle=False)


class OpenRouterEmbedder:
    def __init__(
        self,
        config: EmbeddingConfig | None = None,
        *,
        api_key: SecretStr | None = None,
        transport: httpx.BaseTransport | None = None,
    ):
        self.config = config or EmbeddingConfig.from_env()
        key = runtime_key()
        self.api_key = api_key or SecretStr(key)
        self.transport = transport

    def embed(self, texts: list) -> tuple[np.ndarray, dict]:
        if not self.api_key.get_secret_value():
            raise ConfigurationError("OpenRouter non configurato: OPENROUTER_API_KEY")
        if not texts or any(not text or input_estimate(text) > self.config.max_input_bytes for text in texts):
            raise ValueError("Input embedding vuoto o oltre il limite conservativo; nessun troncamento")
        estimated = sum(input_estimate(text) for text in texts)
        if estimated > self.config.max_batch_bytes:
            raise ValueError("Batch embedding oltre il budget conservativo")
        started = time.perf_counter()
        diagnostics = {
            "gateway": "openrouter",
            "model": self.config.model,
            "provider_requested": self.config.provider,
            "requests_attempted": 0,
            "input_token_upper_bound_estimate": estimated,
            "usage": None,
            "cost": None,
            "cache_hit": False,
        }
        payload = {
            "model": self.config.model,
            "input": [{"content": [{"type": "text", "text": t}]} if isinstance(t, str) else t for t in texts]
            if any(isinstance(t, dict) for t in texts)
            else texts,
            "encoding_format": "float",
            "provider": {
                "allow_fallbacks": False,
                **({"only": [self.config.provider]} if self.config.provider else {}),
            },
        }
        if self.config.send_dimensions:
            payload["dimensions"] = self.config.dimensions
        if len(json.dumps(payload).encode()) > 32 * 1024 * 1024:
            raise ValueError("Batch multimodale oltre 32 MiB")
        try:
            with pooled_client(transport=self.transport, timeout=60, follow_redirects=False) as client:
                diagnostics["requests_attempted"] = 1
                response = client.post(
                    OPENROUTER_BASE_URL + "/embeddings",
                    json=payload,
                    headers={"Authorization": "Bearer " + self.api_key.get_secret_value()},
                )
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPStatusError as error:
            try:
                message = str(error.response.json().get("error", {}).get("message", ""))[:500]
                message = message.replace(self.api_key.get_secret_value(), "[redacted]")
            except (ValueError, AttributeError):
                message = ""
            raise GenerationError(
                f"Embedding OpenRouter HTTP {error.response.status_code}: {message}; nessun retry",
                diagnostics,
            ) from None
        except (httpx.RequestError, ValueError):
            raise GenerationError("Risposta embedding OpenRouter non disponibile", diagnostics) from None
        if not isinstance(data, dict):
            raise GenerationError("Risposta embedding non valida", diagnostics)
        diagnostics.update(response_diagnostics(data))
        diagnostics["duration_ms"] = (time.perf_counter() - started) * 1000
        try:
            items = data["data"]
            if len(items) != len(texts) or sorted(item["index"] for item in items) != list(range(len(texts))):
                raise ValueError("Indici degli embedding mancanti o duplicati")
            if data.get("model") is not None and str(data["model"]).casefold() not in {
                self.config.model.casefold(),
                self.config.model.split("/", 1)[1].casefold(),
            }:
                raise ValueError("Modello restituito incompatibile")
            vectors = normalized(
                np.array([item["embedding"] for item in sorted(items, key=lambda i: i["index"])]),
                self.config.dimensions,
            )
        except (KeyError, TypeError, ValueError):
            raise GenerationError(
                "Vettori embedding non validi o dimensioni incompatibili", diagnostics
            ) from None
        usage = diagnostics.get("usage") or {}
        tokens = usage.get("prompt_tokens")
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
    artifact = chunk.metadata.get("image_artifact")
    if not artifact or config.multimodal_mode == "text":
        return chunk.text
    raw = store.read_bytes(artifact)
    if len(raw) > config.max_image_bytes:
        raise ValueError("Immagine oltre il budget embedding")
    content = []
    if config.multimodal_mode == "joint":
        content.append({"type": "text", "text": chunk.text})
    content.append(
        {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(raw).decode()}}
    )
    return {"content": content}


def indexing_plan(index: IndexSnapshot, store: Store, config: EmbeddingConfig) -> dict:
    missing = []
    for chunk in index.chunks:
        if not store.get_embedding(cache_key(chunk_input(chunk, store, config), "document", config)):
            missing.append(chunk)
    batches, current, size = [], [], 0
    for chunk in missing:
        length = input_estimate(chunk_input(chunk, store, config))
        if length > min(config.max_input_bytes, config.max_batch_bytes):
            raise ValueError("Un chunk supera il budget embedding; ridurre il chunking")
        if current and (len(current) >= config.batch_size or size + length > config.max_batch_bytes):
            batches.append(current)
            current, size = [], 0
        current.append(chunk)
        size += length
    if current:
        batches.append(current)
    token_estimate = sum(input_estimate(chunk_input(c, store, config)) for c in missing)
    return {
        "total_chunks": len(index.chunks),
        "cached_chunks": len(index.chunks) - len(missing),
        "missing_chunks": len(missing),
        "calls": len(batches),
        "token_upper_bound_estimate": token_estimate,
        "cost_upper_bound_estimate_usd": token_estimate * config.price_per_million_snapshot / 1_000_000
        if config.price_per_million_snapshot is not None
        else None,
        "price_per_million_snapshot": config.price_per_million_snapshot,
        "price_date": config.price_date,
        "within_budget": len(batches) <= config.max_index_calls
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
    existing = store.load_vector_index(index.id, config.semantic_hash())
    if existing:
        return {**existing, "reused": True}
    plan = indexing_plan(index, store, config)
    if not plan["within_budget"]:
        raise ValueError("Indicizzazione oltre il budget di chiamate/token; ridurre il corpus")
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
        for batch_idx, batch in enumerate(plan["batches"], 1):
            if cancel_check is not None:
                cancel_check()
            if time.perf_counter() - started > 300:
                raise ValueError("Tempo massimo di indicizzazione raggiunto; cache parziale conservata")
            vectors, diagnostics = embedder.embed([chunk_input(c, store, config) for c in batch])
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
    key = cache_key(text, kind, embedder.config)
    cached = store.get_embedding(key)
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
    store.cache_embedding(
        key, {"vector_artifact": store.put_bytes(vector_bytes(vectors)), "response": diagnostics}
    )
    return vectors[0], {**diagnostics, "cache_key": key}
