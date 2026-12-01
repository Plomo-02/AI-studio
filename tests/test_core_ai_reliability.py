import json

import numpy as np
import pytest

from raglab.embeddings import EmbeddingConfig, normalized, prepare_vectors
from raglab.graph_studio import execution_plan, node_catalog
from raglab.graphs import Edge, Graph, Node
from raglab.service import query


def edge(source, port, target, inlet):
    return Edge(source=source, source_port=port, target=target, target_port=inlet)


def final(text="Risposta", citations=None, abstained=False):
    return {"action": "final", "answer": text, "citations": citations or [], "abstained": abstained}


class Model:
    def __init__(self, *responses):
        self.responses = iter(responses)
        self.calls = []

    def complete_json(self, system, payload):
        self.calls.append((system, payload))
        return json.dumps(next(self.responses)), {
            "requests_attempted": 1,
            "llm_requests_attempted": 1,
            "cost": 0.0002,
            "usage": {"total_tokens": 20},
        }


class SemanticEmbedder:
    def __init__(self, dimensions=4, cost=0.0001):
        self.config = EmbeddingConfig(dimensions=dimensions)
        self.cost = cost
        self.calls = []

    def embed(self, texts):
        self.calls.append(list(texts))
        rows = []
        for text in texts:
            lowered = text.lower()
            rows.append(
                [
                    float("httpexception" in lowered or "eccezion" in lowered),
                    float("background" in lowered),
                    0.1,
                    0.1,
                ]
            )
        return normalized(np.array(rows, dtype=np.float32)), {
            "requests_attempted": 1,
            "cost": self.cost,
            "usage": {"prompt_tokens": 12, "total_tokens": 12},
        }


@pytest.mark.parametrize("retrieval_mode", ["dense", "hybrid"])
def test_self_rag_executes_configured_dense_and_hybrid_retrieval(lab, retrieval_mode):
    base, store, counter, config = lab
    catalog = {entry["type"]: entry for entry in node_catalog()}
    assert catalog["self_rag"]["defaults"]["retrieval_mode"] == "bm25"
    assert catalog["react_agent"]["defaults"]["retrieval_mode"] == "bm25"
    assert catalog["agent_loop"]["defaults"]["retrieval_mode"] == "bm25"

    embedder = SemanticEmbedder()
    graph = Graph(
        kind="query",
        result_node="agent",
        nodes=(
            Node(id="q", type="query"),
            Node(id="idx", type="index_ref"),
            Node(
                id="agent",
                type="self_rag",
                parameters={"retrieval_mode": retrieval_mode, "top_k": 2, "candidate_k": 5, "rrf_k": 40},
            ),
        ),
        edges=(edge("q", "query", "agent", "query"), edge("idx", "index", "agent", "index")),
    )

    # Without prepared dense vectors, preflight blocks execution.
    blocked_plan = execution_plan(graph, base, store, embedder.config, generate=True)
    assert blocked_plan["requires_dense_index"] is True
    assert blocked_plan["requires_embedder"] is True
    assert blocked_plan["dense_ready"] is False
    assert blocked_plan["can_run"] is False

    # Prepare dense vectors, then execute initial + critique re-retrieval.
    prepare_vectors(base, store, embedder)
    embedder.calls.clear()

    ready_plan = execution_plan(graph, base, store, embedder.config, generate=True)
    assert ready_plan["dense_ready"] is True
    assert ready_plan["can_run"] is True

    model = Model(
        final("Prima bozza [S1]", ["S1"]),
        {"supported": False, "retrieve": True, "query": "eccezione http", "feedback": "Cerca ancora"},
        final("Seconda bozza [S1]", ["S1"]),
        {"supported": True, "retrieve": False, "feedback": "OK"},
    )
    result = query(
        "Come gestisco una eccezione?",
        base,
        store,
        counter,
        config,
        graph=graph,
        generate=True,
        task_generator=model,
        embedder=embedder,
    )
    assert result["status"] == "completed", result.get("error")
    assert result["answer"]["citations"][0]["label"] == "S1"
    # Semantic query "eccezione" has zero BM25 overlap with "HTTPException" in errors.md,
    # proving dense/hybrid retrieval actually ran for both initial and critique searches.
    assert len(embedder.calls) == 2
    assert any(h["chunk"]["metadata"]["name"] == "errors.md" for h in result["retrieved"])
    embedding_calls = [c for c in result["pipeline"]["calls"] if c["kind"] == "embedding"]
    assert len(embedding_calls) == 2
    assert result["agents"]["agent"]["configuration"]["retrieval_mode"] == retrieval_mode


@pytest.mark.parametrize("retrieval_mode", ["dense", "hybrid"])
def test_react_search_tool_executes_configured_dense_and_hybrid_retrieval(lab, retrieval_mode):
    base, store, counter, config = lab
    embedder = SemanticEmbedder()
    graph = Graph(
        kind="query",
        result_node="agent",
        nodes=(
            Node(id="q", type="query"),
            Node(id="idx", type="index_ref"),
            Node(id="tools", type="tools", parameters={"enabled": ["search"]}),
            Node(
                id="agent",
                type="react_agent",
                parameters={"retrieval_mode": retrieval_mode, "top_k": 2, "candidate_k": 5, "rrf_k": 40},
            ),
        ),
        edges=(
            edge("q", "query", "agent", "query"),
            edge("idx", "index", "agent", "index"),
            edge("tools", "tools", "agent", "tools"),
        ),
    )

    blocked_plan = execution_plan(graph, base, store, embedder.config, generate=True)
    assert blocked_plan["requires_dense_index"] is True
    assert blocked_plan["requires_embedder"] is True
    assert blocked_plan["dense_ready"] is False
    assert blocked_plan["can_run"] is False

    prepare_vectors(base, store, embedder)
    embedder.calls.clear()

    model = Model(
        {"action": "tool", "tool": "search", "arguments": {"query": "eccezione"}},
        final("Usa HTTPException [S1]", ["S1"]),
    )
    result = query(
        "Come segnalare errori HTTP?",
        base,
        store,
        counter,
        config,
        graph=graph,
        generate=True,
        task_generator=model,
        embedder=embedder,
    )
    assert result["status"] == "completed", result.get("error")
    assert len(embedder.calls) == 1
    assert "errors.md" in result["agents"]["agent"]["tool_calls"][0]["result"][0]["document"]
    assert any(c["kind"] == "embedding" for c in result["pipeline"]["calls"])


def test_reflection_agent_without_index_handles_critique_retrieve_request_cleanly(lab):
    base, store, counter, config = lab
    graph = Graph(
        kind="query",
        result_node="agent",
        nodes=(
            Node(id="q", type="query"),
            Node(id="agent", type="reflection_agent", parameters={"max_steps": 2}),
        ),
        edges=(edge("q", "query", "agent", "query"),),
    )
    model = Model(
        final("Prima bozza"),
        {"supported": False, "retrieve": True, "query": "HTTPException", "feedback": "Cerca dettagli"},
        final("Seconda bozza rifinita"),
        {"supported": True, "retrieve": False, "feedback": "OK"},
    )
    result = query(
        "Spiega un concetto generale",
        base,
        store,
        counter,
        config,
        graph=graph,
        generate=True,
        task_generator=model,
    )
    assert result["status"] == "completed", result.get("error")
    assert result["answer"]["text"] == "Seconda bozza rifinita"
    agent_diag = result["agents"]["agent"]
    assert agent_diag["warnings"]
    assert any(s.get("retrieve_blocked") is True and s.get("constraint") for s in agent_diag["steps"])
    trace_entry = next(e for e in result["trace"] if e["node_id"] == "agent")
    assert trace_entry["diagnostics"]["warnings"] == agent_diag["warnings"]


def test_run_agent_reflection_without_index_and_context_index_guards_build_context(lab):
    from uuid import uuid4

    from raglab.agent_runtime import run_agent
    from raglab.pipeline import Ledger
    from raglab.pipeline_models import QueryBundle, SearchInput

    _, store, counter, _ = lab
    ledger = Ledger(store, uuid4().hex)
    ledger.begin("agent")
    model = Model(
        final("Bozza 1"),
        {"supported": False, "retrieve": True, "query": "q", "feedback": "Altro contesto"},
        final("Risposta finale"),
        {"supported": True, "retrieve": False, "feedback": "OK"},
    )
    bundle = QueryBundle(original="Domanda", searches=(SearchInput(query="Domanda"),))
    out = run_agent(
        "reflection_agent",
        {"query": bundle},
        {"max_steps": 2},
        None,
        store,
        counter,
        ledger,
        model,
        context_index=None,
    )
    assert out["answer"].text == "Risposta finale"
    assert out["diagnostics"]["warnings"]
    assert any(s.get("retrieve_blocked") is True for s in out["diagnostics"]["steps"])


@pytest.mark.parametrize("provider", ["jev", "laya"])
def test_decision_score_without_confidence_and_partial_cost_ledger(lab, monkeypatch, provider):
    import httpx

    from raglab.decisions import DecisionConnection, save
    from raglab.metrics import run_metrics

    base, store, counter, config = lab
    identifier = save(
        store,
        DecisionConnection(
            name=f"Conn {provider}",
            url="https://api.typesafe.ai/v1/systemone" if provider == "jev" else "http://127.0.0.1:8001/v1/systemone",
            provider=provider,
        ),
    )["id"]
    real_client = httpx.Client
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={
                "model": f"{provider}-latest",
                "answers": {"route": {"type": "score", "score": 0.9}},
            },
        )
    )
    monkeypatch.setattr(
        "raglab.decisions.httpx.Client", lambda **kwargs: real_client(**{**kwargs, "transport": transport})
    )
    graph = Graph(
        kind="query",
        result_node="a",
        nodes=(
            Node(id="q", type="query"),
            Node(
                id="d",
                type="decision",
                parameters={
                    "mode": provider,
                    "connection_id": identifier,
                    "question_type": "score",
                    "threshold": 0.5,
                    "confidence_threshold": 0.6,
                },
            ),
            Node(id="a", type="agent"),
        ),
        edges=(edge("q", "query", "d", "query"), edge("d", "route_a", "a", "query")),
    )
    model = Model(final("Ramo A"))
    result = query(
        "Valuta il percorso",
        base,
        store,
        counter,
        config,
        graph=graph,
        generate=True,
        task_generator=model,
    )
    assert result["status"] == "completed", result.get("error")
    assert result["answer"]["text"] == "Ramo A"

    trace_d = next(e for e in result["trace"] if e["node_id"] == "d")
    assert trace_d["diagnostics"]["answer"] == {"type": "score", "score": 0.9}
    assert trace_d["diagnostics"]["confidence"] == pytest.approx(0.9)
    assert result["decisions"]["d"]["route"] == "a"
    artifact = store.get_json(trace_d["output_artifact"])
    assert artifact["decision"] == result["decisions"]["d"]

    # Model returned cost=0.0002 while decision node had cost=None: OpenRouter cost must remain preserved.
    assert result["pipeline"]["cost_reported_usd"] == pytest.approx(0.0002)
    assert result["pipeline"]["cost_partial"] is True
    assert result["pipeline"]["has_unknown_cost"] is True
    metrics = run_metrics(result, base)
    assert metrics["query_cost_usd"] == pytest.approx(0.0002)
    assert metrics["cost_partial"] is True
    assert metrics["has_unknown_cost"] is True


def _make_experiment_dataset(lab):
    from raglab.datasets import DatasetRequest, Item
    from raglab.datasets import save as save_dataset

    index, store, _, _ = lab
    document = next(d for d in index.documents if d.name == "errors.md")
    quote = document.text[document.text.index("Raise HTTPException") :].strip()
    questions = [
        Item(
            id=f"q-{i}",
            question="HTTPException BackgroundTasks",
            expected_answer="Raise HTTPException with status_code.",
            split=split,
            sources=[
                {"document_name": document.name, "quote": quote},
                {
                    "document_name": "background.md",
                    "quote": "Use BackgroundTasks to schedule small background tasks.",
                },
            ],
        )
        for i, split in enumerate(["dev", "dev", "test", "test"], 1)
    ]
    return save_dataset(store, DatasetRequest(name="ExpErrors", index_id=index.id, questions=questions))


def test_experiments_plan_validates_and_estimates_calls_for_chunking_sweep(lab):
    from raglab.experiments import Axis, SearchRequest, plan
    from raglab.graphs import default_graphs
    from raglab.models import RetrievalConfig

    index, store, _, _ = lab
    dataset = _make_experiment_dataset(lab)
    graph = default_graphs(index.chunk_config, RetrievalConfig(top_k=2))[1]
    body = SearchRequest(
        index_id=index.id,
        dataset_id=dataset["id"],
        graph=graph,
        axes=[Axis(node_id="index", field="chunking.max_tokens", values=[12, 24])],
        objective="answer_correctness",
        validate_test=True,
    )
    overview, _, dev, test = plan(body, store, EmbeddingConfig())
    assert len(dev) == 2 and len(test) == 2
    assert len(overview["variants"]) == 3
    # Every variant (baseline + 2 chunking variants) must estimate 1 generate + 1 judge = 2 calls/question.
    assert all(v["max_calls_per_question"] == 2 for v in overview["variants"])
    # 3 variants * 2 dev * 2 calls + 2 holdout candidates * 2 test * 2 calls = 12 + 8 = 20.
    assert overview["max_api_calls_estimate"] == 20

    # Budget validation via per_query_calls must also apply to chunking variants.
    tight = SearchRequest(
        index_id=index.id,
        dataset_id=dataset["id"],
        graph=Graph(
            kind="query",
            result_node="a",
            nodes=(
                Node(id="q", type="query"),
                Node(id="index", type="index_ref"),
                Node(id="a", type="self_rag", parameters={"max_steps": 2}),
            ),
            edges=(edge("q", "query", "a", "query"), edge("index", "index", "a", "index")),
        ),
        axes=[Axis(node_id="index", field="chunking.max_tokens", values=[12, 24])],
        objective="evidence_recall_at_5",
        per_query_calls=2,
    )
    tight_overview, _, _, _ = plan(tight, store, EmbeddingConfig())
    assert tight_overview["can_run"] is False
    assert all(v["error"] for v in tight_overview["variants"])


def test_experiments_holdout_stops_immediately_on_budget_exhaustion(lab):
    from raglab.experiments import Axis, SearchRequest, search

    index, store, counter, _ = lab
    dataset = _make_experiment_dataset(lab)

    class CountingSelfRag:
        def __init__(self):
            self.calls = 0

        def complete_json(self, system, payload):
            self.calls += 1
            if "Valuta il supporto" in system:
                return json.dumps({"supported": True, "retrieve": False, "feedback": "OK"}), {
                    "requests_attempted": 1,
                    "cost": 0.0,
                }
            return json.dumps(final("Risposta [S1]", ["S1"])), {"requests_attempted": 1, "cost": 0.0}

    agent = CountingSelfRag()
    # Each self_rag trial uses 2 LLM calls (act + critique).
    # 2 variants (baseline top_k=5, v-1 top_k=2) * 2 dev questions * 2 calls = 8 calls on dev.
    # Holdout has 2 candidates * 2 test questions * 2 calls = 8 calls.
    # With max_api_calls=9, dev completes (8 calls) and holdout stops on the first test trial!
    graph = Graph(
        kind="query",
        result_node="a",
        nodes=(
            Node(id="q", type="query"),
            Node(id="idx", type="index_ref"),
            Node(id="a", type="self_rag", parameters={"max_steps": 1, "top_k": 5}),
        ),
        edges=(edge("q", "query", "a", "query"), edge("idx", "index", "a", "index")),
    )
    body = SearchRequest(
        index_id=index.id,
        dataset_id=dataset["id"],
        graph=graph,
        axes=[Axis(node_id="a", field="top_k", values=[2])],
        objective="evidence_recall_at_5",
        max_api_calls=9,
        validate_test=True,
    )
    report = search(body, store, counter, EmbeddingConfig(), task_generator=agent)
    assert report["status"] == "budget_exhausted", report
    assert "Budget complessivo" in report["error"]
    assert report["best"] is None
    assert agent.calls == report["budget"]["requests_reserved"] == 9
    # Must stop on the 1st holdout trial rather than running remaining test questions or 2nd candidate.
    assert len(report["holdout"]) == 1
    assert len(report["holdout"][0]["rows"]) == 1


def test_agent_memory_populates_top_level_report_memory_without_rewrite_node(lab):
    from uuid import uuid4

    from raglab.pipeline_models import MemoryConfig

    base, store, counter, config = lab
    session = store.create_conversation(base.id, "Chat agente", MemoryConfig().model_dump())
    store.append_conversation_turn(
        session["id"],
        session["revision"],
        {
            "run_id": uuid4().hex,
            "question": "Ricorda il codice 42",
            "answer": {"text": "Codice 42 annotato", "abstained": False},
            "status": "completed",
        },
    )
    graph = Graph(
        kind="query",
        result_node="agent",
        nodes=(Node(id="q", type="query"), Node(id="agent", type="react_agent")),
        edges=(edge("q", "query", "agent", "query"),),
    )
    model = Model(final("Il codice è 42"))
    result = query(
        "Qual era il codice?",
        base,
        store,
        counter,
        config,
        graph=graph,
        generate=True,
        task_generator=model,
        conversation_id=session["id"],
    )
    assert result["status"] == "completed", result.get("error")
    assert result.get("memory") is not None
    assert result["memory"]["conversation_id"] == session["id"]
    assert result["memory"]["candidate_turns"] == 1
    assert len(result["memory"]["entries"]) == 1
    assert "42" in json.dumps(result["memory"])


@pytest.mark.parametrize("kind", ["agent", "rewrite"])
def test_composable_preflight_memory_budget_exceeded_emits_readable_warning(lab, kind):
    from uuid import uuid4

    from raglab.pipeline_models import MemoryConfig

    base, store, counter, config = lab
    session = store.create_conversation(
        base.id,
        "Chat budget",
        MemoryConfig(strategy="retrieval", retrieval_mode="dense", max_embedding_calls=1).model_dump(),
    )
    store.append_conversation_turn(
        session["id"],
        session["revision"],
        {
            "run_id": uuid4().hex,
            "question": "Turno 1",
            "answer": {"text": "Risposta 1", "abstained": False},
            "status": "completed",
        },
    )
    embedder = SemanticEmbedder()
    if kind == "agent":
        graph = Graph(
            kind="query",
            result_node="a",
            nodes=(Node(id="q", type="query"), Node(id="a", type="react_agent")),
            edges=(edge("q", "query", "a", "query"),),
        )
    else:
        # Composable graph (via result_node) with rewrite node and no agent node.
        graph = Graph(
            kind="query",
            result_node="gen",
            nodes=(
                Node(id="q", type="query"),
                Node(id="idx", type="index_ref"),
                Node(id="rw", type="rewrite"),
                Node(id="ret", type="retrieve"),
                Node(id="ctx", type="context"),
                Node(id="gen", type="generate"),
            ),
            edges=(
                edge("q", "query", "rw", "query"),
                edge("rw", "query", "ret", "query"),
                edge("idx", "index", "ret", "index"),
                edge("ret", "evidence", "ctx", "evidence"),
                edge("ctx", "context", "gen", "context"),
                edge("rw", "query", "gen", "query"),
            ),
        )
    planned = execution_plan(
        graph,
        base,
        store,
        embedder.config,
        generate=True,
        conversation_id=session["id"],
    )
    assert planned["can_run"] is False
    assert planned["warnings"], "Preflight must produce a readable warning when memory budget is exceeded"
    assert any("memoria" in w.lower() for w in planned["warnings"])

    result = query(
        "Domanda successiva",
        base,
        store,
        counter,
        config,
        graph=graph,
        generate=True,
        task_generator=Model(final("Non eseguita")),
        embedder=embedder,
        conversation_id=session["id"],
    )
    assert result["status"] == "blocked_configuration"
    assert result["error"] and "memoria" in result["error"].lower()


def test_agent_loop_search_uses_dense_retrieval_and_score_fallback_without_confidence(lab, monkeypatch):
    import httpx

    from raglab.decisions import DecisionConnection, decide, save
    from raglab.pipeline import Ledger
    from raglab.pipeline_models import QueryBundle, SearchInput

    base, store, counter, config = lab
    embedder = SemanticEmbedder()
    prepare_vectors(base, store, embedder)
    embedder.calls.clear()

    loop_graph = Graph(
        kind="query",
        result_node="loop",
        nodes=(
            Node(id="q", type="query"),
            Node(id="idx", type="index_ref"),
            Node(id="tools", type="tools", parameters={"enabled": ["search"]}),
            Node(
                id="loop",
                type="agent_loop",
                parameters={"retrieval_mode": "dense", "top_k": 2, "max_iterations": 1, "max_steps": 2},
            ),
        ),
        edges=(
            edge("q", "query", "loop", "query"),
            edge("idx", "index", "loop", "index"),
            edge("tools", "tools", "loop", "tools"),
        ),
    )
    model = Model(
        {"action": "tool", "tool": "search", "arguments": {"query": "eccezione"}},
        final("Usa HTTPException [S1]", ["S1"]),
        {"accepted": True, "feedback": "OK"},
    )
    result = query(
        "Come segnalare errori HTTP?",
        base,
        store,
        counter,
        config,
        graph=loop_graph,
        generate=True,
        task_generator=model,
        embedder=embedder,
    )
    assert result["status"] == "completed", result.get("error")
    assert len(embedder.calls) == 1
    assert "errors.md" in result["agents"]["loop"]["tool_calls"][0]["result"][0]["document"]

    # Ambiguous score without explicit confidence derives 0.52 and triggers fallback cleanly.
    identifier = save(
        store, DecisionConnection(name="Jev", url="https://api.typesafe.ai/v1/systemone", provider="jev")
    )["id"]
    decision_out = decide(
        {"query": QueryBundle(original="test", searches=(SearchInput(query="test"),))},
        {
            "mode": "jev",
            "connection_id": identifier,
            "question_type": "score",
            "confidence_threshold": 0.6,
            "fallback": "b",
        },
        store,
        Ledger(store, "a" * 32),
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json={"answers": {"route": {"type": "score", "score": 0.52}}})
        ),
    )
    assert decision_out["decision"]["confidence"] == pytest.approx(0.52)
    assert decision_out["decision"]["fallback_used"] is True
    assert decision_out["decision"]["route"] == "b"





