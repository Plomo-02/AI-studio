import json
from uuid import uuid4

import numpy as np
import pytest
from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.embeddings import EmbeddingConfig
from raglab.generation import GenerationError
from raglab.graph_studio import execution_plan, template_graph
from raglab.graphs import Edge
from raglab.knowledge.agent import GraphAgentConfig, capabilities, graph_catalog
from raglab.knowledge.building import build_knowledge
from raglab.knowledge.models import BuildConfig, GraphRetrievalConfig
from raglab.knowledge.vectors import prepare_vectors
from raglab.models import ChunkConfig, RetrievalConfig
from raglab.service import ingest, query


class DecisionModel:
    def __init__(self, parameters=None, invalid=False):
        self.calls, self.parameters, self.invalid = [], parameters, invalid

    def complete_json(self, system, payload):
        self.calls.append((system, payload))
        mode = "community" if "topics" in payload["question"] else "local"
        parameters = {
            "search_mode": mode,
            "seed_mode": "lexical",
            "traversal": "pagerank",
            "top_k": 3,
            "community_level": 0,
            **(self.parameters or {}),
        }
        if parameters["search_mode"] == "paths":
            nodes = payload["catalog"]["nodes"]
            parameters.setdefault("path_source", next(n["id"] for n in nodes if n["label"] == "FastAPI"))
            parameters.setdefault(
                "path_target", next(n["id"] for n in nodes if n["label"] == "HTTPException")
            )
        raw = (
            "invalid json"
            if self.invalid
            else json.dumps(
                {
                    "reason": "Scelgo in base alla domanda e ai collegamenti presenti nel catalogo.",
                    "parameters": parameters,
                }
            )
        )
        return raw, {"llm_requests_attempted": 1, "cost": 0.0001, "usage": {"total_tokens": 20}}


class Vectors:
    config = EmbeddingConfig(dimensions=2)

    def embed(self, texts):
        matrix = np.array([[1, 0.1] for _ in texts], dtype=np.float32)
        matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
        return matrix, {"requests_attempted": 1, "cost": 0.00001, "usage": {"total_tokens": 10}}


@pytest.fixture
def agent_lab(tmp_path, lab):
    _, store, counter, _ = lab
    path = tmp_path / "agents.md"
    path.write_text(
        "# APIs\n\nFastAPI uses HTTPException. HTTPException accepts status_code. "
        "FastAPI supports BackgroundTasks. BackgroundTasks uses add_task.\n",
        encoding="utf-8",
    )
    index = ingest(path, store, counter, ChunkConfig(max_tokens=64, overlap=4))
    job_id = uuid4().hex
    store.save_knowledge_job({"job_id": job_id, "status": "pending"})
    knowledge, _ = build_knowledge(index, BuildConfig(), store, job_id=job_id)
    return index, store, counter, knowledge, Vectors()


def pipeline(index, policy=None, retrieval=None):
    graph = template_graph(index.chunk_config, "agent_graphrag")
    return graph.model_copy(
        update={
            "nodes": tuple(
                n.model_copy(update={"parameters": policy or {}})
                if n.type == "graph_agent"
                else n.model_copy(update={"parameters": retrieval or {}})
                if n.type == "graph_retrieve"
                else n
                for n in graph.nodes
            )
        }
    )


def run(agent_lab, model, *, policy=None, retrieval=None, question="FastAPI HTTPException", **kwargs):
    index, store, counter, _, vectors = agent_lab
    return query(
        question,
        index,
        store,
        counter,
        RetrievalConfig(),
        graph=pipeline(index, policy, retrieval),
        task_generator=model,
        embedder=vectors,
        **kwargs,
    )


def test_question_changes_the_executed_search_and_preserves_sources(agent_lab):
    model = DecisionModel()
    local = run(agent_lab, model)
    broad = run(agent_lab, model, question="What topics cover FastAPI and HTTPException?")
    assert local["status"] == broad["status"] == "retrieval_only"
    assert local["retrieval"]["search_mode"] == "local"
    assert broad["retrieval"]["search_mode"] == "community"
    assert local["retrieval"]["graph"]["algorithm"] == "pagerank"
    assert local["graph_hash"] == broad["graph_hash"]
    assert local["agent_decision"]["status"] == "selected"
    assert local["agent_decision"]["configuration"]["top_k"] == 3
    assert local["pipeline"]["requests_attempted"] == 1
    assert local["pipeline"]["cost_reported_usd"] == 0.0001
    assert all(h["chunk"]["id"] in agent_lab[3].chunk_ids for h in local["retrieved"])
    event = next(e for e in local["trace"] if e["node_type"] == "graph_agent")
    artifact = json.loads(agent_lab[1].read_bytes(event["output_artifact"]))
    assert artifact["plan"]["catalog"] == model.calls[0][1]["catalog"]
    assert artifact["plan"]["configuration"] == local["retrieval"]["configuration"]


@pytest.mark.parametrize(
    "changes",
    [
        {"top_k": 21},
        {"max_hops": 6},
        {"max_hops": True},
        {"filters": {"name": "other.md"}},
        {"knowledge_graph_id": "a" * 64},
        {"seed_mode": "dense"},
        {"chunk_mode": "hybrid"},
        {"search_mode": "community", "community_level": 3},
        {"search_mode": "paths", "path_target": "a" * 64},
    ],
)
def test_unauthorized_unavailable_and_invalid_plans_are_rejected_without_retrieval(agent_lab, changes):
    result = run(agent_lab, DecisionModel(changes))
    assert result["status"] == "failed", result.get("error")
    assert result["agent_decision"]["status"] == "failed"
    assert result["pipeline"]["requests_attempted"] == 1
    assert not result["retrieved"]
    assert all(e["node_type"] != "graph_retrieve" for e in result["trace"])


def test_manual_fallback_is_explicit_and_keeps_cost(agent_lab):
    model = DecisionModel(invalid=True)
    result = run(agent_lab, model, policy={"on_error": "manual"})
    assert result["status"] == "retrieval_only" and result["retrieved"]
    assert result["agent_decision"]["status"] == "manual_fallback"
    assert result["agent_decision"]["error"]
    assert result["retrieval"]["configuration"]["top_k"] == 10
    assert len(model.calls) == 1 and result["pipeline"]["cost_reported_usd"] == 0.0001


def test_paths_use_real_catalog_ids(agent_lab):
    result = run(agent_lab, DecisionModel({"search_mode": "paths", "max_hops": 3}))
    assert result["status"] == "retrieval_only", result.get("error")
    assert result["retrieval"]["graph"]["paths"]
    assert result["retrieval"]["graph"]["source"] == result["agent_decision"]["configuration"]["path_source"]


def test_catalog_is_bounded_and_inherited_limits_are_enforced(agent_lab):
    index, store, _, graph, vectors = agent_lab
    policy = GraphAgentConfig(max_catalog_bytes=1500, max_top_k=3, max_candidates=5, max_hops=1)
    base = GraphRetrievalConfig()
    catalog = graph_catalog("FastAPI", graph, index, policy, base)
    assert len(json.dumps(catalog, ensure_ascii=False).encode("utf-8")) <= 1500
    assert catalog["sample_only"] and catalog["nodes"]
    available = capabilities(graph, index, store, vectors.config, policy, base)
    assert available["seed_modes"] == ["lexical"]
    result = run(agent_lab, DecisionModel(), policy=policy.model_dump(mode="json"))
    assert result["agent_decision"]["configuration"]["max_hops"] == 1


def test_dense_choices_budget_and_policy_are_checked_before_call(agent_lab):
    index, store, _, graph, vectors = agent_lab
    model = DecisionModel({"seed_mode": "dense"})
    blocked = run(agent_lab, model, policy={"allowed_seed_modes": ["dense"]})
    assert blocked["status"] == "blocked_configuration" and not model.calls
    prepare_vectors(graph, store, vectors)
    plan = execution_plan(pipeline(index), index, store, vectors.config, generate=False, max_api_calls=1)
    assert not plan["can_run"] and plan["max_api_calls_estimate"] == 2
    blocked = run(agent_lab, model, max_api_calls=1)
    assert blocked["status"] == "blocked_configuration" and not model.calls
    completed = run(agent_lab, model, max_api_calls=2)
    assert completed["status"] == "retrieval_only", completed.get("error")
    assert completed["pipeline"]["requests_attempted"] == 2


def test_no_matching_sources_skips_the_model(agent_lab):
    model = DecisionModel()
    result = run(agent_lab, model, retrieval={"section_contains": "NO SUCH SECTION"})
    assert result["status"] == "retrieval_only" and not result["retrieved"]
    assert result["agent_decision"]["status"] == "skipped"
    assert not model.calls and result["pipeline"]["requests_attempted"] == 0


@pytest.mark.parametrize("seed_mode", ["lexical", "dense"])
def test_composable_output_preserves_graph_agent_planning_and_dense_budget(agent_lab, seed_mode):
    index, store, counter, knowledge, vectors = agent_lab
    if seed_mode == "dense":
        prepare_vectors(knowledge, store, vectors)
    graph = pipeline(index, {"allowed_seed_modes": [seed_mode]}).model_copy(
        update={"result_node": "generate"}
    )
    expected = 1 + int(seed_mode == "dense")
    plan = execution_plan(graph, index, store, vectors.config, generate=False)
    assert plan["can_run"] and plan["max_api_calls_estimate"] == expected
    result = query(
        "FastAPI HTTPException",
        index,
        store,
        counter,
        RetrievalConfig(),
        graph=graph,
        embedder=vectors,
        task_generator=DecisionModel({"seed_mode": seed_mode}),
        max_api_calls=expected,
    )
    assert result["status"] == "retrieval_only", result.get("error")
    assert result["retrieved"] and result["agent_decision"]["status"] == "selected"
    assert result["pipeline"]["requests_attempted"] == expected
    failed = query(
        "FastAPI HTTPException",
        index,
        store,
        counter,
        RetrievalConfig(),
        graph=graph,
        embedder=vectors,
        task_generator=DecisionModel(invalid=True),
    )
    assert failed["status"] == "failed" and failed["agent_decision"]["status"] == "failed"


def test_agent_ports_and_api_output(agent_lab):
    index, store, counter, _, vectors = agent_lab
    model = DecisionModel()
    graph = pipeline(index)
    invalid = graph.model_copy(update={"edges": tuple(e for e in graph.edges if e.source_port != "plan")})
    with pytest.raises(ValueError, match="query and plan"):
        invalid.validate_graph()
    duplicate = graph.model_copy(
        update={
            "edges": (
                *graph.edges,
                Edge(source="query", source_port="query", target="retrieve", target_port="query"),
            )
        }
    )
    with pytest.raises(ValueError, match="one connection"):
        duplicate.validate_graph()
    client = TestClient(create_app(store.root, counter=counter, task_generator=model, embedder=vectors))
    response = client.post(
        "/api/query",
        json={"question": "FastAPI HTTPException", "generate": False, "graph": graph.model_dump(mode="json")},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["agent_decision"]["status"] == "selected"
    assert data["metrics"]["retrieval_enhancement_cost_usd"] == 0.0001
    assert client.get(f"/api/runs/{data['run_id']}").json()["agent_decision"] == data["agent_decision"]


def test_agent_composes_with_multiquery_and_hyde_and_keeps_original_evidence(agent_lab):
    from raglab.graphs import Node

    index, store, counter, knowledge, vectors = agent_lab
    prepare_vectors(knowledge, store, vectors)
    graph = pipeline(index)
    graph = graph.model_copy(
        update={
            "nodes": (
                *graph.nodes,
                Node(id="multi_query", type="multi_query", parameters={"count": 1}),
                Node(id="hyde", type="hyde"),
            ),
            "edges": tuple(
                e for e in graph.edges if not (e.target == "graph_agent" and e.target_port == "query")
            )
            + (
                Edge(source="query", source_port="query", target="multi_query", target_port="query"),
                Edge(source="multi_query", source_port="query", target="hyde", target_port="query"),
                Edge(source="hyde", source_port="query", target="graph_agent", target_port="query"),
            ),
        }
    )

    class Tasks(DecisionModel):
        def complete_json(self, system, payload):
            if "catalog" in payload:
                return super().complete_json(system, payload)
            if "question" in payload:
                raw = {"queries": ["HTTPException status_code"]}
            else:
                raw = {
                    "documents": [
                        {"query_index": item["query_index"], "text": "SYNTHETIC " + item["query"]}
                        for item in payload["queries"]
                    ]
                }
            return json.dumps(raw), {"llm_requests_attempted": 1, "cost": 0.0001}

    model = Tasks({"seed_mode": "dense"})
    result = query(
        "FastAPI",
        index,
        store,
        counter,
        RetrievalConfig(),
        graph=graph,
        task_generator=model,
        embedder=vectors,
    )
    assert result["status"] == "retrieval_only", result.get("error")
    assert result["agent_decision"]["capabilities"]["seed_modes"] == ["dense", "hybrid"]
    assert result["agent_decision"]["configuration"]["seed_mode"] == "dense"
    assert all("SYNTHETIC" not in h["chunk"]["text"] for h in result["retrieved"])
    assert {"multi_query", "hyde", "graph_agent", "graph_retrieve"} <= {
        e["node_type"] for e in result["trace"]
    }


def test_zero_token_budget_does_not_call_or_silently_fallback(agent_lab):
    model = DecisionModel()
    result = run(agent_lab, model, max_estimated_tokens=1, policy={"on_error": "manual"})
    assert result["status"] == "blocked_configuration"
    assert not model.calls and not result["retrieved"]
    assert result["pipeline"]["requests_attempted"] == 0


def test_api_error_manual_fallback_retains_failed_call_and_audit(agent_lab):
    class Unavailable(DecisionModel):
        def complete_json(self, system, payload):
            self.calls.append((system, payload))
            raise GenerationError(
                "Errore API simulato nel test", {"llm_requests_attempted": 1, "cost": 0.0001}
            )

    model = Unavailable()
    result = run(agent_lab, model, policy={"on_error": "manual"})
    assert result["status"] == "retrieval_only" and result["retrieved"]
    assert result["agent_decision"]["status"] == "manual_fallback"
    assert result["agent_decision"]["catalog"] == model.calls[0][1]["catalog"]
    assert result["pipeline"]["calls"][0]["status"] == "failed"
    assert result["pipeline"]["cost_reported_usd"] == 0.0001 and len(model.calls) == 1


def test_manual_fallback_requires_its_vectors_before_planning(agent_lab):
    model = DecisionModel()
    result = run(agent_lab, model, policy={"on_error": "manual"}, retrieval={"seed_mode": "dense"})
    assert result["status"] == "blocked_configuration"
    assert not model.calls and result["pipeline"]["requests_attempted"] == 0
