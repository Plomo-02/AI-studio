from __future__ import annotations

import time
from datetime import UTC, datetime
from uuid import uuid4

from raglab.chunking import chunk_document
from raglab.contextual_chunking import contextual_plan, contextualize_chunks
from raglab.embeddings import OpenRouterEmbedder
from raglab.engine import execute_graph
from raglab.graphs import default_graphs
from raglab.i18n import tr
from raglab.models import IndexSnapshot, RetrievalConfig, digest
from raglab.semantic_chunking import prepare_semantics, semantic_plan
from raglab.storage import write_json

CATALOG = [
    (
        "tokens",
        "Finestre a token",
        "Finestre di dimensione fissa con overlap esatto in token. Baseline riproducibile.",
    ),
    (
        "characters",
        "Finestre a caratteri",
        "Finestre di caratteri Unicode, con limite aggiuntivo a token e overlap a token.",
    ),
    ("sentences", "Frasi", "Raggruppa frasi intere entro il budget; separazione euristica multilingue."),
    (
        "paragraphs",
        "Paragrafi",
        "Raggruppa paragrafi separati da righe vuote. Token di fallback per paragrafi lunghi.",
    ),
    ("recursive", "Ricorsivo", "Divide prima per paragrafi, poi righe, frasi, parole e infine token."),
    (
        "structure",
        "Structure-aware",
        "Rispetta la gerarchia dei titoli Markdown e i blocchi: prosa, liste, tabelle e fence.",
    ),
    (
        "code",
        "Code-aware",
        "Separa blocchi Markdown e funzioni/classi Python tramite AST statico. "
        "Fallback ricorsivo per altri linguaggi.",
    ),
    (
        "semantic",
        "Semantico",
        "Confini dalle distanze coseno tra gruppi di frasi: embedding tramite OpenRouter, con cache.",
    ),
    (
        "parent_child",
        "Parent–child",
        "Indicizza child piccoli e recupera il parent più ampio come contesto. Parent condivisi deduplicati.",
    ),
    (
        "sentence_window",
        "Sentence window",
        "Indicizza ogni frase e aggiunge le frasi vicine al contesto, entro un budget separato.",
    ),
]

CATALOG_EN = [
    (
        "tokens",
        "Token windows",
        "Fixed-size windows with exact token overlap. Reproducible baseline.",
    ),
    (
        "characters",
        "Character windows",
        "Unicode character windows with an additional token cap and token overlap.",
    ),
    (
        "sentences",
        "Sentences",
        "Groups whole sentences within the token budget; multilingual heuristic splitting.",
    ),
    (
        "paragraphs",
        "Paragraphs",
        "Groups paragraphs separated by blank lines. Falls back to tokens for long paragraphs.",
    ),
    (
        "recursive",
        "Recursive",
        "Splits by paragraphs, then lines, sentences, words, and finally tokens.",
    ),
    (
        "structure",
        "Structure-aware",
        "Preserves Markdown heading hierarchy and blocks: prose, lists, tables, and code fences.",
    ),
    (
        "code",
        "Code-aware",
        "Splits Markdown blocks and Python functions/classes via static AST. "
        "Recursive fallback for other languages.",
    ),
    (
        "semantic",
        "Semantic",
        "Boundaries from cosine distances between sentence groups using cached embeddings.",
    ),
    (
        "parent_child",
        "Parent–child",
        "Indexes small child chunks and retrieves the broader parent as context. "
        "Shared parents are deduplicated.",
    ),
    (
        "sentence_window",
        "Sentence window",
        "Indexes each sentence and adds surrounding sentences to context within a separate budget.",
    ),
]


def catalog(locale: str | None = None):
    from raglab.i18n import get_locale, normalize_locale

    resolved = normalize_locale(locale) if locale is not None else get_locale()
    entries = CATALOG if resolved == "it" else CATALOG_EN
    return [
        {"id": key, "label": label, "description": description, "paid": key == "semantic"}
        for key, label, description in entries
    ]


def _preview_base_chunks(index, config, counter):
    if config.strategy != "semantic":
        return [c for doc in index.documents for c in chunk_document(doc, config, counter)]
    if (
        index.chunk_config.strategy == "semantic"
        and index.chunk_config.max_tokens == config.max_tokens
        and index.chunk_config.semantic_threshold == config.semantic_threshold
    ):
        return list(index.chunks)
    fallback = config.model_copy(update={"strategy": "sentences", "overlap": 0})
    return [c for doc in index.documents for c in chunk_document(doc, fallback, counter)]


def preflight(index, config, counter, store, embedder, budget):
    if (
        counter.file_hash != index.tokenizer_hash
        or config.tokenizer_revision != index.chunk_config.tokenizer_revision
    ):
        raise ValueError(
            tr("Tokenizer diverso dall'indice di partenza", "Tokenizer does not match the source index")
        )
    if config.strategy == "semantic":
        plan = semantic_plan(index.documents, config, counter, store, embedder.config, budget)
        result = {k: v for k, v in plan.items() if k != "batches"}
    else:
        result = {
            "calls": 0,
            "units": 0,
            "cached_units": 0,
            "token_upper_bound_estimate": 0,
            "cost_upper_bound_estimate_usd": 0.0,
            "within_budget": True,
        }
    if config.contextual_mode != "none":
        base_chunks = _preview_base_chunks(index, config, counter)
        ctx = contextual_plan(index.documents, base_chunks, config, store, budget=budget)
        result["contextual"] = ctx
        result["calls"] = result["calls"] + ctx["calls"]
        result["token_upper_bound_estimate"] = (
            result["token_upper_bound_estimate"] + ctx["token_upper_bound_estimate"]
        )
        result["within_budget"] = bool(result["within_budget"] and ctx["within_budget"])
        if config.strategy != "semantic":
            result["units"] = ctx["units"]
            result["cached_units"] = ctx["cached_units"]
    return result


def make_snapshot(documents, chunks, config, counter, store, graph, audit, embedder=None, *, persist=True):
    if not chunks:
        raise ValueError(tr("Nessun chunk indicizzabile", "No indexable chunks"))
    collection_id = digest([d.id for d in documents])
    identity = {
        "collection": collection_id,
        "graph": graph.semantic_hash(),
        "tokenizer": counter.file_hash,
        "implementation": "bm25-okapi-v1",
    }
    provenance = None
    if config.strategy != "tokens" or config.contextual_mode != "none":
        provenance = store.put_json(
            {
                "algorithm": "source-splitters-v1",
                "config": config.effective_parameters(),
                "embedding_config": embedder.config.model_dump() if embedder else None,
                "evidence": audit.get("evidence", []),
                "contextual": audit.get("contextual"),
            }
        )
        identity.update(chunks=[c.id for c in chunks], chunking_artifact=provenance)
        if config.contextual_mode != "none":
            identity["retrieval_texts"] = [c.retrieval_text for c in chunks]
    result = IndexSnapshot(
        id=digest(identity),
        collection_id=collection_id,
        documents=tuple(documents),
        chunks=tuple(chunks),
        chunk_config=config,
        tokenizer_hash=counter.file_hash,
        chunking_artifact=provenance,
    )
    if persist:
        try:
            previous = store.load_index(result.id)
        except ValueError:
            store.save_index(result)
        else:
            if previous.chunks != result.chunks or previous.documents != result.documents:
                raise ValueError(tr("Collisione tra versioni dell'indice", "Index version collision"))
            result = previous
    return result


def chunk_job(
    index,
    config,
    counter,
    store,
    *,
    embedder=None,
    budget=None,
    document_name=None,
    preview=False,
    cancel_check=None,
    generator=None,
    on_progress=None,
):
    from raglab.progress import ExecutionCancelledError

    if (
        counter.file_hash != index.tokenizer_hash
        or config.tokenizer_revision != index.chunk_config.tokenizer_revision
    ):
        raise ValueError(
            tr("Tokenizer diverso dall'indice di partenza", "Tokenizer does not match the source index")
        )
    documents = list(index.documents)
    if preview:
        documents = [d for d in documents if d.name == document_name]
        if not documents:
            raise ValueError(
                tr(
                    "Scegli un documento presente nell'indice per l'anteprima",
                    "Choose a document present in the index to preview",
                )
            )
    actual_embedder = (embedder or OpenRouterEmbedder(store=store)) if config.strategy == "semantic" else None
    job_id = uuid4().hex
    audit = {
        "job_id": job_id,
        "source_index_id": index.id,
        "preview": preview,
        "started_at": datetime.now(UTC).isoformat(),
        "config": config.effective_parameters(),
        "budget": budget,
        "calls": [],
        "evidence": [],
        "status": "running",
    }
    path = store.root / "chunking-preparations" / f"{job_id}.json"
    started = time.perf_counter()
    trace = []
    try:
        if cancel_check is not None:
            cancel_check()
        if config.strategy == "semantic":
            # Budget verificato sull'intero corpus PRIMA della prima richiesta a pagamento.
            prepare_semantics(
                documents,
                config,
                counter,
                store,
                actual_embedder,
                audit=audit,
                budget=budget,
                check_cancelled=cancel_check,
            )

        def chunk_handler(inputs, params):
            chunks = []
            for doc in inputs["text"]:
                if cancel_check is not None:
                    cancel_check()
                chunks.extend(
                    chunk_document(
                        doc,
                        config,
                        counter,
                        store=store,
                        embedder=actual_embedder,
                        audit=audit,
                        budget=budget,
                    )
                )
            if config.contextual_mode != "none":
                chunks = contextualize_chunks(
                    inputs["text"],
                    chunks,
                    config,
                    store,
                    audit=audit,
                    budget=budget,
                    generator=generator,
                    check_cancelled=cancel_check,
                    on_progress=on_progress,
                )
            return {"chunks": chunks}

        graph = default_graphs(config, RetrievalConfig())[0]

        def index_handler(inputs, params):
            return {
                "index": make_snapshot(
                    documents,
                    inputs["chunks"],
                    config,
                    counter,
                    store,
                    graph,
                    audit,
                    actual_embedder,
                    persist=not preview,
                )
            }

        outputs = execute_graph(
            graph,
            {
                "documents": lambda inputs, params: {"documents": documents},
                "parse": lambda inputs, params: {"text": inputs["documents"]},
                "chunk": chunk_handler,
                "index": index_handler,
            },
            store,
            trace,
        )
        terminal = next(n.id for n in graph.nodes if n.type == "index")
        result = outputs[terminal]["index"]
        audit.update(status="completed", index_id=result.id, chunks=len(result.chunks))
        if not preview:
            report = {
                "ingestion_graph": graph.model_dump(mode="json"),
                "trace": trace,
                "index_id": result.id,
                "source_index_id": index.id,
                "parse_mode": "reuse_canonical_documents",
                "chunking_job_id": job_id,
            }
            write_json(store.root / "ingestions" / f"{result.id}.json", report)
        return result, audit
    except ExecutionCancelledError as error:
        audit.update(status="cancelled", error=str(error))
        raise
    except Exception as error:
        audit.update(status="failed", error=str(error))
        raise
    finally:
        audit["trace"] = trace
        audit["duration_ms"] = (time.perf_counter() - started) * 1000
        audit["cost_reported_usd"] = (
            sum(c["cost"] for c in audit["calls"])
            if all(c.get("cost") is not None for c in audit["calls"])
            else None
        )
        write_json(path, audit)


def preview_payload(index, audit, counter=None):
    docs = {d.id: d for d in index.documents}
    parents = {}
    for chunk in index.chunks:
        if chunk.parent_id and chunk.context_source:
            if chunk.parent_id not in parents:
                source = chunk.context_source
                value = docs[source.document_id].text[source.start : source.end]
                parents[chunk.parent_id] = {
                    "id": chunk.parent_id,
                    "source": source.model_dump(),
                    "text": value,
                    "token_count": counter.count(value) if counter else None,
                    "page": chunk.page,
                    "section": chunk.section,
                    "child_ids": [],
                }
            parents[chunk.parent_id]["child_ids"].append(chunk.id)
    return {
        "job_id": audit["job_id"],
        "source_index_id": audit["source_index_id"],
        "document_name": index.documents[0].name if len(index.documents) == 1 else None,
        "config": index.chunk_config.model_dump(mode="json"),
        "chunks_count": len(index.chunks),
        "total_tokens": sum(c.token_count for c in index.chunks),
        "calls": len(audit["calls"]),
        "cost_reported_usd": audit["cost_reported_usd"],
        "duration_ms": audit["duration_ms"],
        "semantic_evidence": audit["evidence"],
        "parents": list(parents.values()),
        "chunks": [
            {
                **c.model_dump(mode="json"),
                "context_text": docs[c.source.document_id].text[c.context_source.start : c.context_source.end]
                if c.context_source
                else None,
            }
            for c in index.chunks
        ],
    }
