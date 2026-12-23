import json
from uuid import uuid4

import numpy as np
import pytest
from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.embeddings import EmbeddingConfig
from raglab.graph_studio import execution_plan, template_graph
from raglab.knowledge.building import Cancelled, build_knowledge, build_plan
from raglab.knowledge.models import (
    BuildConfig,
    GraphRetrievalConfig,
    KnowledgeEdge,
    KnowledgeGraph,
    KnowledgeNode,
)
from raglab.knowledge.retrieval import graph_retrieve
from raglab.knowledge.traversal import adjacency, find_paths, traverse
from raglab.knowledge.vectors import prepare_vectors, vector_plan
from raglab.models import ChunkConfig, RetrievalConfig, digest
from raglab.service import ingest, query


class ExtractionModel:
    def __init__(self, invalid_quote=False, cancel=None):
        self.calls, self.invalid_quote, self.cancel = [], invalid_quote, cancel

    def complete_json(self, system, payload):
        self.calls.append((system, payload))
        if "passage" in payload:
            text = payload["passage"]
            names = [
                name
                for name in ("FastAPI", "HTTPException", "BackgroundTasks", "status_code", "add_task")
                if name in text
            ]
            entities = [
                {
                    "name": name,
                    "type": "API",
                    "quote": "invented evidence" if self.invalid_quote else text,
                    "description": "UNVERIFIED description used only for search",
                }
                for name in names
            ]
            relations = [
                {"source": a, "target": b, "type": "USES", "quote": text, "confidence": 0.9}
                for a, b in zip(names, names[1:], strict=False)
            ]
            raw = {"entities": entities, "relations": relations}
        else:
            raw = {"summary": "Main API concepts.", "chunk_ids": [p["chunk_id"] for p in payload["passages"]]}
        if self.cancel:
            self.cancel()
        return json.dumps(raw), {"llm_requests_attempted": 1, "cost": 0.0001, "usage": {"total_tokens": 20}}


class Vectors:
    def __init__(self):
        self.config = EmbeddingConfig(dimensions=2)
        self.calls = []

    def embed(self, texts):
        self.calls.append(texts)
        matrix = np.array(
            [[1, 0.1] if "HTTPException" in text else [0.1, 1] for text in texts], dtype=np.float32
        )
        matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
        return matrix, {
            "requests_attempted": 1,
            "cost": 0.00001,
            "usage": {"prompt_tokens": 10, "total_tokens": 10},
        }


@pytest.fixture
def knowledge_lab(tmp_path, lab):
    _, store, counter, _ = lab
    path = tmp_path / "knowledge.md"
    path.write_text(
        "# APIs\n\nFastAPI uses HTTPException to handle errors. "
        "HTTPException accepts status_code and detail. "
        "FastAPI supports BackgroundTasks after the response. "
        "BackgroundTasks uses add_task to schedule work. Café 🧭.\n",
        encoding="utf-8",
    )
    index = ingest(path, store, counter, ChunkConfig(max_tokens=64, overlap=4))
    return index, store, counter


def build(index, store, config, **kwargs):
    identifier = uuid4().hex
    store.save_knowledge_job({"job_id": identifier, "status": "pending"})
    return build_knowledge(index, config, store, job_id=identifier, **kwargs)


@pytest.mark.parametrize("method", ["structure", "cooccurrence", "llm_open", "llm_schema"])
def test_build_methods_keep_real_sources_and_immutable_versions(knowledge_lab, method):
    index, store, _ = knowledge_lab
    model = ExtractionModel()
    config = BuildConfig(method=method, entity_types=("API",), relation_types=("USES",))
    graph, report = build(index, store, config, generator=model)
    assert graph.nodes and graph.edges and graph.communities
    assert report["status"] == "completed"
    assert store.load_knowledge_graph(index_id=index.id).id == graph.id
    docs = {d.id: d for d in index.documents}
    for item in [*graph.nodes, *graph.edges]:
        assert item.evidence
        for evidence in item.evidence:
            assert (
                docs[evidence.source.document_id].text[evidence.source.start : evidence.source.end]
                == evidence.quote
            )
            assert evidence.chunk_id in graph.chunk_ids
    repeated, audit = build(index, store, config, generator=model)
    assert repeated.id == graph.id
    assert audit["ledger"]["requests_attempted"] == 0
    assert len(model.calls) == (len(index.chunks) if method.startswith("llm") else 0)
    assert (
        all(e.kind in {"CONTAINS", "MENTIONS", "CO_OCCURS"} for e in graph.edges)
        if method == "cooccurrence"
        else True
    )


@pytest.mark.parametrize("method", ["components", "louvain", "label_propagation"])
def test_community_algorithms_cover_the_nodes_they_cluster(knowledge_lab, method):
    index, store, _ = knowledge_lab
    graph, _ = build(index, store, BuildConfig(community_method=method, community_levels=3))
    entities = {n.id for n in graph.nodes if n.kind == "entity"}
    members = {key for c in graph.communities if c.level == 0 for key in c.node_ids}
    assert members == entities
    assert all(set(c.chunk_ids) <= set(graph.chunk_ids) for c in graph.communities)


def test_literal_grounding_schema_rejections_and_cost_are_visible(knowledge_lab):
    index, store, _ = knowledge_lab
    model = ExtractionModel(invalid_quote=True)
    graph, report = build(
        index,
        store,
        BuildConfig(method="llm_schema", entity_types=("API",), relation_types=("USES",)),
        generator=model,
    )
    assert not any(n.kind == "entity" for n in graph.nodes)
    assert report["rejected_rows"] > 0 and report["ledger"]["cost_reported_usd"] == 0.0001
    assert not any(e.kind == "USES" for e in graph.edges)


def test_llm_preflight_and_cancellation_preserve_previous_graph_and_cache(knowledge_lab):
    index, store, _ = knowledge_lab
    original, _ = build(index, store, BuildConfig(method="structure"))
    model = ExtractionModel()
    config = BuildConfig(method="llm_open", gleaning_passes=1)
    assert not build_plan(index, config, store, 1, 200000, model)["within_budget"]
    with pytest.raises(ValueError, match="budget"):
        build(index, store, config, max_calls=1, generator=model)
    assert not model.calls and store.load_knowledge_graph(index_id=index.id).id == original.id
    identifier = uuid4().hex
    store.save_knowledge_job({"job_id": identifier, "status": "pending"})
    model = ExtractionModel(cancel=lambda: store.cancel_knowledge_job(identifier))
    with pytest.raises(Cancelled):
        build_knowledge(index, BuildConfig(method="llm_open"), store, job_id=identifier, generator=model)
    assert store.load_knowledge_job(identifier)["ledger"]["cost_reported_usd"] == 0.0001
    assert store.load_knowledge_job(identifier)["status"] == "cancelled"
    assert store.load_knowledge_graph(index_id=index.id).id == original.id
    graph, retry = build(index, store, BuildConfig(method="llm_open"), generator=ExtractionModel())
    assert graph.nodes and retry["ledger"]["requests_attempted"] == 0


def test_limits_do_not_publish_an_incomplete_graph(knowledge_lab):
    index, store, _ = knowledge_lab
    original, _ = build(index, store, BuildConfig(method="structure"))
    with pytest.raises(ValueError, match="Edge limit"):
        build(index, store, BuildConfig(cooccurrence_window="chunk", max_edges=10))
    assert store.load_knowledge_graph(index_id=index.id).id == original.id


def test_cache_survives_changes_to_scope_and_community_settings(knowledge_lab):
    index, store, _ = knowledge_lab
    model = ExtractionModel()
    graph, _ = build(index, store, BuildConfig(method="llm_open"), generator=model)
    again, report = build(
        index,
        store,
        BuildConfig(
            method="llm_open", document_names=(index.documents[0].name,), community_method="components"
        ),
        generator=model,
    )
    assert graph.id != again.id and report["ledger"]["requests_attempted"] == 0
    assert len(model.calls) == 1


def test_invalid_json_shape_is_not_cached_and_retry_can_recover(knowledge_lab):
    index, store, _ = knowledge_lab

    class Malformed(ExtractionModel):
        def complete_json(self, system, payload):
            _, diagnostics = super().complete_json(system, payload)
            return '{"entities": {}}', diagnostics

    config = BuildConfig(method="llm_open")
    with pytest.raises(ValueError, match="entities and relations"):
        build(index, store, config, generator=Malformed())
    assert build_plan(index, config, store)["missing_extractions"] == 1
    graph, report = build(index, store, config, generator=ExtractionModel())
    assert graph.nodes and report["ledger"]["requests_attempted"] == 1


def test_community_summaries_are_explicit_cached_and_keep_original_sources(knowledge_lab):
    index, store, _ = knowledge_lab
    config = BuildConfig(method="llm_schema", summary_mode="llm", max_summary_calls=1)
    model = ExtractionModel()
    first, report = build(index, store, config, generator=model)
    assert len(model.calls) == 2
    assert report["ledger"]["requests_attempted"] == 2
    assert report["plan"]["token_upper_bound_estimate"] >= report["ledger"]["token_upper_bound_estimate"]
    assert sum(c.summary_kind == "llm" for c in first.communities) == 1
    again, report = build(index, store, config, generator=model)
    assert again.id == first.id and report["ledger"]["requests_attempted"] == 0
    hits, _ = graph_retrieve(index, store, "FastAPI", GraphRetrievalConfig(search_mode="community"))
    assert hits and all(hit.chunk in index.chunks for hit in hits)


def synthetic_graph(index):
    chunk_ids = (index.chunks[0].id,)
    names = "ABCDE"
    ids = {name: digest(name) for name in names}
    nodes = tuple(
        KnowledgeNode(id=ids[name], label=name, kind="entity", entity_type="API", chunk_ids=chunk_ids)
        for name in names
    )
    edges = tuple(
        KnowledgeEdge(
            id=digest([a, b]), source=ids[a], target=ids[b], kind="USES", weight=weight, chunk_ids=chunk_ids
        )
        for a, b, weight in [("A", "B", 99), ("A", "C", 1), ("B", "D", 99), ("C", "E", 1), ("C", "A", 1)]
    )
    return KnowledgeGraph(
        id=digest("synthetic"),
        index_id=index.id,
        collection_id=index.collection_id,
        config=BuildConfig(),
        document_ids=(index.documents[0].id,),
        chunk_ids=chunk_ids,
        nodes=nodes,
        edges=edges,
        communities=(),
    ), ids


@pytest.mark.parametrize("algorithm", ["bfs", "dfs", "weighted", "pagerank"])
def test_traversal_strategies_cycles_direction_and_limits(knowledge_lab, algorithm):
    index, _, _ = knowledge_lab
    graph, ids = synthetic_graph(index)
    config = GraphRetrievalConfig(
        traversal=algorithm,
        direction="out",
        max_hops=2,
        hub_penalty=0,
        pagerank_iterations=300,
        pagerank_tolerance=1e-8,
    )
    nodes, neighbors = adjacency(graph, config, set(graph.chunk_ids))
    scores, trace = traverse(nodes, neighbors, [(ids["A"], 1)], config)
    reverse = {value: key for key, value in ids.items()}
    order = [reverse[key] for key in trace["visited_node_ids"]]
    assert len(order) == len(set(order)) == 5
    assert order[:3] == (["A", "B", "C"] if algorithm in {"bfs", "pagerank"} else ["A", "B", "D"])
    assert all(key in nodes for path in trace["paths"] for key in path)
    if algorithm == "pagerank":
        assert trace["pagerank"]["converged"]
        assert sum(scores.values()) == pytest.approx(1)
    limited = config.model_copy(update={"max_visited_nodes": 2, "max_visited_edges": 1})
    _, trace = traverse(nodes, neighbors, [(ids["A"], 1)], limited)
    assert len(trace["visited_node_ids"]) <= 2 and trace["examined_edges"] <= 1 and trace["truncated"]
    incoming = config.model_copy(update={"direction": "in", "max_hops": 1})
    nodes, neighbors = adjacency(graph, incoming, set(graph.chunk_ids))
    _, trace = traverse(nodes, neighbors, [(ids["A"], 1)], incoming)
    assert ids["C"] in trace["visited_node_ids"] and ids["B"] not in trace["visited_node_ids"]


def test_shortest_paths_and_relation_filters(knowledge_lab):
    index, _, _ = knowledge_lab
    graph, ids = synthetic_graph(index)
    config = GraphRetrievalConfig(
        search_mode="paths", path_source=ids["A"], path_target=ids["D"], direction="out", max_hops=3
    )
    nodes, neighbors = adjacency(graph, config, set(graph.chunk_ids))
    _, result = find_paths(nodes, neighbors, [], config)
    assert result["paths"][0] == [ids["A"], ids["B"], ids["D"]]
    filtered = config.model_copy(update={"relation_types": ("NO_MATCH",)})
    nodes, neighbors = adjacency(graph, filtered, set(graph.chunk_ids))
    _, result = find_paths(nodes, neighbors, [], filtered)
    assert result["paths"] == []


@pytest.mark.parametrize("mode", ["local", "community", "hybrid", "paths"])
def test_graph_retrieval_returns_original_chunks_and_graph_trace(knowledge_lab, mode):
    index, store, _ = knowledge_lab
    graph, _ = build(index, store, BuildConfig())
    config = GraphRetrievalConfig(knowledge_graph_id=graph.id, search_mode=mode, max_hops=4)
    hits, metadata = graph_retrieve(index, store, "FastAPI HTTPException", config)
    assert hits and metadata["knowledge_graph_id"] == graph.id
    assert metadata["graph"]["visited_node_ids"]
    assert all(hit.chunk in index.chunks for hit in hits)
    assert all(hit.chunk.id in graph.chunk_ids for hit in hits)


def test_dense_graph_vectors_are_explicit_cached_and_separate_from_chunk_vectors(knowledge_lab):
    index, store, counter = knowledge_lab
    graph, _ = build(index, store, BuildConfig())
    vectors = Vectors()
    pipeline = template_graph(index.chunk_config, "graphrag")
    pipeline = pipeline.model_copy(
        update={
            "nodes": tuple(
                n.model_copy(update={"parameters": {"knowledge_graph_id": graph.id, "seed_mode": "dense"}})
                if n.type == "graph_retrieve"
                else n
                for n in pipeline.nodes
            )
        }
    )
    assert not execution_plan(pipeline, index, store, vectors.config, generate=False)["can_run"]
    planned = vector_plan(graph, store, vectors.config)
    assert planned["calls"] > 0 and not vectors.calls
    prepared = prepare_vectors(graph, store, vectors)
    assert prepared["knowledge_graph_id"] == graph.id
    assert store.load_vector_index(index.id, vectors.config.semantic_hash()) is None
    assert execution_plan(pipeline, index, store, vectors.config, generate=False)["can_run"]
    first = query("HTTPException", index, store, counter, RetrievalConfig(), graph=pipeline, embedder=vectors)
    second = query(
        "HTTPException", index, store, counter, RetrievalConfig(), graph=pipeline, embedder=vectors
    )
    assert first["status"] == second["status"] == "retrieval_only"
    assert first["pipeline"]["requests_attempted"] == 1 and second["pipeline"]["requests_attempted"] == 0


def test_api_build_versions_canvas_query_sources_and_cancel(knowledge_lab):
    index, store, counter = knowledge_lab
    client = TestClient(create_app(store.root, counter=counter))
    body = {"index_id": index.id, "config": BuildConfig().model_dump(mode="json")}
    plan = client.post("/api/knowledge/plan", json=body).json()
    assert plan["within_budget"] and plan["max_api_calls_estimate"] == 0
    created = client.post("/api/knowledge/jobs", json=body).json()
    built = client.post(f"/api/knowledge/jobs/{created['job_id']}/run", json={})
    assert built.status_code == 200, built.text
    identifier = built.json()["graph"]["id"]
    view = client.get(f"/api/knowledge/{identifier}").json()
    assert view["nodes"] and view["edges"]
    assert client.get("/api/knowledge", params={"index_id": index.id}).json()["active_id"] == identifier
    template = client.get("/api/graphs/template/graphrag").json()
    result = client.post(
        "/api/query", json={"graph": template, "question": "HTTPException", "generate": False}
    ).json()
    assert result["status"] == "retrieval_only", result.get("error")
    assert result["retrieval"]["mode"] == "graph" and result["pipeline"]["requests_attempted"] == 0
    assert (
        client.get(f"/api/knowledge/{identifier}/source/{result['retrieved'][0]['chunk']['id']}").status_code
        == 200
    )
    cancelled = client.post("/api/knowledge/jobs", json=body).json()["job_id"]
    client.post(f"/api/knowledge/jobs/{cancelled}/cancel", json={})
    assert client.get(f"/api/knowledge/jobs/{cancelled}").json()["status"] == "cancelled"
    assert client.post(f"/api/knowledge/jobs/{cancelled}/run", json={}).status_code == 409
    assert client.get(f"/api/knowledge/{identifier}/export").json()["id"] == identifier
    evidence = next(node["evidence"][0] for node in view["nodes"] if node["evidence"])
    quoted = client.get(
        f"/api/knowledge/{identifier}/source/{evidence['chunk_id']}",
        params={"start": evidence["source"]["start"], "end": evidence["source"]["end"]},
    ).json()
    start, end = quoted["citation"]["source"]["start"], quoted["citation"]["source"]["end"]
    assert quoted["text"][start:end] == evidence["quote"]
    assert (
        client.get(
            f"/api/knowledge/{identifier}/source/{evidence['chunk_id']}",
            params={"start": -1, "end": end},
        ).status_code
        == 422
    )
    focus = view["nodes"][-1]["id"]
    focused = client.get(f"/api/knowledge/{identifier}", params={"limit": 10, "focus": focus}).json()
    assert focused["nodes"][0]["id"] == focus
    cells = [(point["x"], point["y"]) for point in focused["positions"].values()]
    assert len(set(cells)) == len(cells)
    assert result["metrics"]["retrieval_ms"] is not None
