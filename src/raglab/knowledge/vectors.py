from __future__ import annotations

import time
from uuid import uuid4

import numpy as np

from raglab.embeddings import cache_key, normalized, read_vectors, vector_bytes
from raglab.generation import ConfigurationError
from raglab.i18n import tr
from raglab.models import digest
from raglab.pipeline import Ledger, TrackedEmbedder
from raglab.storage import write_json


def vector_items(graph):
    return [
        ("node:" + n.id, f"{n.label} [{n.entity_type or n.kind}]\n" + n.description[:1000])
        for n in graph.nodes
    ] + [("community:" + c.id, c.label + "\n" + c.summary[:2400]) for c in graph.communities]


def vector_plan(graph, store, config, max_calls=50, max_tokens=500000):
    items = vector_items(graph)
    unique = list(dict.fromkeys(text for _, text in items))
    missing = [text for text in unique if not store.get_embedding(cache_key(text, "document", config))]
    batches, current, size = [], [], 0
    for text in missing:
        length = len(text.encode("utf-8")) + 8
        if length > min(config.max_input_bytes, config.max_batch_bytes):
            raise ValueError(
                tr(
                    "Un nodo GraphRAG supera il limite di input embedding",
                    "A GraphRAG node exceeds the embedding input limit",
                )
            )
        if current and (len(current) >= config.batch_size or size + length > config.max_batch_bytes):
            batches.append(current)
            current, size = [], 0
        current.append(text)
        size += length
    if current:
        batches.append(current)
    estimate = sum(len(text.encode("utf-8")) + 8 for text in missing)
    existing = store.load_vector_index(graph.id, config.semantic_hash())
    return {
        "items": len(items),
        "unique_texts": len(unique),
        "cached_texts": len(unique) - len(missing),
        "calls": 0 if existing else len(batches),
        "token_upper_bound_estimate": 0 if existing else estimate,
        "cost_upper_bound_estimate_usd": 0
        if existing
        else estimate * config.price_per_million_snapshot / 1000000
        if config.price_per_million_snapshot is not None
        else None,
        "price_date": config.price_date,
        "ready": existing is not None,
        "within_budget": bool(existing) or (len(batches) <= max_calls and estimate <= max_tokens),
        "batches": batches,
    }


def prepare_vectors(
    graph,
    store,
    embedder,
    *,
    max_calls=50,
    max_tokens=500000,
    max_seconds=300,
    cancel_check=None,
    on_progress=None,
):
    from raglab.progress import ExecutionCancelledError

    plan = vector_plan(graph, store, embedder.config, max_calls, max_tokens)
    if plan["ready"]:
        return {**store.load_vector_index(graph.id, embedder.config.semantic_hash()), "reused": True}
    if not plan["within_budget"]:
        raise ValueError(
            tr(
                "Embedding del grafo oltre il budget: nessuna richiesta avviata",
                "Graph embeddings exceed budget: no requests started",
            )
        )
    job_id = uuid4().hex
    ledger = Ledger(store, job_id, max_calls, max_tokens)
    tracked = TrackedEmbedder(embedder, ledger)
    ledger.begin("knowledge-vectors")
    started = time.monotonic()
    report = {"job_id": job_id, "knowledge_graph_id": graph.id, "status": "running"}
    total_batches = len(plan["batches"])
    try:
        for batch_idx, batch in enumerate(plan["batches"], 1):
            if cancel_check is not None:
                cancel_check()
            if time.monotonic() - started > max_seconds:
                raise ValueError(
                    tr(
                        "Tempo massimo embedding raggiunto; cache parziale conservata",
                        "Embedding timeout reached; partial cache preserved",
                    )
                )
            vectors, diagnostics = tracked.embed(batch)
            for text, vector in zip(batch, vectors, strict=True):
                store.cache_embedding(
                    cache_key(text, "document", embedder.config),
                    {
                        "vector_artifact": store.put_bytes(vector_bytes(vector.reshape(1, -1))),
                        "response": diagnostics,
                    },
                )
            if on_progress is not None:
                on_progress(batch_idx, total_batches)
        if cancel_check is not None:
            cancel_check()
        items = vector_items(graph)
        matrix = normalized(
            np.concatenate(
                [
                    read_vectors(
                        store,
                        store.get_embedding(cache_key(text, "document", embedder.config))["vector_artifact"],
                    )
                    for _, text in items
                ]
            ),
            embedder.config.dimensions,
        )
        artifact = store.put_bytes(vector_bytes(matrix))
        descriptor = {
            "id": digest([graph.id, embedder.config.semantic_hash(), artifact]),
            "knowledge_graph_id": graph.id,
            "config_hash": embedder.config.semantic_hash(),
            "item_ids": [key for key, _ in items],
            "vectors_artifact": artifact,
            "dimensions": embedder.config.dimensions,
            "config": embedder.config.model_dump(mode="json"),
        }
        store.save_vector_index(graph.id, embedder.config.semantic_hash(), descriptor)
        report["status"] = "completed"
        return {**descriptor, "job_id": job_id, "reused": False, "ledger": ledger.summary()}
    except ExecutionCancelledError as error:
        report.update(status="cancelled", error=str(error))
        raise
    except Exception as error:
        report.update(status="failed", error=str(error))
        raise
    finally:
        report["ledger"] = ledger.summary()
        write_json(store.root / "knowledge-vector-jobs" / f"{job_id}.json", report)


def descriptor_for(graph, store, embedding_config):
    descriptor = store.load_vector_index(graph.id, embedding_config.semantic_hash())
    if not descriptor or descriptor["item_ids"] != [key for key, _ in vector_items(graph)]:
        raise ConfigurationError(
            tr(
                "Embedding dei nodi GraphRAG non pronti: preparali nella scheda GraphRAG",
                "GraphRAG node embeddings are not ready: build them in the Knowledge tab",
            )
        )
    return descriptor
