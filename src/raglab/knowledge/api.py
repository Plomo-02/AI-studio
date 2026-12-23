from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import uuid4

import networkx as nx
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from raglab.embeddings import OpenRouterEmbedder, resolve_embedding_config
from raglab.i18n import tr
from raglab.jobs import JobCancelledResult, JobError, JobManager, respond
from raglab.knowledge.building import Cancelled, build_knowledge, build_plan
from raglab.knowledge.models import BuildConfig, GraphRetrievalConfig
from raglab.knowledge.vectors import prepare_vectors, vector_plan
from raglab.storage import ResourceConflictError, ResourceNotFoundError

Identifier = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
JobId = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


def display_positions(network, seed):
    positions = nx.spring_layout(network, seed=seed, iterations=40, scale=500)
    occupied, result = set(), {}
    for key, point in positions.items():
        x, y = float(point[0]) * 1.6 + 900, float(point[1]) * 0.9 + 550
        column, row = round(x / 180), round(y / 95)
        radius = 0
        while True:
            cells = [
                (column + dx, row + dy)
                for dx in range(-radius, radius + 1)
                for dy in range(-radius, radius + 1)
                if max(abs(dx), abs(dy)) == radius and (column + dx, row + dy) not in occupied
            ]
            if cells:
                cell = min(cells, key=lambda c: ((c[0] * 180 - x) ** 2 + (c[1] * 95 - y) ** 2, c))
                occupied.add(cell)
                result[key] = {"x": cell[0] * 180, "y": cell[1] * 95}
                break
            radius += 1
    return result


class BuildRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    index_id: Identifier
    config: BuildConfig
    max_api_calls: int = Field(default=50, ge=1, le=500)
    max_estimated_tokens: int = Field(default=200000, ge=1000, le=5000000)
    max_seconds: int = Field(default=300, ge=30, le=900)


class VectorRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    max_api_calls: int = Field(default=50, ge=1, le=500)
    max_estimated_tokens: int = Field(default=500000, ge=1000, le=5000000)
    max_seconds: int = Field(default=300, ge=30, le=900)


def summary(graph, store, config):
    return {
        "id": graph.id,
        "index_id": graph.index_id,
        "method": graph.config.method,
        "nodes": len(graph.nodes),
        "edges": len(graph.edges),
        "communities": len(graph.communities),
        "entity_nodes": sum(n.kind == "entity" for n in graph.nodes),
        "chunks": len(graph.chunk_ids),
        "documents": len(graph.document_ids),
        "levels": sorted({c.level for c in graph.communities}),
        "relation_types": sorted({e.kind for e in graph.edges}),
        "entity_types": sorted({n.entity_type for n in graph.nodes if n.kind == "entity"}),
        "config": graph.config.model_dump(mode="json"),
        "vector_ready": store.load_vector_index(graph.id, config.semantic_hash()) is not None,
    }


def install(app, store, locks, current_index, *, embedder=None, generator=None, jobs=None):
    jobs = jobs or JobManager(store)
    boot_id = jobs.boot_id

    def embedding_config():
        return embedder.config if embedder else resolve_embedding_config(store)

    def knowledge(identifier):
        try:
            return store.load_knowledge_graph(identifier)
        except ValueError as error:
            raise HTTPException(404, str(error)) from None

    def job(identifier):
        try:
            return store.load_knowledge_job(identifier)
        except ValueError as error:
            raise HTTPException(404, str(error)) from None

    with store.connection() as db:
        interrupted = db.execute("SELECT id FROM knowledge_jobs WHERE status='running'").fetchall()
    for (identifier,) in interrupted:
        try:
            report = store.load_knowledge_job(identifier)
        except (OSError, ValueError):
            with store.connection() as db:
                db.execute("UPDATE knowledge_jobs SET status='interrupted' WHERE id=?", (identifier,))
            continue
        if report.get("owner_boot_id") != boot_id:
            report.update(
                status="interrupted",
                error="Processo riavviato; cache conservata, nessuna ripetizione automatica",
            )
            store.save_knowledge_job(report)

    @app.get("/api/knowledge/catalog")
    def catalog(locale: Literal["en", "it"] | None = None):
        from raglab.knowledge.agent import GraphAgentConfig

        return {
            "agent_defaults": GraphAgentConfig().model_dump(mode="json"),
            "build_defaults": BuildConfig().model_dump(mode="json"),
            "query_defaults": GraphRetrievalConfig().model_dump(mode="json"),
            "methods": [
                {
                    "id": "structure",
                    "label": tr("Struttura documento", "Document structure", locale),
                    "description": tr(
                        "Documenti, sezioni e chunk collegati da CONTAINS.",
                        "Documents, sections, and chunks linked by CONTAINS.",
                        locale,
                    ),
                    "paid": False,
                },
                {
                    "id": "cooccurrence",
                    "label": tr("Co-occorrenze", "Co-occurrences", locale),
                    "description": tr(
                        "Termini nella stessa frase o chunk; collegamenti non semantici.",
                        "Terms in the same sentence or chunk; non-semantic links.",
                        locale,
                    ),
                    "paid": False,
                },
                {
                    "id": "llm_open",
                    "label": tr("Estrazione LLM libera", "Open LLM extraction", locale),
                    "description": tr(
                        "Entità e relazioni ancorate a citazioni letterali.",
                        "Entities and relationships anchored to verbatim quotes.",
                        locale,
                    ),
                    "paid": True,
                },
                {
                    "id": "llm_schema",
                    "label": tr("Estrazione LLM con schema", "Schema-guided LLM extraction", locale),
                    "description": tr(
                        "Accetta solo i tipi di entità e relazione configurati.",
                        "Accepts only configured entity and relationship types.",
                        locale,
                    ),
                    "paid": True,
                },
            ],
        }

    @app.get("/api/knowledge")
    def versions(index_id: Identifier | None = None):
        index = current_index(index_id)
        try:
            active_id = store.load_knowledge_graph(index_id=index.id).id
        except ValueError:
            active_id = None
        return {
            "active_id": active_id,
            "index_id": index.id,
            "versions": store.list_knowledge_graphs(index.id),
        }

    @app.post("/api/knowledge/plan")
    def plan(body: BuildRequest):
        try:
            return build_plan(
                current_index(body.index_id),
                body.config,
                store,
                body.max_api_calls,
                body.max_estimated_tokens,
                generator,
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/api/knowledge/jobs")
    def create_job(body: BuildRequest):
        planned = plan(body)
        report = {
            "job_id": uuid4().hex,
            "status": "pending",
            "phase": "pending",
            "created_at": datetime.now(UTC).isoformat(),
            "request": body.model_dump(mode="json"),
            "plan": planned,
            "processed_chunks": 0,
            "ledger": {"requests_attempted": 0, "cost_reported_usd": 0, "calls": []},
        }
        store.save_knowledge_job(report)
        return report

    @app.get("/api/knowledge/jobs/{job_id}")
    def job_progress(job_id: JobId):
        return job(job_id)

    @app.post("/api/knowledge/jobs/{job_id}/cancel")
    def cancel(job_id: JobId):
        report = job(job_id)
        store.cancel_knowledge_job(job_id)
        jobs.mark_cancelled(job_id)
        if report["status"] == "pending":
            report.update(
                status="cancelled",
                error=tr("Preparazione annullata prima dell'avvio", "Build cancelled before starting"),
            )
            store.save_knowledge_job(report)
        return {"cancel_requested": True}

    @app.post("/api/knowledge/jobs/{job_id}/run")
    def run_job(job_id: JobId, background: bool = False):
        report = job(job_id)
        if report["status"] != "pending":
            raise HTTPException(
                409,
                tr("Preparazione già avviata o conclusa", "Build already started or finished"),
            )
        body = BuildRequest.model_validate(report["request"])

        def work(ctx):
            try:
                graph, built_report = build_knowledge(
                    current_index(body.index_id),
                    body.config,
                    store,
                    job_id=job_id,
                    max_calls=body.max_api_calls,
                    max_tokens=body.max_estimated_tokens,
                    max_seconds=body.max_seconds,
                    generator=generator,
                    owner_boot_id=boot_id,
                    on_progress=lambda r: ctx.update_progress(
                        phase=r.get("phase"),
                        processed_chunks=r.get("processed_chunks", 0),
                        nodes=r.get("nodes", 0),
                        edges=r.get("edges", 0),
                    ),
                )
                return {"graph": summary(graph, store, embedding_config()), "job": built_report}
            except Cancelled as error:
                raise JobCancelledResult(str(error), result={"graph": None, "job": job(job_id)}) from None
            except ValueError as error:
                raise JobError(str(error), 422) from None

        handle = jobs.submit(
            "knowledge_build",
            work,
            job_id=job_id,
            locks=locks,
            lock_keys=("knowledge_build",),
            busy_message=tr("Un build GraphRAG è già in corso", "A GraphRAG build is already running"),
            initial_progress={"phase": "queued", "processed_chunks": 0},
            on_cancel=lambda: store.cancel_knowledge_job(job_id),
        )
        return respond(handle, background=background, default_error_status=422)

    @app.post("/api/knowledge/{graph_id}/activate")
    def activate(graph_id: Identifier):
        with locks.hold(
            "knowledge_activate",
            tr("Un'operazione sul grafo GraphRAG è già in corso", "A GraphRAG operation is already running"),
        ):
            store.activate_knowledge_graph(knowledge(graph_id).id)
            return {"active_id": graph_id}

    @app.delete("/api/knowledge/{graph_id}")
    def remove(graph_id: Identifier):
        with locks.hold(
            ["knowledge_activate", "knowledge_build", f"knowledge_vectors:{graph_id}"],
            tr("Un'operazione sul grafo GraphRAG è già in corso", "A GraphRAG operation is already running"),
        ):
            try:
                store.delete_knowledge_graph(graph_id)
                return {"deleted": True}
            except ResourceNotFoundError as error:
                raise HTTPException(404, str(error)) from None
            except ResourceConflictError as error:
                raise HTTPException(409, str(error)) from None

    @app.get("/api/knowledge/{graph_id}")
    def view(
        graph_id: Identifier,
        limit: Annotated[int, Field(ge=10, le=200)] = 100,
        focus: Annotated[str, Field(max_length=33000)] = "",
    ):
        graph = knowledge(graph_id)
        priority = {key: i for i, key in enumerate(dict.fromkeys(focus.split(",")))}
        degree = {}
        for edge in graph.edges:
            for identifier in (edge.source, edge.target):
                degree[identifier] = degree.get(identifier, 0) + 1
        selected = sorted(
            graph.nodes,
            key=lambda node: (priority.get(node.id, 10000), -degree.get(node.id, 0), node.id),
        )[:limit]
        ids = {n.id for n in selected}
        edges = [e for e in graph.edges if e.source in ids and e.target in ids][:800]
        network = nx.Graph()
        network.add_nodes_from(sorted(ids))
        network.add_weighted_edges_from((e.source, e.target, e.weight) for e in edges)
        positions = display_positions(network, graph.config.random_seed)
        return {
            "summary": summary(graph, store, embedding_config()),
            "nodes": [n.model_dump(mode="json") for n in selected],
            "edges": [e.model_dump(mode="json") for e in edges],
            "communities": [c.model_dump(mode="json") for c in graph.communities],
            "display_truncated": len(selected) < len(graph.nodes) or len(edges) < len(graph.edges),
            "positions": positions,
        }

    @app.get("/api/knowledge/{graph_id}/find")
    def find_nodes(graph_id: Identifier, text: str = ""):
        graph = knowledge(graph_id)
        selected = [n for n in graph.nodes if text.casefold() in n.label.casefold()]
        selected.sort(key=lambda n: (n.kind != "entity", -n.mentions, n.label, n.id))
        return [
            {"id": n.id, "label": n.label, "kind": n.kind, "entity_type": n.entity_type}
            for n in selected[:100]
        ]

    @app.get("/api/knowledge/{graph_id}/nodes/{node_id}")
    def node(graph_id: Identifier, node_id: Identifier):
        graph = knowledge(graph_id)
        result = next((n for n in graph.nodes if n.id == node_id), None)
        if result is None:
            raise HTTPException(404, tr("Nodo non presente nel grafo", "Node not found in graph"))
        return {
            "node": result.model_dump(mode="json"),
            "labels": {n.id: n.label for n in graph.nodes},
            "edges": [e.model_dump(mode="json") for e in graph.edges if node_id in {e.source, e.target}][
                :100
            ],
        }

    @app.get("/api/knowledge/{graph_id}/source/{chunk_id}")
    def source(graph_id: Identifier, chunk_id: Identifier, start: int | None = None, end: int | None = None):
        graph = knowledge(graph_id)
        if chunk_id not in graph.chunk_ids:
            raise HTTPException(404, tr("Chunk non presente nel grafo", "Chunk not found in graph"))
        index = current_index(graph.index_id)
        chunk = next((c for c in index.chunks if c.id == chunk_id), None)
        if chunk is None:
            raise HTTPException(
                404,
                tr("Chunk non presente nell'indice del grafo", "Chunk not found in graph index"),
            )
        source = chunk.source
        if start is not None or end is not None:
            if start is None or end is None or not source.start <= start < end <= source.end:
                raise HTTPException(
                    422,
                    tr("Intervallo fuori dal chunk fonte", "Span outside the source chunk"),
                )
            source = source.model_copy(update={"start": start, "end": end})
        doc = next((d for d in index.documents if d.id == chunk.source.document_id), None)
        if doc is None:
            raise HTTPException(
                404,
                tr(
                    "Documento sorgente non presente nell'indice del grafo",
                    "Source document not found in graph index",
                ),
            )
        return {
            "text": doc.text,
            "name": doc.name,
            "metadata": doc.metadata,
            "citation": {
                "label": "GraphRAG",
                "chunk_id": chunk.id,
                "source": source.model_dump(),
                "name": doc.name,
                "page": chunk.page,
                "section": chunk.section,
            },
        }

    @app.get("/api/knowledge/{graph_id}/export")
    def export(graph_id: Identifier):
        return JSONResponse(
            knowledge(graph_id).model_dump(mode="json"),
            headers={"Content-Disposition": f'attachment; filename="knowledge-{graph_id[:12]}.json"'},
        )

    @app.post("/api/knowledge/{graph_id}/vectors/plan")
    def embedding_plan(graph_id: Identifier, body: VectorRequest):
        try:
            result = vector_plan(
                knowledge(graph_id), store, embedding_config(), body.max_api_calls, body.max_estimated_tokens
            )
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        return {key: value for key, value in result.items() if key != "batches"}

    @app.post("/api/knowledge/{graph_id}/vectors")
    def embedding_prepare(graph_id: Identifier, body: VectorRequest, background: bool = False):
        graph = knowledge(graph_id)

        def work(ctx):
            try:
                result = prepare_vectors(
                    graph,
                    store,
                    embedder or OpenRouterEmbedder(store=store),
                    max_calls=body.max_api_calls,
                    max_tokens=body.max_estimated_tokens,
                    max_seconds=body.max_seconds,
                    cancel_check=ctx.check_cancelled,
                    on_progress=lambda done, total: ctx.update_progress(
                        phase="embedding", completed=done, total=total
                    ),
                )
                return {
                    **{key: result[key] for key in ("id", "knowledge_graph_id", "dimensions", "reused")},
                    "job_id": result.get("job_id"),
                    "ledger": result.get("ledger", {"requests_attempted": 0, "cost_reported_usd": 0}),
                }
            except ValueError as error:
                raise JobError(str(error), 422) from None

        handle = jobs.submit(
            "knowledge_vectors",
            work,
            locks=locks,
            lock_keys=(f"knowledge_vectors:{graph_id}",),
            busy_message=tr(
                "Preparazione vettori GraphRAG già in corso",
                "GraphRAG vector preparation is already running",
            ),
            initial_progress={"phase": "embedding"},
        )
        return respond(handle, background=background, default_error_status=422)
