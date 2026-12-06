import json
import time
from types import SimpleNamespace

from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.datasets import DatasetRequest, Item
from raglab.datasets import save as save_dataset
from raglab.generation import GenerationResult
from raglab.graphs import Edge, Graph, Node
from raglab.models import Answer, Hit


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


def _make_dataset(lab):
    index, store, _, _ = lab
    doc = next(d for d in index.documents if d.name == "errors.md")
    quote = doc.text[doc.text.index("Raise HTTPException") :].strip()
    questions = [
        Item(
            id=f"q-{i}",
            question=f"HTTPException BackgroundTasks {i}",
            expected_answer="Raise HTTPException with status_code.",
            split=split,
            sources=[
                {"document_name": doc.name, "quote": quote},
                {
                    "document_name": "background.md",
                    "quote": "Use BackgroundTasks to schedule small background tasks.",
                },
            ],
        )
        for i, split in enumerate(["dev", "dev", "test"], 1)
    ]
    return save_dataset(store, DatasetRequest(name="Constraints DS", index_id=index.id, questions=questions))


def _graph_with_rerank(*, instruction: str | None = None):
    params: dict = {"mode": "llm_rerank", "top_k": 2}
    if instruction is not None:
        params["instruction"] = instruction
    return Graph(
        kind="query",
        nodes=(
            Node(id="query", type="query"),
            Node(id="index", type="index_ref"),
            Node(id="retrieve", type="retrieve", parameters={"mode": "bm25", "top_k": 5}),
            Node(id="rerank", type="rerank", parameters=params),
            Node(id="context", type="context", parameters={"context_tokens": 1200}),
            Node(id="generate", type="generate"),
        ),
        edges=(
            Edge(source="query", source_port="query", target="retrieve", target_port="query"),
            Edge(source="index", source_port="index", target="retrieve", target_port="index"),
            Edge(source="retrieve", source_port="evidence", target="rerank", target_port="evidence"),
            Edge(source="query", source_port="query", target="rerank", target_port="query"),
            Edge(source="rerank", source_port="evidence", target="context", target_port="evidence"),
            Edge(source="context", source_port="context", target="generate", target_port="context"),
            Edge(source="query", source_port="query", target="generate", target_port="query"),
        ),
    )


def test_constraints_filter_high_score_variant_and_unknown_cost(lab):
    index, store, counter, _ = lab
    store.activate_index(index.id)
    dataset = _make_dataset(lab)
    graph = _graph_with_rerank()

    class _TimedGen:
        config = SimpleNamespace(model="stub/gen", provider_id="ollama")

        def generate(self, question, context, citations):
            diag = {"requests_attempted": 1, "cost": 0.001, "request": {}, "usage": {}}
            return GenerationResult(
                answer=Answer(text="Raise HTTPException [S1].", citations=citations[:1], abstained=False),
                usage={},
                provider_id="ollama",
                response_model="stub/gen",
                request={},
                raw_content="{}",
                diagnostics=diag,
            )

        def complete_json(self, system_prompt, payload):
            return json.dumps(
                {"answer": "Raise HTTPException [S1].", "citations": ["S1"], "abstained": False}
            ), {
                "requests_attempted": 1,
                "cost": 0.001,
            }

    class _TimedRerank:
        config = SimpleNamespace(model="stub/rerank", provider_id="ollama")

        def rank(self, question, hits: list[Hit], config):
            time.sleep(0.08)
            return hits[:2], {"requests_attempted": 1, "cost": 0.05}

    class _ScoreByCitationJudge:
        config = SimpleNamespace(model="stub/judge", provider_id="ollama")

        def complete_json(self, system_prompt, payload):
            ctx = payload.get("CONTEXT") or ""
            is_two_docs = "BackgroundTasks" in ctx and "HTTPException" in ctx
            score_val = 1.0 if is_two_docs else 0.5
            grade = {"score": score_val, "explanation": "Ok"}
            return json.dumps(
                {
                    "faithfulness": grade,
                    "answer_relevance": grade,
                    "answer_correctness": grade,
                }
            ), {"requests_attempted": 1, "cost": 0.0}

    app = create_app(
        store.root,
        counter=counter,
        generator=_TimedGen(),
        task_generator=_TimedGen(),
        judge_generator=_ScoreByCitationJudge(),
        reranker=_TimedRerank(),
    )
    client = TestClient(app)

    payload = {
        "name": "Latency constraint",
        "index_id": index.id,
        "dataset_id": dataset["id"],
        "graph": graph.model_dump(mode="json"),
        "axes": [{"node_id": "context", "field": "evidence_top_k", "values": [2]}],
        "structural_toggles": [{"node_id": "rerank", "values": [True, False]}],
        "objective": "answer_correctness",
        "constraints": {"max_mean_ms": 50.0, "max_cost_usd": 0.01, "max_error_rate": 0.0},
        "validate_test": False,
        "ignore_cache": True,
    }
    report = _poll_experiment(client, client.post("/api/experiments", json=payload).json()["id"])
    assert report["status"] == "completed", report
    # baseline has rerank ON (slow > 60ms and cost 0.051 > 0.01), so it must be excluded!
    assert report["best"] is not None, {
        "no_winner_reason": report.get("no_winner_reason"),
        "variants": [
            {
                "id": v["id"],
                "summary": v.get("summary"),
                "violations": v.get("constraint_violations"),
                "error": v.get("error"),
            }
            for v in report["variants"]
        ],
    }
    assert report["best"]["variant_id"] != "baseline"
    baseline = next(v for v in report["variants"] if v["id"] == "baseline")
    assert baseline["constraints_passed"] is False
    assert "max_mean_ms" in baseline["constraint_violations"]
    assert "max_cost_usd" in baseline["constraint_violations"]

    # Unknown cost fails max_cost_usd constraint!
    class _UnknownCostGen:
        config = SimpleNamespace(model="stub/gen", provider_id="openrouter")

        def generate(self, question, context, citations):
            diag = {"requests_attempted": 1, "cost": None, "request": {}, "usage": {}}
            return GenerationResult(
                answer=Answer(text="Raise HTTPException [S1].", citations=citations[:1], abstained=False),
                usage={},
                provider_id="openrouter",
                response_model="stub/gen",
                request={},
                raw_content="{}",
                diagnostics=diag,
            )

        def complete_json(self, system_prompt, payload):
            return json.dumps(
                {"answer": "Raise HTTPException [S1].", "citations": ["S1"], "abstained": False}
            ), {"requests_attempted": 1, "cost": None}

    app_unknown = create_app(
        store.root,
        counter=counter,
        generator=_UnknownCostGen(),
        judge_generator=_ScoreByCitationJudge(),
    )
    client_unknown = TestClient(app_unknown)
    simple_graph = {
        "schema_version": 1,
        "kind": "query",
        "nodes": [
            {"id": "query", "type": "query", "parameters": {}},
            {"id": "index", "type": "index_ref", "parameters": {}},
            {"id": "retrieve", "type": "retrieve", "parameters": {"mode": "bm25", "top_k": 2}},
            {"id": "context", "type": "context", "parameters": {"context_tokens": 1200}},
            {"id": "generate", "type": "generate", "parameters": {}},
        ],
        "edges": [
            {"source": "query", "source_port": "query", "target": "retrieve", "target_port": "query"},
            {"source": "index", "source_port": "index", "target": "retrieve", "target_port": "index"},
            {"source": "retrieve", "source_port": "evidence", "target": "context", "target_port": "evidence"},
            {"source": "context", "source_port": "context", "target": "generate", "target_port": "context"},
            {"source": "query", "source_port": "query", "target": "generate", "target_port": "query"},
        ],
    }
    res_unknown = _poll_experiment(
        client_unknown,
        client_unknown.post(
            "/api/experiments",
            json={
                "name": "Unknown cost fails budget",
                "index_id": index.id,
                "dataset_id": dataset["id"],
                "graph": simple_graph,
                "axes": [{"node_id": "retrieve", "field": "top_k", "values": [3]}],
                "objective": "answer_correctness",
                "constraints": {"max_cost_usd": 0.05},
                "ignore_cache": True,
                "validate_test": False,
            },
        ).json()["id"],
    )
    assert res_unknown["best"] is None
    assert res_unknown["no_winner_reason"]
    assert res_unknown["constraint_summary"]["excluded_by"]["max_cost_usd"] >= 2


def test_all_violate_constraints_returns_no_winner_and_pareto_frontier(lab):
    index, store, counter, _ = lab
    store.activate_index(index.id)
    dataset = _make_dataset(lab)
    graph = _graph_with_rerank(instruction="fast")

    class _ParetoGen:
        config = SimpleNamespace(model="stub/gen", provider_id="ollama")

        def generate(self, question, context, citations):
            diag = {"requests_attempted": 1, "cost": 0.001, "request": {}, "usage": {}}
            return GenerationResult(
                answer=Answer(text="Raise HTTPException [S1].", citations=citations[:1], abstained=False),
                usage={},
                provider_id="ollama",
                response_model="stub/gen",
                request={},
                raw_content="{}",
                diagnostics=diag,
            )

        def complete_json(self, system_prompt, payload):
            if "rerank" in system_prompt.lower() or "passaggi" in json.dumps(payload).lower():
                return json.dumps({"scores": [{"id": "0", "score": 0.9}, {"id": "1", "score": 0.8}]}), {
                    "requests_attempted": 1,
                    "cost": 0.02,
                }
            return json.dumps(
                {"answer": "Raise HTTPException [S1].", "citations": ["S1"], "abstained": False}
            ), {"requests_attempted": 1, "cost": 0.001}

    class _MultiRerank:
        config = SimpleNamespace(model="stub/rerank", provider_id="ollama")

        def rank(self, question, hits: list[Hit], config):
            if config.top_k >= 2 and config.instruction != "slow_low":
                time.sleep(0.05)
                return hits[:2], {"requests_attempted": 1, "cost": 0.02}
            if config.instruction == "slow_low":
                time.sleep(0.08)
                return hits[:1], {"requests_attempted": 1, "cost": 0.03}
            return hits[:1], {"requests_attempted": 1, "cost": 0.0}

    app = create_app(
        store.root,
        counter=counter,
        generator=_ParetoGen(),
        task_generator=_ParetoGen(),
        reranker=_MultiRerank(),
    )
    client = TestClient(app)

    # Variants:
    # A (top_k=2, fast -> score=1.0, mean_ms>=50, cost=0.02) -> Pareto
    # B (top_k=1, fast -> score=0.5, fast, cost=0.0) -> Pareto
    # C (top_k=1, slow_low -> score=0.5, slow>=80ms, cost=0.03) -> Dominated by B -> NOT Pareto
    pareto_payload = {
        "name": "Pareto & strict failure",
        "index_id": index.id,
        "dataset_id": dataset["id"],
        "graph": graph.model_dump(mode="json"),
        "axes": [
            {"node_id": "rerank", "field": "top_k", "values": [1, 2]},
            {"node_id": "rerank", "field": "instruction", "values": ["fast", "slow_low"]},
        ],
        "objective": "context_evidence_recall",
        "constraints": {"max_mean_ms": 0.01},  # impossible latency -> ALL excluded!
        "validate_test": False,
        "ignore_cache": True,
    }
    # Force retrieval + context_evidence_recall (no generate, hits reranker directly)
    start = client.post("/api/experiments", json=pareto_payload)
    assert start.status_code == 200, start.text
    exp_id = start.json()["id"]
    report = _poll_experiment(client, exp_id)
    assert report["status"] == "completed", report
    assert report["best"] is None
    assert report["no_winner_reason"]
    assert report["constraint_summary"]["excluded_by"]["max_mean_ms"] >= 3
    assert all(v["constraints_passed"] is False for v in report["variants"] if not v.get("error"))

    # Even with best=None, applying an explicit variant_id succeeds!
    apply_default = client.post(
        f"/api/experiments/{exp_id}/apply",
        json={"graph": graph.model_dump(mode="json")},
    )
    assert apply_default.status_code == 409
    manual_apply = client.post(
        f"/api/experiments/{exp_id}/apply",
        json={"graph": graph.model_dump(mode="json"), "variant_id": "baseline"},
    )
    assert manual_apply.status_code == 200, manual_apply.text

    # Pareto checks: baseline (top_k=2, fast) and fast (top_k=1, fast) are Pareto;
    # slow_low (top_k=1, slow_low, >=80ms, cost=0.03) is dominated -> pareto=False!
    baseline = next(v for v in report["variants"] if v["id"] == "baseline")
    fast = next(
        v
        for v in report["variants"]
        if any(c["field"] == "instruction" and c["value"] == "fast" for c in v["changes"])
        and any(c["field"] == "top_k" and c["value"] == 1 for c in v["changes"])
    )
    slow_low = next(
        v
        for v in report["variants"]
        if any(c["field"] == "instruction" and c["value"] == "slow_low" for c in v["changes"])
        and any(c["field"] == "top_k" and c["value"] == 1 for c in v["changes"])
    )
    assert baseline["pareto"] is True
    assert fast["pareto"] is True
    assert slow_low["pareto"] is False


def test_max_error_rate_constraint_excludes_when_zero_and_admits_when_relaxed(lab):
    index, store, counter, _ = lab
    doc = next(d for d in index.documents if d.name == "errors.md")
    quote = doc.text[doc.text.index("Raise HTTPException") :].strip()
    dataset = save_dataset(
        store,
        DatasetRequest(
            name="Error Rate DS",
            index_id=index.id,
            questions=[
                Item(
                    id="q-ok",
                    question="HTTPException ok",
                    expected_answer="Raise HTTPException.",
                    split="dev",
                    sources=[{"document_name": doc.name, "quote": quote}],
                ),
                Item(
                    id="q-fail",
                    question="FAIL_JUDGE_CALL",
                    expected_answer="Raise HTTPException.",
                    split="dev",
                    sources=[{"document_name": doc.name, "quote": quote}],
                ),
            ],
        ),
    )

    class _StubGen:
        config = SimpleNamespace(model="stub/gen", provider_id="ollama")

        def generate(self, question, context, citations):
            return GenerationResult(
                answer=Answer(text="Raise HTTPException [S1].", citations=citations[:1], abstained=False),
                usage={},
                provider_id="ollama",
                response_model="stub/gen",
                request={},
                raw_content="{}",
                diagnostics={"requests_attempted": 1, "cost": 0.0, "request": {}, "usage": {}},
            )

    class _PartialFailJudge:
        def __init__(self):
            self.config = SimpleNamespace(
                provider_id="local",
                base_url="http://127.0.0.1:11434/v1",
                model="stub",
            )

        def complete_json(self, system_prompt, payload):
            question_text = str(payload)
            if "FAIL_JUDGE_CALL" in question_text:
                # Return invalid JSON payload so judge_answer marks status="failed" and score=None
                return "{invalid-json", {"requests_attempted": 1, "cost": 0.0}
            grade = {"score": 1.0, "explanation": "ok"}
            return json.dumps(
                {
                    "faithfulness": grade,
                    "answer_relevance": grade,
                    "answer_correctness": grade,
                }
            ), {"requests_attempted": 1, "cost": 0.0}

    graph = Graph(
        kind="query",
        nodes=(
            Node(id="query", type="query"),
            Node(id="index", type="index_ref"),
            Node(id="retrieve", type="retrieve", parameters={"mode": "bm25", "top_k": 5}),
            Node(id="context", type="context", parameters={"context_tokens": 1200}),
            Node(id="generate", type="generate"),
        ),
        edges=(
            Edge(source="query", source_port="query", target="retrieve", target_port="query"),
            Edge(source="index", source_port="index", target="retrieve", target_port="index"),
            Edge(source="retrieve", source_port="evidence", target="context", target_port="evidence"),
            Edge(source="context", source_port="context", target="generate", target_port="context"),
            Edge(source="query", source_port="query", target="generate", target_port="query"),
        ),
    )
    app = create_app(
        store.root,
        counter=counter,
        generator=_StubGen(),
        judge_generator=_PartialFailJudge(),
    )
    client = TestClient(app)

    strict_payload = {
        "name": "Error rate 0.0",
        "index_id": index.id,
        "dataset_id": dataset["id"],
        "graph": graph.model_dump(mode="json"),
        "axes": [{"node_id": "retrieve", "field": "top_k", "values": [4]}],
        "objective": "answer_correctness",
        "constraints": {"max_error_rate": 0.0},
        "validate_test": False,
        "ignore_cache": True,
    }
    strict_res = _poll_experiment(client, client.post("/api/experiments", json=strict_payload).json()["id"])
    assert strict_res["status"] == "completed", strict_res
    assert strict_res["best"] is None
    assert strict_res["constraint_summary"]["excluded_by"]["max_error_rate"] >= 2
    assert all(
        v["summary"]["error_rate"] == 0.5 and "max_error_rate" in v["constraint_violations"]
        for v in strict_res["variants"]
    )

    relaxed_payload = {
        **strict_payload,
        "name": "Error rate 0.5",
        "constraints": {"max_error_rate": 0.5},
    }
    relaxed_res = _poll_experiment(client, client.post("/api/experiments", json=relaxed_payload).json()["id"])
    assert relaxed_res["status"] == "completed", relaxed_res
    assert relaxed_res["best"] is not None
    assert relaxed_res["constraint_summary"]["excluded_by"]["max_error_rate"] == 0
