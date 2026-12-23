"""Contratti e backend pluggable per il Late Chunking (HTTP nativo + extra locale opzionale)."""

from __future__ import annotations

import importlib.util
import sys
from abc import ABC, abstractmethod
from collections.abc import Sequence

import httpx
import numpy as np

from raglab.generation import ConfigurationError, GenerationError, response_diagnostics
from raglab.http_client import pooled_client
from raglab.i18n import tr


def _missing_local_ml_error() -> ConfigurationError:
    return ConfigurationError(
        tr(
            "Dipendenze ML locali non installate (transformers / torch). "
            "Installa l'extra opzionale .[local-ml] con `uv sync --extra local-ml` "
            "oppure `pip install -e '.[local-ml]'`.",
            "Local ML dependencies are not installed (transformers / torch). "
            "Install the optional extra with `uv sync --extra local-ml` "
            "or `pip install -e '.[local-ml]'`.",
        )
    )


def load_local_ml_modules():
    """Importa on-demand `torch` e `transformers` solo quando una modalità locale viene eseguita."""
    try:
        import torch  # type: ignore[import-not-found]
        import transformers  # type: ignore[import-not-found]
    except ImportError as exc:
        raise _missing_local_ml_error() from exc
    return torch, transformers


def is_local_ml_available() -> bool:
    """Verifica senza caricamenti pesanti se `torch` e `transformers` sono disponibili."""
    if "torch" in sys.modules and "transformers" in sys.modules:
        return sys.modules["torch"] is not None and sys.modules["transformers"] is not None
    return (
        importlib.util.find_spec("torch") is not None
        and importlib.util.find_spec("transformers") is not None
    )


def select_local_ml_device(torch_mod) -> str:
    """Seleziona `mps` su Apple Silicon se disponibile, altrimenti `cpu`."""
    backends = getattr(torch_mod, "backends", None)
    mps = getattr(backends, "mps", None)
    if mps is not None and callable(getattr(mps, "is_available", None)) and mps.is_available():
        return "mps"
    return "cpu"


def validate_late_chunking_support(store, config) -> None:
    """Valida in anticipo che il profilo o l'extra locale supportino il Late Chunking scelto."""
    mode = getattr(config, "late_chunking_mode", "off")
    if mode == "off":
        return
    if mode == "local":
        load_local_ml_modules()
        return
    if mode == "http":
        if store is None:
            raise ConfigurationError(
                tr(
                    "La modalità Late Chunking HTTP richiede uno store/profilo AI compatibile "
                    "(late_chunking=True).",
                    "HTTP Late Chunking mode requires a compatible AI profile "
                    "(late_chunking=True).",
                )
            )
        from raglab.providers import resolve_provider_profile

        profile = resolve_provider_profile(
            store, role="embedding", provider_id=getattr(config, "provider_id", None)
        )
        if not profile.capabilities.embeddings:
            raise ConfigurationError(
                tr(
                    f"Il profilo AI '{profile.name}' non supporta gli embedding necessari per Late Chunking.",
                    f"AI profile '{profile.name}' does not support embeddings required for Late Chunking.",
                )
            )
        if not profile.capabilities.late_chunking:
            raise ConfigurationError(
                tr(
                    f"Il profilo AI '{profile.name}' non dichiara la capacità `late_chunking`. "
                    "Disattiva Late Chunking (off) oppure usa `local` con .[local-ml].",
                    f"AI profile '{profile.name}' does not advertise `late_chunking`. "
                    "Set Late Chunking to off or use `local` with .[local-ml].",
                )
            )
        return
    raise ConfigurationError(
        tr(
            f"Modalità Late Chunking non supportata: {mode}",
            f"Unsupported Late Chunking mode: {mode}",
        )
    )


class LateChunkingEmbedder(ABC):
    """Contratto base per il pooling vettoriale full-document sui singoli chunk."""

    def __init__(self, config):
        self.config = config

    @abstractmethod
    def embed_document_chunks(
        self, document_text: str, chunks: Sequence
    ) -> tuple[np.ndarray, dict]:
        """Codifica il documento e restituisce una matrice L2-normalizzata (len(chunks), dim)."""


class HttpLateChunkingEmbedder(LateChunkingEmbedder):
    """Backend HTTP `late_chunking=true` compatibile Jina/TEI/OpenAI-like senza dipendenze ML."""

    def __init__(self, config, store, *, transport: httpx.BaseTransport | None = None):
        super().__init__(config)
        self.store = store
        self.transport = transport

    def embed_document_chunks(
        self, document_text: str, chunks: Sequence
    ) -> tuple[np.ndarray, dict]:
        from raglab import providers as provider_registry
        from raglab.embeddings import normalized

        validate_late_chunking_support(self.store, self.config)
        resolved = provider_registry.resolve_client_config(
            self.store,
            role="embedding",
            provider_id=self.config.provider_id,
            model=self.config.model,
        )
        chunk_texts = [
            getattr(chunk, "effective_retrieval_text", None)
            or getattr(chunk, "retrieval_text", None)
            or chunk.text
            for chunk in chunks
        ]
        payload = {
            "model": resolved.model,
            "input": chunk_texts,
            "late_chunking": True,
        }
        if self.config.send_dimensions and self.config.dimensions is not None:
            payload["dimensions"] = self.config.dimensions
        if resolved.provider_kind == "openrouter" and self.config.provider:
            payload["provider"] = {"order": [self.config.provider], "allow_fallbacks": False}

        headers = resolved.build_headers()
        diagnostics: dict = {
            "gateway": resolved.provider_kind,
            "provider_profile_id": resolved.provider_id,
            "provider_kind": resolved.provider_kind,
            "model": resolved.model,
            "late_chunking": True,
            "late_chunking_mode": "http",
            "document_length": len(document_text),
            "requests_attempted": 1,
            "cost": 0.0 if resolved.provider_kind != "openrouter" else None,
            "usage": None,
        }
        if resolved.provider_kind != "openrouter":
            diagnostics.update(
                {
                    "cost_currency": "USD",
                    "cost_source": "local",
                    "cost_note": "Locale ($0.00)",
                }
            )

        effective_transport = (
            self.transport if self.transport is not None else provider_registry._DEFAULT_TRANSPORT
        )
        try:
            with pooled_client(
                timeout=resolved.timeout_seconds, transport=effective_transport
            ) as client:
                response = client.post(
                    resolved.embeddings_endpoint, json=payload, headers=headers
                )
                response.raise_for_status()
                data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise GenerationError(
                tr(
                    f"Risposta Late Chunking HTTP ({resolved.provider_kind}) non disponibile: {exc}",
                    f"HTTP Late Chunking ({resolved.provider_kind}) response unavailable: {exc}",
                ),
                diagnostics,
            ) from None

        diagnostics.update(response_diagnostics(data, provider_kind=resolved.provider_kind))
        try:
            rows = sorted(data["data"], key=lambda item: item["index"])
            if len(rows) != len(chunks) or [row["index"] for row in rows] != list(range(len(chunks))):
                raise ValueError
            matrix = np.asarray([row["embedding"] for row in rows], dtype=np.float32)
            detected_dim = int(matrix.shape[1]) if matrix.ndim == 2 else None
            if (
                self.config.dimensions is None
                and detected_dim is not None
                and detected_dim > 0
            ):
                self.config = self.config.model_copy(update={"dimensions": detected_dim})
                diagnostics["detected_dimensions"] = detected_dim
            vectors = normalized(matrix, self.config.dimensions)
        except (KeyError, TypeError, ValueError, IndexError):
            raise GenerationError(
                tr("Vettori Late Chunking HTTP non validi", "Invalid HTTP Late Chunking vectors"),
                diagnostics,
            ) from None
        return vectors, diagnostics


class LocalLateChunkingEmbedder(LateChunkingEmbedder):
    """Backend locale lazy-loaded tramite `transformers` + `torch` con token-span mean pooling."""

    def __init__(self, config, *, tokenizer=None, model=None):
        super().__init__(config)
        self._tokenizer = tokenizer
        self._model = model
        self._device: str | None = None

    def _ensure_loaded(self):
        torch_mod, transformers_mod = load_local_ml_modules()
        if self._device is None:
            self._device = select_local_ml_device(torch_mod)
        if self._tokenizer is None:
            self._tokenizer = transformers_mod.AutoTokenizer.from_pretrained(self.config.model)
        if self._model is None:
            loaded = transformers_mod.AutoModel.from_pretrained(self.config.model)
            self._model = loaded.to(self._device) if hasattr(loaded, "to") else loaded
            if hasattr(self._model, "eval"):
                self._model.eval()
        return torch_mod

    def embed_document_chunks(
        self, document_text: str, chunks: Sequence
    ) -> tuple[np.ndarray, dict]:
        from raglab.embeddings import normalized

        torch_mod = self._ensure_loaded()
        encoded = self._tokenizer(
            document_text,
            return_offsets_mapping=True,
            truncation=True,
            max_length=self.config.max_embedding_tokens,
        )
        raw_offsets = encoded.pop("offset_mapping", [[]])
        offsets = list(raw_offsets[0]) if raw_offsets else []

        model_inputs = {}
        for key, value in encoded.items():
            tensor_val = value.to(self._device) if hasattr(value, "to") else value
            model_inputs[key] = tensor_val

        with torch_mod.no_grad():
            outputs = self._model(**model_inputs)

        hidden_obj = getattr(outputs, "last_hidden_state", None)
        if hidden_obj is None:
            hidden_obj = outputs[0]
        if hasattr(hidden_obj, "detach"):
            hidden_obj = hidden_obj.detach()
        if hasattr(hidden_obj, "cpu"):
            hidden_obj = hidden_obj.cpu()
        raw_hidden = hidden_obj.numpy() if hasattr(hidden_obj, "numpy") else hidden_obj
        hidden = np.asarray(raw_hidden, dtype=np.float32)
        if hidden.ndim == 3:
            hidden = hidden[0]

        non_special_indices = [
            idx for idx, (start, end) in enumerate(offsets) if idx < hidden.shape[0] and end > start
        ]
        fallback_indices = non_special_indices or list(range(hidden.shape[0]))
        pooled_rows: list[np.ndarray] = []
        for chunk in chunks:
            c_start, c_end = chunk.source.start, chunk.source.end
            span_indices = [
                idx
                for idx, (tok_start, tok_end) in enumerate(offsets)
                if idx < hidden.shape[0] and tok_end > tok_start and tok_end > c_start and tok_start < c_end
            ]
            chosen = span_indices or fallback_indices
            pooled_rows.append(np.mean(hidden[chosen], axis=0))

        matrix = np.vstack(pooled_rows).astype(np.float32)
        detected_dim = int(matrix.shape[1]) if matrix.ndim == 2 else None
        if self.config.dimensions is None and detected_dim is not None and detected_dim > 0:
            self.config = self.config.model_copy(update={"dimensions": detected_dim})
        vectors = normalized(matrix, self.config.dimensions)
        diagnostics = {
            "gateway": "local_ml",
            "provider_kind": "local_ml",
            "model": self.config.model,
            "device": self._device,
            "late_chunking": True,
            "late_chunking_mode": "local",
            "requests_attempted": 0,
            "cost": 0.0,
            "cost_currency": "USD",
            "cost_source": "local",
            "cost_note": "Locale ($0.00)",
            "dimensions": int(vectors.shape[1]),
        }
        return vectors, diagnostics


def late_chunking_embedder_for(
    store, config, *, transport: httpx.BaseTransport | None = None
) -> LateChunkingEmbedder:
    """Istanzia il backend Late Chunking coerente con `EmbeddingConfig.late_chunking_mode`."""
    validate_late_chunking_support(store, config)
    if config.late_chunking_mode == "http":
        return HttpLateChunkingEmbedder(config, store, transport=transport)
    if config.late_chunking_mode == "local":
        return LocalLateChunkingEmbedder(config)
    raise ConfigurationError(f"Modalità Late Chunking non valida: {config.late_chunking_mode}")
