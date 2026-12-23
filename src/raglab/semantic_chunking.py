"""Preflight e cache degli embedding per i confini semantici, solo OpenRouter."""

from __future__ import annotations

import time

import numpy as np

from raglab.embeddings import cache_key, normalized, read_vectors, vector_bytes
from raglab.generation import GenerationError
from raglab.i18n import tr
from raglab.splitters import semantic_units
from raglab.storage import write_json


def semantic_plan(documents, config, counter, store, embedding_config, budget=None):
    budget = budget or {"max_calls": 50, "max_tokens": 500000}
    texts = list(
        dict.fromkeys(
            text for doc in documents for _, values in semantic_units(doc, config, counter) for text in values
        )
    )
    missing = [
        text for text in texts if not store.get_embedding(cache_key(text, "document", embedding_config))
    ]
    batches, current, size = [], [], 0
    for text in missing:
        length = len(text.encode("utf-8")) + 8
        if length > min(embedding_config.max_input_bytes, embedding_config.max_batch_bytes):
            raise ValueError(
                tr(
                    "Finestra semantica troppo grande per il budget embedding; ridurre buffer o token",
                    "Semantic window exceeds the embedding budget; reduce buffer or token limit",
                )
            )
        if current and (
            len(current) >= embedding_config.batch_size or size + length > embedding_config.max_batch_bytes
        ):
            batches.append(current)
            current, size = [], 0
        current.append(text)
        size += length
    if current:
        batches.append(current)
    estimate = sum(len(text.encode("utf-8")) + 8 for text in missing)
    return {
        "units": len(texts),
        "cached_units": len(texts) - len(missing),
        "calls": len(batches),
        "token_upper_bound_estimate": estimate,
        "cost_upper_bound_estimate_usd": estimate * embedding_config.price_per_million_snapshot / 1000000
        if embedding_config.price_per_million_snapshot is not None
        else None,
        "price_date": embedding_config.price_date,
        "model": embedding_config.model,
        "provider": embedding_config.provider,
        "within_budget": len(batches) <= budget["max_calls"] and estimate <= budget["max_tokens"],
        "batches": batches,
    }


def prepare_semantics(
    documents, config, counter, store, embedder, *, audit=None, budget=None, check_cancelled=None
):
    audit = audit if audit is not None else {}
    plan = semantic_plan(documents, config, counter, store, embedder.config, budget)
    audit.setdefault("plan", {k: v for k, v in plan.items() if k != "batches"})
    if not plan["within_budget"]:
        raise ValueError(
            tr(
                "Chunking semantico oltre il limite di chiamate/token scelto; nessuna chiamata avviata",
                "Semantic chunking exceeds the call/token limit; no calls started",
            )
        )
    calls = audit.setdefault("calls", [])
    started = time.monotonic()
    for batch in plan["batches"]:
        if check_cancelled is not None:
            check_cancelled()
        if time.monotonic() - started > 300:
            raise ValueError(
                tr(
                    "Tempo massimo chunking raggiunto; embedding parziali conservati in cache",
                    "Chunking timeout reached; partial embeddings preserved in cache",
                )
            )
        if audit.get("job_id"):
            write_json(store.root / "chunking-preparations" / f"{audit['job_id']}.json", audit)
        try:
            vectors, diagnostics = embedder.embed(batch)
        except GenerationError as error:
            calls.append(error.diagnostics)
            raise
        calls.append(diagnostics)
        for text, vector in zip(batch, normalized(vectors, embedder.config.dimensions), strict=True):
            store.cache_embedding(
                cache_key(text, "document", embedder.config),
                {
                    "vector_artifact": store.put_bytes(vector_bytes(vector.reshape(1, -1))),
                    "response": diagnostics,
                },
            )
        if audit.get("job_id"):
            write_json(store.root / "chunking-preparations" / f"{audit['job_id']}.json", audit)


def cached_vectors(texts, store, config):
    hashes = [store.get_embedding(cache_key(text, "document", config))["vector_artifact"] for text in texts]
    return normalized(np.concatenate([read_vectors(store, h) for h in hashes]), config.dimensions), hashes
