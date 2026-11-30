import json

import numpy as np
import pytest

from raglab.chunking_service import chunk_job
from raglab.embeddings import EmbeddingConfig, prepare_vectors
from raglab.generation import GenerationError, GenerationResult
from raglab.graph_studio import node_catalog, template_graph
from raglab.graphs import Edge, Graph, Node
from raglab.models import Answer, ChunkConfig
from raglab.service import query


def edge(source, output, target, inlet):
    return Edge(source=source, source_port=output, target=target, target_port=inlet)


class Generator:
    def __init__(self):
        self.questions = []

    def generate(self, question, context, citations):
        self.questions.append(question)
        return GenerationResult(
            answer=Answer(text=question, abstained=False, citations=(citations[0],)),
            diagnostics={"llm_requests_attempted": 1, "cost": 0.0},
        )


def assert_bindings_match_artifacts(result, store):
    for event in result["trace"]:
        inputs = json.loads(store.read_bytes(event["input_artifact"]))
        for binding in event["input_bindings"]:
            upstream = json.loads(store.read_bytes(binding["source_output_artifact"]))
            assert inputs[binding["target_port"]] == upstream[binding["source_port"]]
            assert binding["available"] == (inputs[binding["target_port"]] is not None)


def router_graph():
    return Graph(
        kind="query",
        result_node="merge",
        nodes=(
            Node(id="query", type="query"),
            Node(id="index", type="index_ref"),
            Node(id="router", type="router", parameters={"mode": "keywords", "keywords": ["HTTPException"]}),
            Node(id="ra", type="retrieve"),
            Node(id="rb", type="retrieve"),
            Node(id="ca", type="context"),
            Node(id="cb", type="context"),
            Node(id="ga", type="generate"),
            Node(id="gb", type="generate"),
            Node(id="merge", type="answer_merge"),
        ),
        edges=(
            edge("query", "query", "router", "query"),
            edge("router", "route_a", "ra", "query"),
            edge("router", "route_b", "rb", "query"),
            edge("index", "index", "ra", "index"),
            edge("index", "index", "rb", "index"),
            edge("ra", "evidence", "ca", "evidence"),
            edge("rb", "evidence", "cb", "evidence"),
            edge("ca", "context", "ga", "context"),
            edge("cb", "context", "gb", "context"),
            edge("query", "query", "ga", "query"),
            edge("query", "query", "gb", "query"),
            edge("ga", "answer", "merge", "a"),
            edge("gb", "answer", "merge", "b"),
        ),
    )


@pytest.mark.parametrize("branch,question", [("a", "HTTPException"), ("b", "background tasks")])
@pytest.mark.parametrize("generate", [False, True])
def test_router_gates_entire_rag_branch_and_records_real_data_flow(lab, branch, question, generate):
    index, store, counter, config = lab
    generator = Generator()
    graph = router_graph()
    result = query(
        question, index, store, counter, config, graph=graph, generate=generate, generator=generator
    )
    assert result["status"] == ("completed" if generate else "retrieval_only"), result.get("error")
    assert generator.questions == ([question] if generate else [])
    chosen, excluded = ("a", "b") if branch == "a" else ("b", "a")
    states = result["flow"]["node_states"]
    assert all(states[prefix + excluded] == "skipped" for prefix in ("r", "c", "g"))
    assert states["g" + chosen] == ("completed" if generate else "bypassed")
    assert (
        next(e for e in result["trace"] if e["node_id"] == "merge")["diagnostics"]["selected_input"] == chosen
    )
    assert result["retrieved"] and result["context_citations"]
    assert all(
        h["chunk"]["metadata"]["name"] == ("errors.md" if chosen == "a" else "background.md")
        for h in result["retrieved"]
    )
    assert_bindings_match_artifacts(result, store)
    passed = [e for e in result["flow"]["edges"] if e["status"] == "passed"]
    assert any(e["source"] == "router" and e["source_port"] == f"route_{chosen}" for e in passed)
    assert not any(e["source"] == "router" and e["source_port"] == f"route_{excluded}" for e in passed)


@pytest.mark.parametrize("direct_rewrite", [False, True])
def test_generation_and_reranking_use_only_the_query_connected_to_their_ports(lab, direct_rewrite):
    index, store, counter, config = lab
    original, rewritten = "background tasks", "HTTPException status_code"
    graph = template_graph(index.chunk_config).model_copy(update={"result_node": "generate"})
    graph = graph.model_copy(
        update={
            "nodes": (
                *graph.nodes,
                Node(id="rw", type="rewrite", parameters={"mode": "always"}),
                Node(id="rank", type="rerank"),
            ),
            "edges": tuple(
                e
                for e in graph.edges
                if not (e.target == "retrieve" and e.target_port == "query")
                and not (e.target == "context" and e.target_port == "evidence")
                and not (direct_rewrite and e.target == "generate" and e.target_port == "query")
            )
            + (
                edge("query", "query", "rw", "query"),
                edge("rw", "query", "retrieve", "query"),
                edge("retrieve", "evidence", "rank", "evidence"),
                edge("rank", "evidence", "context", "evidence"),
                edge("rw" if direct_rewrite else "query", "query", "rank", "query"),
            )
            + ((edge("rw", "query", "generate", "query"),) if direct_rewrite else ()),
        }
    )

    class Rewrite:
        def complete_json(self, system, payload):
            return json.dumps(
                {
                    "query": rewritten,
                    "reason": "Test",
                    "used_memory_ids": [],
                    "needs_clarification": False,
                    "clarification": None,
                }
            ), {"cost": 0.0}

    ranked = []

    class Ranker:
        def rank(self, question, hits, params):
            ranked.append(question)
            return hits, {"requests_attempted": 1, "cost": 0.0}

    generator = Generator()
    result = query(
        original,
        index,
        store,
        counter,
        config,
        graph=graph,
        generate=True,
        generator=generator,
        task_generator=Rewrite(),
        reranker=Ranker(),
    )
    assert result["status"] == "completed", result.get("error")
    expected = rewritten if direct_rewrite else original
    assert generator.questions == ranked == [expected]
    assert result["retrieval"]["search_queries"][0]["query"] == rewritten
    assert_bindings_match_artifacts(result, store)


def test_agent_answer_is_kept_when_classic_generation_is_disabled(lab):
    index, store, counter, config = lab
    graph = Graph(
        kind="query",
        result_node="a",
        nodes=(Node(id="q", type="query"), Node(id="a", type="agent")),
        edges=(edge("q", "query", "a", "query"),),
    )

    class Agent:
        def complete_json(self, system, payload):
            return json.dumps(
                {"action": "final", "answer": "Risposta dell'agente", "citations": [], "abstained": False}
            ), {"cost": 0.0}

    result = query("test", index, store, counter, config, graph=graph, generate=False, task_generator=Agent())
    assert result["status"] == "completed" and result["answer"]["text"] == "Risposta dell'agente"


def test_selected_result_on_inactive_router_branch_is_reported_without_fabricating_answer(lab):
    index, store, counter, config = lab
    graph = router_graph().model_copy(update={"result_node": "ga"})
    result = query(
        "background tasks", index, store, counter, config, graph=graph, generate=True, generator=Generator()
    )
    assert result["status"] == "no_result" and result["answer"] is None
    assert result["retrieved"] == []
    assert result["flow"]["node_states"]["gb"] == "excluded"
    assert result["flow"]["node_states"]["ga"] == "skipped"


def test_mmr_reads_only_vectors_connected_through_its_evidence_branch(lab):
    index, store, counter, config = lab
    other, _ = chunk_job(index, ChunkConfig(max_tokens=8, overlap=2), counter, store)

    class Vectors:
        config = EmbeddingConfig(dimensions=2)

        def embed(self, texts):
            values = np.tile(np.array([[1.0, 0.0]], dtype=np.float32), (len(texts), 1))
            return values, {"requests_attempted": 1, "cost": 0.0}

    vectors = Vectors()
    prepare_vectors(index, store, vectors)
    original = router_graph()
    graph = original.model_copy(
        update={
            "nodes": tuple(n for n in original.nodes if n.id != "router")
            + (
                Node(id="other", type="index_ref", parameters={"index_id": other.id}),
                Node(id="mmr", type="mmr", parameters={"top_k": 1}),
            ),
            "edges": tuple(
                e
                for e in original.edges
                if e.source != "router"
                and e.target != "router"
                and not (e.source == "ra" and e.target == "ca")
                and not (e.source == "index" and e.target == "rb")
            )
            + (
                edge("query", "query", "ra", "query"),
                edge("query", "query", "rb", "query"),
                edge("other", "index", "rb", "index"),
                edge("ra", "evidence", "mmr", "evidence"),
                edge("mmr", "evidence", "ca", "evidence"),
            ),
        }
    )
    result = query("HTTPException background", index, store, counter, config, graph=graph, embedder=vectors)
    assert result["status"] == "retrieval_only", result.get("error")
    assert len(result["retrieved"]) == 1 and result["retrieval"]["score_type"] == "mmr"
    assert result["quality_k"] == 1
    assert store.load_vector_index(other.id, vectors.config.semantic_hash()) is None
    assert_bindings_match_artifacts(result, store)


def test_old_mmr_query_arrow_is_migrated_and_not_advertised_or_executed(lab):
    index, _, _, _ = lab
    graph = template_graph(index.chunk_config, "diverse")
    old = graph.model_copy(update={"edges": (*graph.edges, edge("query", "query", "mmr", "query"))})
    assert old.normalized() == graph
    assert old.semantic_hash() == graph.semantic_hash()
    assert node_catalog()[[n["type"] for n in node_catalog()].index("mmr")]["inputs"] == {
        "evidence": "Evidence[]"
    }


def test_failure_trace_marks_downstream_nodes_not_reached(lab):
    index, store, counter, config = lab
    graph = Graph(
        kind="query",
        result_node="b",
        nodes=(Node(id="q", type="query"), Node(id="a", type="agent"), Node(id="b", type="agent")),
        edges=(
            edge("q", "query", "a", "query"),
            edge("a", "query", "b", "query"),
            edge("a", "answer", "b", "previous"),
        ),
    )

    class Fails:
        def complete_json(self, system, payload):
            raise GenerationError("Test failure")

    result = query("test", index, store, counter, config, graph=graph, task_generator=Fails())
    assert result["status"] == "failed"
    assert result["flow"]["node_states"]["a"] == "failed"
    assert result["flow"]["node_states"]["b"] == "not_reached"
    assert result["flow"]["executed_order"] == ["q", "a"]


def test_reordering_serialized_nodes_and_edges_does_not_change_router_result(lab):
    index, store, counter, config = lab
    graph = router_graph()
    reversed_graph = graph.model_copy(
        update={"nodes": tuple(reversed(graph.nodes)), "edges": tuple(reversed(graph.edges))}
    )
    results = [
        query(
            "background tasks", index, store, counter, config, graph=g, generate=True, generator=Generator()
        )
        for g in (graph, reversed_graph)
    ]
    assert graph.semantic_hash() == reversed_graph.semantic_hash()
    assert results[0]["answer"] == results[1]["answer"]
    assert results[0]["retrieved"] == results[1]["retrieved"]
    for result in results:
        assert_bindings_match_artifacts(result, store)


def test_wired_optional_previous_input_does_not_resurrect_an_inactive_branch(lab):
    index, store, counter, config = lab
    graph = Graph(
        kind="query",
        result_node="last",
        nodes=(
            Node(id="q", type="query"),
            Node(id="router", type="router", parameters={"mode": "keywords"}),
            Node(id="first", type="agent"),
            Node(id="last", type="agent"),
        ),
        edges=(
            edge("q", "query", "router", "query"),
            edge("router", "route_a", "first", "query"),
            edge("first", "answer", "last", "previous"),
            edge("q", "query", "last", "query"),
        ),
    )
    result = query("route B", index, store, counter, config, graph=graph, generate=True)
    assert result["status"] == "no_result"
    assert result["flow"]["node_states"]["last"] == "skipped"
    assert result["pipeline"]["requests_attempted"] == 0


def test_missing_declared_output_is_traced_at_the_producing_node(lab):
    from raglab.engine import execute_graph

    index, store, _, _ = lab
    graph = template_graph(index.chunk_config)
    trace = []
    with pytest.raises(ValueError, match="uscite dichiarate"):
        execute_graph(graph, {"index_ref": lambda inputs, params: {}}, store, trace)
    assert trace[-1]["node_id"] == "index" and trace[-1]["status"] == "failed"


def test_tool_list_and_budget_follow_tool_arrows_without_inheriting_previous_agent_tools(lab):
    from raglab.embeddings import EmbeddingConfig
    from raglab.endpoint_tools import EndpointTool, save_endpoint
    from raglab.graph_studio import execution_plan

    index, store, counter, config = lab
    tool = save_endpoint(
        store, EndpointTool(name="local_tool", description="Test", url="http://localhost:8766/test")
    )
    graph = Graph(
        kind="query",
        result_node="b",
        nodes=(
            Node(id="q", type="query"),
            Node(id="t", type="tools", parameters={"enabled": [], "custom_tools": [tool["id"]]}),
            Node(id="a", type="agent", parameters={"max_steps": 1, "max_tool_calls": 1}),
            Node(id="b", type="agent", parameters={"max_steps": 1, "max_tool_calls": 1}),
        ),
        edges=(
            edge("q", "query", "a", "query"),
            edge("t", "tools", "a", "tools"),
            edge("a", "query", "b", "query"),
            edge("a", "answer", "b", "previous"),
        ),
    )
    plan = execution_plan(graph, index, store, EmbeddingConfig(), generate=True, max_api_calls=3)
    assert plan["can_run"] and plan["max_api_calls_estimate"] == 3
    payloads = []

    class Model:
        def complete_json(self, system, payload):
            payloads.append(payload)
            return json.dumps({"action": "final", "answer": "Test", "citations": [], "abstained": False}), {
                "cost": 0.0
            }

    result = query(
        "test", index, store, counter, config, graph=graph, task_generator=Model(), max_api_calls=3
    )
    assert result["status"] == "completed", result.get("error")
    assert [t["name"] for t in payloads[0]["tools"]] == ["local_tool"]
    assert payloads[1]["tools"] == []
    assert result["agents"]["b"]["available_tools"] == []


def test_multiple_tool_arrows_to_same_mcp_connection_discover_it_once(lab, monkeypatch):
    from raglab.agent_runtime import Toolset
    from raglab.agent_tools import Connection, save_connection
    from raglab.pipeline import Ledger

    _, store, counter, _ = lab
    saved = save_connection(store, Connection(name="Test", url="http://localhost:8766/mcp"))
    calls = []

    class MCP:
        def __init__(self, config, ledger):
            pass

        def discover(self):
            calls.append("discover")
            return [
                {"name": "echo", "inputSchema": {"type": "object"}, "annotations": {"readOnlyHint": True}}
            ]

    monkeypatch.setattr("raglab.agent_runtime.MCPClient", MCP)
    bundle = [{"kind": "mcp", "connection_id": saved["id"], "allowed_tools": [], "allow_writes": False}]
    tools = Toolset([bundle, bundle], None, store, counter, Ledger(store, store.start_run()), 5)
    assert calls == ["discover"] and len(tools.catalog) == 1


def test_active_empty_search_is_distinct_from_inactive_router_output(lab):
    index, store, counter, config = lab
    graph = router_graph()
    graph = graph.model_copy(
        update={
            "nodes": tuple(
                n.model_copy(update={"parameters": {"section_contains": "NOT_PRESENT"}})
                if n.id == "ra"
                else n
                for n in graph.nodes
            )
        }
    )
    generator = Generator()
    result = query(
        "HTTPException", index, store, counter, config, graph=graph, generate=True, generator=generator
    )
    assert result["status"] == "completed" and result["answer"]["abstained"]
    assert result["flow"]["node_states"]["ca"] == result["flow"]["node_states"]["ga"] == "completed"
    assert result["flow"]["node_states"]["cb"] == "skipped"
    assert not generator.questions and result["pipeline"]["requests_attempted"] == 0
    assert next(e for e in result["flow"]["edges"] if e["source"] == "ra")["status"] == "passed"
    event = next(e for e in result["trace"] if e["node_id"] == "ga")
    assert event["diagnostics"]["model_called"] is False
    assert_bindings_match_artifacts(result, store)


def test_reordered_multi_index_graph_reuses_same_immutable_citation_snapshot(lab):
    index, store, counter, config = lab
    other, _ = chunk_job(index, ChunkConfig(max_tokens=8, overlap=2), counter, store)
    graph = router_graph()
    graph = graph.model_copy(
        update={
            "nodes": (*graph.nodes, Node(id="other", type="index_ref", parameters={"index_id": other.id})),
            "edges": tuple(e for e in graph.edges if not (e.target == "rb" and e.target_port == "index"))
            + (edge("other", "index", "rb", "index"),),
        }
    )
    reversed_graph = graph.model_copy(
        update={"nodes": tuple(reversed(graph.nodes)), "edges": tuple(reversed(graph.edges))}
    )
    results = [
        query("background tasks", index, store, counter, config, graph=g) for g in (graph, reversed_graph)
    ]
    assert all(r["status"] == "retrieval_only" for r in results)
    assert results[0]["index_id"] == results[1]["index_id"]
    assert results[0]["context_citations"] == results[1]["context_citations"]
    assert results[0]["retrieved"] == results[1]["retrieved"]
