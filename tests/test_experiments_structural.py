import json
import time
from types import SimpleNamespace

from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.datasets import DatasetRequest, Item
from raglab.datasets import save as save_dataset
from raglab.graphs import Edge, Graph, Node, default_graphs
from raglab.models import RetrievalConfig


def _poll_experiment(client: TestClient, identifier: str, timeout: float = 15.0) -> dict:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        resp = client.get(f"/api/experiments/{identifier}")
        assert resp.status_code == 200, resp.text
        body = resp.json()
        if body["status"] != "running":
            return body
        time.sleep(0.05)
    raise AssertionError("Esperimento non terminato entro il timeout")


class _StubGenerator:
    config = SimpleNamespace(model="stub/local", provider_id="ollama")

    def complete_json(self, system_prompt, payload):
        text = json.dumps(payload, ensure_ascii=False)
        if (
            "PASSAGGI" in text
            or "documents" in text
            or "candidates" in text
            or "rerank" in system_prompt.lower()
        ):
            return json.dumps({"scores": [{"id": "0", "score": 0.9}, {"id": "1", "score": 0.4}]}), {
                "requests_attempted": 1,
                "cost": 0.0,
            }
        if "ipotetic" in system_prompt.lower() or "passage" in system_prompt.lower():
            return json.dumps({"passages": ["Raise HTTPException with status_code."]}), {
                "requests_attempted": 1,
                "cost": 0.0,
            }
        if "varianti" in system_prompt.lower() or "queries" in system_prompt.lower():
            return json.dumps({"queries": ["HTTPException BackgroundTasks"]}), {
                "requests_attempted": 1,
                "cost": 0.0,
            }
        return json.dumps(
            {
                "rewritten_query": "HTTPException BackgroundTasks",
                "ambiguous": False,
                "clarification": "",
                "answer": "Raise HTTPException [S1].",
                "citations": ["S1"],
                "abstained": False,
            }
        ), {"requests_attempted": 1, "cost": 0.0}


def _make_dataset(lab):
    index, store, _, _ = lab
    doc = next(d for d in index.documents if d.name == "errors.md")
    quote = doc.text[doc.text.index("Raise HTTPException") :].strip()
    questions = [
        Item(
            id=f"q-{i}",
            question="HTTPException BackgroundTasks",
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
    return save_dataset(store, DatasetRequest(name="Structural DS", index_id=index.id, questions=questions))


def _passthrough_graph():
    return Graph(
        kind="query",
        nodes=(
            Node(id="query", type="query"),
            Node(id="index", type="index_ref"),
            Node(id="rewrite", type="rewrite", parameters={"mode": "contextual"}),
            Node(id="multi_query", type="multi_query", parameters={"count": 2, "include_original": True}),
            Node(id="retrieve", type="retrieve", parameters={"mode": "bm25", "top_k": 4}),
            Node(id="rerank", type="rerank", parameters={"mode": "llm_rerank", "top_k": 3}),
            Node(id="context", type="context", parameters={"context_tokens": 1200}),
            Node(id="generate", type="generate"),
        ),
        edges=(
            Edge(source="query", source_port="query", target="rewrite", target_port="query"),
            Edge(source="rewrite", source_port="query", target="multi_query", target_port="query"),
            Edge(source="multi_query", source_port="query", target="retrieve", target_port="query"),
            Edge(source="index", source_port="index", target="retrieve", target_port="index"),
            Edge(source="retrieve", source_port="evidence", target="rerank", target_port="evidence"),
            Edge(source="query", source_port="query", target="rerank", target_port="query"),
            Edge(source="rerank", source_port="evidence", target="context", target_port="evidence"),
            Edge(source="context", source_port="context", target="generate", target_port="context"),
            Edge(source="query", source_port="query", target="generate", target_port="query"),
        ),
        layout={
            "query": {"x": 0, "y": 0},
            "rewrite": {"x": 100, "y": 0},
            "multi_query": {"x": 200, "y": 0},
            "retrieve": {"x": 300, "y": 0},
            "rerank": {"x": 400, "y": 0},
            "context": {"x": 500, "y": 0},
            "generate": {"x": 600, "y": 0},
        },
    )


def test_passthrough_toggles_rewire_cleanly_and_skip_child_axes(lab):
    index, store, counter, _ = lab
    store.activate_index(index.id)
    dataset = _make_dataset(lab)
    graph = _passthrough_graph()
    app = create_app(
        store.root,
        counter=counter,
        generator=_StubGenerator(),
        task_generator=_StubGenerator(),
    )
    client = TestClient(app)

    # Naive product would be 2 * 2 * 2 * 2 = 16 (> max_variants=13 if child axis wasn't skipped!),
    # skipping rerank.top_k when rerank=False yields (8 + 4) = 12 combinations (+ baseline).
    payload = {
        "name": "Structural toggles",
        "mode": "single_graph",
        "index_id": index.id,
        "dataset_id": dataset["id"],
        "graph": graph.model_dump(mode="json"),
        "axes": [
            {"node_id": "rerank", "field": "top_k", "values": [2, 3]},
            {"node_id": "retrieve", "field": "top_k", "values": [3, 5]},
        ],
        "structural_toggles": [
            {"node_id": "rewrite", "values": [True, False]},
            {"node_id": "rerank", "values": [True, False]},
            {"node_id": "multi_query", "values": [False]},
        ],
        "objective": "evidence_recall_at_5",
        "max_variants": 13,
        "validate_test": False,
    }
    plan_resp = client.post("/api/experiments/plan", json=payload)
    assert plan_resp.status_code == 200, plan_resp.text
    plan_data = plan_resp.json()
    assert plan_data["can_run"] is True
    # 12 combinations deduplicated with baseline -> <= 13 variants, with zero duplicate OFF combos
    assert plan_data["variant_count"] <= 13

    start_resp = client.post("/api/experiments", json=payload)
    assert start_resp.status_code == 200, start_resp.text
    report = _poll_experiment(client, start_resp.json()["id"])
    assert report["status"] == "completed", report

    def _is_disabled(variant, node_id):
        return any(
            c["node_id"] == node_id and c["field"] == "__enabled__" and c["value"] is False
            for c in variant["changes"]
        )

    off_both = next(
        v
        for v in report["variants"]
        if _is_disabled(v, "rerank") and _is_disabled(v, "rewrite")
    )
    node_ids = {n["id"] for n in off_both["graph"]["nodes"]}
    assert "rerank" not in node_ids
    assert "rewrite" not in node_ids
    assert "multi_query" not in node_ids
    assert any(
        e["source"] == "retrieve" and e["target"] == "context" and e["target_port"] == "evidence"
        for e in off_both["graph"]["edges"]
    )
    assert any(
        e["source"] == "query" and e["target"] == "retrieve" and e["target_port"] == "query"
        for e in off_both["graph"]["edges"]
    )
    assert all(e["source"] != "rerank" and e["target"] != "rerank" for e in off_both["graph"]["edges"])
    assert "rerank" not in off_both["graph"].get("layout", {})
    assert not any(
        c["node_id"] == "rerank" and c["field"] == "top_k" for c in off_both["changes"]
    )


def test_multigraph_mode_validation_execution_and_flexible_apply(lab):
    index, store, counter, _ = lab
    store.activate_index(index.id)
    dataset = _make_dataset(lab)
    graph_small = default_graphs(index.chunk_config, RetrievalConfig(top_k=1))[1]
    graph_big = default_graphs(index.chunk_config, RetrievalConfig(top_k=5))[1]
    graph_big = graph_big.model_copy(
        update={
            "layout": {"query": {"x": 11, "y": 22}, "retrieve": {"x": 220, "y": 44}},
        }
    )

    app = create_app(store.root, counter=counter)
    client = TestClient(app)

    bad = {
        "name": "Invalid multi",
        "mode": "multi_graph",
        "index_id": index.id,
        "dataset_id": dataset["id"],
        "graph": graph_small.model_dump(mode="json"),
        "candidate_graphs": [{"name": "Only one", "graph": graph_small.model_dump(mode="json")}],
    }
    assert client.post("/api/experiments/plan", json=bad).status_code == 422

    bad_with_axes = {
        **bad,
        "candidate_graphs": [
            {"name": "Top-1", "graph": graph_small.model_dump(mode="json")},
            {"name": "Top-5", "graph": graph_big.model_dump(mode="json")},
        ],
        "axes": [{"node_id": "retrieve", "field": "top_k", "values": [2, 3]}],
    }
    assert client.post("/api/experiments/plan", json=bad_with_axes).status_code == 422

    good = {
        "name": "Compare topologies",
        "mode": "multi_graph",
        "index_id": index.id,
        "dataset_id": dataset["id"],
        "graph": graph_small.model_dump(mode="json"),
        "candidate_graphs": [
            {"id": "saved-1", "name": "Top-1", "graph": graph_small.model_dump(mode="json")},
            {"id": "saved-2", "name": "Top-5", "graph": graph_big.model_dump(mode="json")},
        ],
        "objective": "evidence_recall_at_5",
        "max_api_calls": 0,
    }
    plan_resp = client.post("/api/experiments/plan", json=good)
    assert plan_resp.status_code == 200, plan_resp.text
    assert plan_resp.json()["variant_count"] == 2

    start_resp = client.post("/api/experiments", json=good)
    assert start_resp.status_code == 200, start_resp.text
    exp_id = start_resp.json()["id"]
    report = _poll_experiment(client, exp_id)
    assert report["status"] == "completed", report
    assert [v["id"] for v in report["variants"]] == ["baseline", "g-1"]
    assert report["variants"][1]["label"] == "Top-5"
    assert report["best"]["variant_id"] == "g-1"

    # Apply non-winner ("baseline") explicitly while current canvas has drifted!
    drifted_canvas = graph_small.model_dump(mode="json")
    next(n for n in drifted_canvas["nodes"] if n["id"] == "retrieve")["parameters"]["top_k"] = 9
    apply_resp = client.post(
        f"/api/experiments/{exp_id}/apply",
        json={"graph": drifted_canvas, "variant_id": "baseline"},
    )
    assert apply_resp.status_code == 200, apply_resp.text
    applied = apply_resp.json()
    assert applied["variant_id"] == "baseline"
    assert applied["drifted"] is True
    assert next(n for n in applied["graph"]["nodes"] if n["id"] == "retrieve")["parameters"]["top_k"] == 1

    # Apply g-1 (best) preserves target layout in multi_graph mode
    apply_winner = client.post(
        f"/api/experiments/{exp_id}/apply",
        json={"graph": graph_small.model_dump(mode="json")},
    )
    assert apply_winner.status_code == 200, apply_winner.text
    winner_body = apply_winner.json()
    assert winner_body["variant_id"] == "g-1"
    assert winner_body["drifted"] is False
    assert winner_body["graph"]["layout"]["retrieve"] == {"x": 220, "y": 44}

    # Backwards compatibility: /recommendation still rejects drifted canvas with 409
    assert client.post(f"/api/experiments/{exp_id}/recommendation", json=drifted_canvas).status_code == 409
