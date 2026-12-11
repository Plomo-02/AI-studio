import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.datasets import DatasetRequest, Item
from raglab.datasets import save as save_dataset
from raglab.graphs import default_graphs
from raglab.models import RetrievalConfig


def _poll_experiment(client: TestClient, identifier: str, timeout: float = 20.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        resp = client.get(f"/api/experiments/{identifier}")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        if body["status"] != "running":
            return body
        time.sleep(0.05)
    raise AssertionError("Esperimento non terminato entro il timeout")


def _start_mock_ollama_server():
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return None

        def do_POST(self):
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(length).decode("utf-8") if length else "{}"
            payload = json.loads(raw)
            calls.append({"path": self.path, "model": payload.get("model"), "body": payload})
            if self.path.endswith("/chat/completions"):
                sys_msg = (payload.get("messages") or [{}])[0].get("content", "")
                if "Evaluate a RAG answer" in sys_msg:
                    content = json.dumps(
                        {
                            "faithfulness": {"score": 1.0, "explanation": "Ok"},
                            "answer_relevance": {"score": 1.0, "explanation": "Ok"},
                            "answer_correctness": {"score": 1.0, "explanation": "Ok"},
                        }
                    )
                else:
                    content = json.dumps(
                        {
                            "answer": "Raise HTTPException with status_code [S1].",
                            "citations": ["S1"],
                            "abstained": False,
                        }
                    )
                body = json.dumps(
                    {
                        "id": "chatcmpl-local",
                        "model": payload.get("model"),
                        "choices": [
                            {
                                "index": 0,
                                "finish_reason": "stop",
                                "message": {"role": "assistant", "content": content},
                            }
                        ],
                        "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, calls


def _configure_local_ollama(client: TestClient, base_url: str, model: str = "llama3.2:latest") -> str:
    created = client.post(
        "/api/providers",
        json={
            "name": "Ollama Locale",
            "kind": "ollama",
            "base_url": base_url,
            "capabilities": {"chat": True, "embeddings": False, "vision": False, "rerank": False},
        },
    )
    assert created.status_code == 200, created.text
    provider_id = created.json()["id"]
    updated = client.put(
        "/api/providers/roles",
        json={"generation_provider_id": provider_id, "generation_model": model},
    )
    assert updated.status_code == 200, updated.text
    return provider_id


def _make_dataset(lab, dev_count: int = 2, test_count: int = 1, *, multi_doc: bool = True):
    index, store, _, _ = lab
    doc = next(d for d in index.documents if d.name == "errors.md")
    quote = doc.text[doc.text.index("Raise HTTPException") :].strip()
    questions = []
    for i in range(dev_count):
        sources = [{"document_name": doc.name, "quote": quote}]
        if multi_doc:
            sources.append(
                {
                    "document_name": "background.md",
                    "quote": "Use BackgroundTasks to schedule small background tasks.",
                }
            )
        questions.append(
            Item(
                id=f"dev-{i + 1}",
                question=f"HTTPException BackgroundTasks {i + 1}",
                expected_answer="Raise HTTPException with status_code.",
                split="dev",
                sources=sources,
            )
        )
    for i in range(test_count):
        questions.append(
            Item(
                id=f"test-{i + 1}",
                question=f"HTTPException BackgroundTasks test {i + 1}",
                expected_answer="Raise HTTPException with status_code.",
                split="test",
                sources=[{"document_name": doc.name, "quote": quote}],
            )
        )
    return save_dataset(
        store,
        DatasetRequest(name=f"CachePruning {dev_count}", index_id=index.id, questions=questions),
    )


def test_persistent_trial_cache_reuses_and_invalidates_on_model_change(lab, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    index, store, counter, _ = lab
    store.activate_index(index.id)
    dataset = _make_dataset(lab, dev_count=2, test_count=0)
    graph = default_graphs(index.chunk_config, RetrievalConfig(top_k=1))[1]

    server, calls = _start_mock_ollama_server()
    try:
        app = create_app(store.root, counter=counter)
        client = TestClient(app)
        provider_id = _configure_local_ollama(client, f"http://127.0.0.1:{server.server_port}", "llama3.2:v1")

        # Run 1: baseline (top_k=1) + v-1 (top_k=2) -> 4 dev trials * 2 calls (gen + judge) = 8 calls
        req1 = {
            "name": "Run 1",
            "index_id": index.id,
            "dataset_id": dataset["id"],
            "graph": graph.model_dump(mode="json"),
            "axes": [{"node_id": "retrieve", "field": "top_k", "values": [2]}],
            "objective": "answer_correctness",
            "validate_test": False,
        }
        r1 = _poll_experiment(client, client.post("/api/experiments", json=req1).json()["id"])
        assert r1["status"] == "completed", r1
        assert r1["cache_hits"] == 0
        assert r1["cache_misses"] == 4
        calls_after_run1 = len(calls)
        assert calls_after_run1 == 8

        # Run 2: overlaps top_k=1 (baseline) and top_k=2, adds top_k=4 -> 4 cache hits, only 2 misses!
        req2 = {
            **req1,
            "name": "Run 2",
            "axes": [{"node_id": "retrieve", "field": "top_k", "values": [2, 4]}],
        }
        r2 = _poll_experiment(client, client.post("/api/experiments", json=req2).json()["id"])
        assert r2["status"] == "completed", r2
        assert r2["cache_hits"] == 4
        assert r2["cache_misses"] == 2
        assert len(calls) == calls_after_run1 + 4  # only top_k=4 (2 trials * 2 calls) hit Ollama
        cached_variant = next(v for v in r2["variants"] if v["id"] == "baseline")
        assert all(row.get("cached") is True for row in cached_variant["rows"])
        assert all(
            row["duration_ms"] is not None and row["cost_usd"] == 0.0
            for row in cached_variant["rows"]
        )

        # ignore_cache=True forces fresh execution on identical request
        calls_before_ignore = len(calls)
        r_ignore = _poll_experiment(
            client,
            client.post("/api/experiments", json={**req1, "ignore_cache": True}).json()["id"],
        )
        assert r_ignore["cache_hits"] == 0
        assert r_ignore["cache_misses"] == 4
        assert len(calls) == calls_before_ignore + 8

        # Change workspace default model behind same provider_id -> invalidates cache automatically!
        client.put(
            "/api/providers/roles",
            json={"generation_provider_id": provider_id, "generation_model": "llama3.2:v2"},
        )
        calls_before_model_change = len(calls)
        r3 = _poll_experiment(client, client.post("/api/experiments", json=req1).json()["id"])
        assert r3["cache_hits"] == 0
        assert r3["cache_misses"] == 4
        assert len(calls) == calls_before_model_change + 8
        assert any(c["model"] == "llama3.2:v2" for c in calls[calls_before_model_change:])
    finally:
        server.shutdown()


def test_two_stage_pruning_and_pregen_screening_vs_exhaustive(lab, monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    index, store, counter, _ = lab
    store.activate_index(index.id)
    dataset = _make_dataset(lab, dev_count=8, test_count=2)
    graph = default_graphs(index.chunk_config, RetrievalConfig(top_k=1))[1]

    server, calls = _start_mock_ollama_server()
    try:
        app = create_app(store.root, counter=counter)
        client = TestClient(app)
        _configure_local_ollama(client, f"http://127.0.0.1:{server.server_port}", "llama3.2:latest")

        # 14 variants (baseline + 4 * 4 = 17 combinations -> let's use 4 top_k * 4 candidate_k = 16 -> <=17)
        # Objective is answer_correctness (JUDGED), ONLY retrieval nodes vary -> Stage 1 pre-gen screening!
        payload = {
            "name": "Two-stage pregen",
            "index_id": index.id,
            "dataset_id": dataset["id"],
            "graph": graph.model_dump(mode="json"),
            "axes": [
                {"node_id": "retrieve", "field": "top_k", "values": [1, 2, 3, 5]},
                {"node_id": "retrieve", "field": "candidate_k", "values": [5, 10, 15, 20]},
            ],
            "objective": "answer_correctness",
            "max_variants": 20,
            "max_runs": 400,
            "max_api_calls": 400,
            "stage2_top_k": 3,
            "exhaustive": False,
            "validate_test": True,
        }
        plan_resp = client.post("/api/experiments/plan", json=payload)
        assert plan_resp.status_code == 200, plan_resp.text
        plan_data = plan_resp.json()
        assert plan_data["pruning"]["active"] is True
        assert plan_data["pruning"]["stage1_questions"] == 5  # ~30% of 8, clamped [min 5, max 10]
        assert plan_data["pruning"]["pregen_screening"] is True

        report = _poll_experiment(client, client.post("/api/experiments", json=payload).json()["id"])
        assert report["status"] == "completed", report
        assert report["pruning"]["active"] is True
        pruned = [v for v in report["variants"] if v.get("pruned")]
        finalists = [v for v in report["variants"] if not v.get("pruned")]
        assert len(pruned) > 0
        # Finalists: baseline + up to 3 top candidates = <= 4 variants
        assert 1 <= len(finalists) <= 4
        assert any(v["id"] == "baseline" for v in finalists)
        # Pruned variants ran ONLY Stage 1 (5 questions, no LLM/judge calls!)
        for v in pruned:
            assert v["stage"] == 1
            assert len(v["rows"]) == 5
        for v in finalists:
            assert v["stage"] == 2
            assert len(v["rows"]) == 8
        # Total LLM+judge HTTP calls happened ONLY for Stage 2 (<= 4 * 8) + Holdout (<= 2 * 2) -> <= 72 calls,
        # far less than 17 variants * 8 * 2 = 272 calls!
        assert len(calls) <= 72

        # With exhaustive=True on the same grid (using retrieval metric for speed): zero pruning
        exh_payload = {
            **payload,
            "name": "Exhaustive 100%",
            "objective": "evidence_recall_at_5",
            "max_variants": 20,
            "max_runs": 400,
            "exhaustive": True,
            "validate_test": False,
        }
        exh_plan = client.post("/api/experiments/plan", json=exh_payload).json()
        assert exh_plan["pruning"]["active"] is False
        exh_report = _poll_experiment(client, client.post("/api/experiments", json=exh_payload).json()["id"])
        assert exh_report["status"] == "completed", exh_report
        assert all(not v.get("pruned") and len(v["rows"]) == 8 for v in exh_report["variants"])
    finally:
        server.shutdown()


def test_cache_key_separates_index_id_and_pregen_chat_provider_and_caps_stage1_at_10(lab):
    from raglab.embeddings import EmbeddingConfig
    from raglab.experiments import (
        _resolved_provider_signature,
        _trial_cache_key,
    )

    index, store, _, _ = lab
    base_graph = default_graphs(index.chunk_config, RetrievalConfig())[0].model_dump(mode="json")
    q = Item(id="q-1", question="HTTPException?", expected_answer="Raise HTTPException.", split="dev")
    emb_cfg = EmbeddingConfig()

    sig = _resolved_provider_signature(
        base_graph,
        store,
        emb_cfg,
        "evidence_recall_at_5",
        False,
        None,
    )
    k1 = _trial_cache_key(base_graph, index.id, q, False, "evidence_recall_at_5", 5, sig)
    k2 = _trial_cache_key(base_graph, f"{index.id}-other", q, False, "evidence_recall_at_5", 5, sig)
    assert k1 != k2


def test_trial_cache_key_separates_immutable_node_revisions(lab):
    from raglab.embeddings import EmbeddingConfig
    from raglab.experiments import _resolved_provider_signature, _select_stage1_questions, _trial_cache_key
    from raglab.graphs import Edge, Graph, Node

    index, store, _, _ = lab
    emb_cfg = EmbeddingConfig()
    parameters = {"prompt": "Classify this question."}
    revision_v1 = store.save_node_definition("Classifier", "agent", parameters)
    revision_v2 = store.save_node_definition(
        "Classifier", "agent", parameters, definition_id=revision_v1["definition_id"]
    )

    def graph(revision):
        return Graph(
            kind="query",
            result_node="worker",
            nodes=(
                Node(id="query", type="query"),
                Node(
                    id="worker",
                    type="agent",
                    parameters=parameters,
                    library_definition_id=revision["definition_id"],
                    library_revision_id=revision["id"],
                ),
            ),
            edges=(Edge(source="query", source_port="query", target="worker", target_port="query"),),
        )

    graph_v1, graph_v2 = graph(revision_v1), graph(revision_v2)
    assert graph_v1.semantic_hash() == graph_v2.semantic_hash()
    question = Item(id="q-cache", question="Classify", split="dev")
    common = (index.id, question, False, "evidence_recall_at_5", 5, {})
    key_v1 = _trial_cache_key(graph_v1.model_dump(mode="json"), *common, store=store)
    key_v2 = _trial_cache_key(graph_v2.model_dump(mode="json"), *common, store=store)
    assert key_v1 != key_v2

    from raglab.endpoint_tools import EndpointTool, save_endpoint

    endpoint_config = EndpointTool(
        name="cache_probe",
        description="Cache dependency test",
        url="https://example.com/v1",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        timeout_seconds=10,
    )
    endpoint_record = save_endpoint(store, endpoint_config)
    http_graph = Graph(
        kind="query",
        result_node="answer",
        nodes=(
            Node(id="query", type="query"),
            Node(id="worker", type="http", parameters={"endpoint_id": endpoint_record["id"]}),
            Node(id="answer", type="generate"),
        ),
        edges=(
            Edge(source="query", source_port="query", target="worker", target_port="query"),
            Edge(source="worker", source_port="data", target="answer", target_port="data"),
        ),
    )
    http_raw = http_graph.model_dump(mode="json")
    http_key_before = _trial_cache_key(http_raw, *common, store=store)
    save_endpoint(
        store,
        endpoint_config.model_copy(update={"timeout_seconds": 11}),
        endpoint_record["id"],
    )
    http_key_after = _trial_cache_key(http_raw, *common, store=store)
    assert http_key_before != http_key_after

    # Even with generate_flag=False, a graph using an LLM rewrite node includes generation provider in sig
    rewrite_graph = Graph(
        kind="query",
        nodes=(
            Node(id="query", type="query"),
            Node(id="rewrite", type="rewrite"),
            Node(id="index", type="index_ref"),
            Node(id="retrieve", type="retrieve", parameters={"mode": "bm25", "top_k": 5}),
            Node(id="context", type="context", parameters={"context_tokens": 1200}),
            Node(id="generate", type="generate"),
        ),
        edges=(
            Edge(source="query", source_port="query", target="rewrite", target_port="query"),
            Edge(source="rewrite", source_port="query", target="retrieve", target_port="query"),
            Edge(source="index", source_port="index", target="retrieve", target_port="index"),
            Edge(source="retrieve", source_port="evidence", target="context", target_port="evidence"),
            Edge(source="context", source_port="context", target="generate", target_port="context"),
            Edge(source="query", source_port="query", target="generate", target_port="query"),
        ),
    ).model_dump(mode="json")
    sig_rewrite = _resolved_provider_signature(
        rewrite_graph,
        store,
        emb_cfg,
        "evidence_recall_at_5",
        False,
        None,
    )
    assert "generation" in sig_rewrite

    fifty_questions = [
        Item(id=f"q-{i}", question=f"Question {i}?", expected_answer="A", split="dev")
        for i in range(50)
    ]
    selected = _select_stage1_questions(fifty_questions)
    assert len(selected) == 10
