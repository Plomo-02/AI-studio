import json
import threading
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from raglab.agent_tools import Connection, save_connection
from raglab.api import create_app
from raglab.datasets import DatasetRequest, ImportRequest, Item, import_rows, load, save, summary
from raglab.embeddings import EmbeddingConfig
from raglab.endpoint_tools import EndpointTool, save_endpoint
from raglab.experiments import Axis, SearchRequest, plan, search
from raglab.graphs import Edge, Graph, Node, default_graphs
from raglab.models import RetrievalConfig
from raglab.technical_export import ExportRequest, technical_document


def make_dataset(lab):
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
        for i, split in enumerate(["dev", "dev", "test"], 1)
    ]
    return save(store, DatasetRequest(name="Errors", index_id=index.id, questions=questions))


def request_for(lab, **extra):
    index, _, _, _ = lab
    graph = default_graphs(index.chunk_config, RetrievalConfig(top_k=1))[1]
    return SearchRequest(
        index_id=index.id,
        dataset_id=make_dataset(lab)["id"],
        graph=graph,
        axes=[Axis(node_id="retrieve", field="top_k", values=[1, 2, 3])],
        max_api_calls=0,
        **extra,
    )


def test_dataset_quotes_are_bound_to_canonical_documents(lab):
    index, store, _, _ = lab
    value = make_dataset(lab)
    item = Item.model_validate(value["questions"][0])
    source = item.evidence_sets[0][0]
    document = next(d for d in index.documents if d.id == source.document_id)
    assert document.text[source.start : source.end].startswith("Raise HTTPException")
    assert summary(value)["dev_count"] == 2
    assert summary(value)["test_count"] == 1
    assert load(store, value["id"], index)["id"] == value["id"]


@pytest.mark.parametrize(
    "sources,reason",
    [
        ([{"document_name": "missing.md", "quote": "missing"}], "document"),
        ([{"document_name": "errors.md", "quote": "not in document"}], "quoted passage"),
        ([{"document_name": "errors.md", "quote": "HTTP"}], "ambiguous"),
    ],
)
def test_dataset_rejects_wrong_or_ambiguous_annotations(lab, sources, reason):
    index, store, _, _ = lab
    with pytest.raises(ValueError, match=reason):
        save(
            store,
            DatasetRequest(
                name="Bad", index_id=index.id, questions=[Item(id="q", question="Q", sources=sources)]
            ),
        )


def test_import_csv_json_and_questions_without_gold_sources(lab):
    index, store, _, _ = lab
    csv = (
        "question,expected_answer,document_name,quote,split,answerable\n"
        "How?,Answer,errors.md,Raise HTTPException to return an HTTP error.,dev,true\n"
        "Unknown?,No answer,,,test,false\n"
    )
    rows = import_rows(ImportRequest(name="CSV", index_id=index.id, format="csv", content=csv))
    value = save(store, DatasetRequest(name="CSV", index_id=index.id, questions=rows))
    assert summary(value)["annotated_count"] == 1
    assert not value["questions"][1]["answerable"]
    imported = import_rows(
        ImportRequest(
            name="JSON",
            index_id=index.id,
            content=json.dumps({"questions": [{"question": "Q", "expected_answer": "A"}]}),
        )
    )
    assert imported[0].reference() is None
    assert imported[0].expected_answer == "A"


def test_search_evaluates_full_grid_and_separate_holdout_without_applying(lab):
    index, store, counter, _ = lab
    store.activate_index(index.id)
    body = request_for(lab)
    overview, candidates, dev, test = plan(body, store, EmbeddingConfig())
    assert len(dev) == 2 and len(test) == 1
    assert overview["max_api_calls_estimate"] == 0
    report = search(body, store, counter, EmbeddingConfig())
    assert report["status"] == "completed", report.get("error")
    assert len(report["variants"]) == len(candidates) == 3
    assert report["best"]["score"] == 1
    assert report["best"]["improvement"] > 0
    assert len(report["holdout"]) == 2
    assert all(row["question_id"] != "q-3" for v in report["variants"] for row in v["rows"])
    assert all(row["question_id"] == "q-3" for v in report["holdout"] for row in v["rows"])
    assert report["budget"]["requests_reserved"] == 0
    assert store.load_index().id == index.id
    assert next(n for n in body.graph.nodes if n.id == "retrieve").parameters["top_k"] == 1


def test_fixed_evaluation_k_and_invalid_candidates_never_win(lab):
    _, store, counter, _ = lab
    body = request_for(lab).model_copy(
        update={
            "objective": "precision_at_k",
            "evaluation_k": 3,
            "axes": [Axis(node_id="retrieve", field="top_k", values=[0, 3])],
        }
    )
    report = search(body, store, counter, EmbeddingConfig())
    invalid = next(v for v in report["variants"] if v.get("error"))
    assert invalid["summary"]["score"] is None and "rank" not in invalid
    assert all(r["quality"]["k"] == 3 for v in report["variants"] for r in v["rows"])


def test_grid_limits_and_dev_split_are_required(lab):
    _, store, _, _ = lab
    body = request_for(lab)
    with pytest.raises(ValueError, match="combinations"):
        plan(body.model_copy(update={"max_variants": 2}), store, EmbeddingConfig())
    with pytest.raises(ValueError, match="twice"):
        plan(body.model_copy(update={"axes": [body.axes[0], body.axes[0]]}), store, EmbeddingConfig())
    with pytest.raises(ValueError, match="runs estimated"):
        plan(body.model_copy(update={"max_runs": 1}), store, EmbeddingConfig())


def test_chunking_grid_keeps_original_index_active(lab):
    index, store, counter, _ = lab
    store.activate_index(index.id)
    body = request_for(lab).model_copy(
        update={"axes": [Axis(node_id="index", field="chunking.max_tokens", values=[8, 24])]}
    )
    report = search(body, store, counter, EmbeddingConfig())
    assert report["status"] == "completed", report.get("error")
    assert store.load_index().id == index.id
    snapshots = [
        next(n for n in v["graph"]["nodes"] if n["type"] == "index_ref")["parameters"].get("index_id")
        for v in report["variants"][1:]
    ]
    assert all(identifier and identifier != index.id for identifier in snapshots)
    assert all(store.load_index(identifier).documents == index.documents for identifier in snapshots)


class Agent:
    def __init__(self):
        self.calls = 0

    def complete_json(self, system, payload):
        self.calls += 1
        return json.dumps({"action": "final", "answer": "A", "citations": [], "abstained": False}), {
            "requests_attempted": 1,
            "cost": 0,
        }


class Judge:
    config = SimpleNamespace(model="test/judge")

    def __init__(self):
        self.calls = 0

    def complete_json(self, system, payload):
        self.calls += 1
        grade = {"score": 1, "explanation": "OK"}
        return json.dumps(
            {key: grade for key in ["faithfulness", "answer_relevance", "answer_correctness"]}
        ), {"requests_attempted": 1, "cost": 0}


def agent_request(lab):
    index, _, _, _ = lab
    graph = Graph(
        kind="query",
        result_node="a",
        nodes=(Node(id="q", type="query"), Node(id="a", type="agent", parameters={"max_steps": 1})),
        edges=(Edge(source="q", source_port="query", target="a", target_port="query"),),
    )
    return SearchRequest(
        index_id=index.id,
        dataset_id=make_dataset(lab)["id"],
        graph=graph,
        axes=[Axis(node_id="a", field="max_steps", values=[1, 2])],
        objective="answer_correctness",
        validate_test=False,
    )


def test_shared_budget_stops_before_next_agent_or_judge_call(lab):
    _, store, counter, _ = lab
    agent, judge = Agent(), Judge()
    body = agent_request(lab).model_copy(update={"max_api_calls": 3})
    report = search(body, store, counter, EmbeddingConfig(), task_generator=agent, judge_generator=judge)
    assert report["status"] == "budget_exhausted", report.get("error")
    assert agent.calls + judge.calls == report["budget"]["requests_reserved"] == 3
    assert report["best"] is None


def test_judged_search_references_and_costs_are_saved(lab):
    _, store, counter, _ = lab
    agent, judge = Agent(), Judge()
    report = search(
        agent_request(lab), store, counter, EmbeddingConfig(), task_generator=agent, judge_generator=judge
    )
    assert report["status"] == "completed", report.get("error")
    assert report["best"]["variant_id"] == "baseline"
    assert report["best"]["score"] == 1
    run = report["variants"][0]["rows"][0]["run_id"]
    assert store.load_judgment(run)["reference_available"]
    assert store.load_web_metadata(run)["benchmark"]["id"] == "q-1"


def test_api_search_apply_guard_history_and_account_isolation(lab):
    _, store, counter, _ = lab
    client = TestClient(create_app(store.root, counter=counter))
    body = request_for(lab)
    response = client.post("/api/experiments", json=body.model_dump(mode="json"))
    assert response.status_code == 200, response.text
    identifier = response.json()["id"]
    for _ in range(300):
        report = client.get(f"/api/experiments/{identifier}").json()
        if report["status"] != "running":
            break
        time.sleep(0.01)
    assert report["status"] == "completed", report.get("error")
    applied = client.post(
        f"/api/experiments/{identifier}/recommendation", json=body.graph.model_dump(mode="json")
    )
    assert applied.status_code == 200, applied.text
    changed = body.graph.model_dump(mode="json")
    next(n for n in changed["nodes"] if n["type"] == "retrieve")["parameters"]["top_k"] = 8
    assert client.post(f"/api/experiments/{identifier}/recommendation", json=changed).status_code == 409
    other = TestClient(create_app(store.root.parent / "other", counter=counter))
    assert other.get(f"/api/experiments/{identifier}").status_code == 404
    assert other.get(f"/api/datasets/{body.dataset_id}").status_code == 404


def test_cancel_releases_pipeline_lock_and_retains_completed_work(lab):
    index, store, counter, _ = lab
    entered, released = threading.Event(), threading.Event()

    class Blocking(Agent):
        def complete_json(self, system, payload):
            entered.set()
            assert released.wait(5)
            return super().complete_json(system, payload)

    client = TestClient(
        create_app(store.root, counter=counter, task_generator=Blocking(), judge_generator=Judge())
    )
    identifier = client.post("/api/experiments", json=agent_request(lab).model_dump(mode="json")).json()["id"]
    assert entered.wait(5)
    assert client.post("/api/query", json={"question": "Q", "index_id": index.id}).status_code == 409
    assert client.post(f"/api/experiments/{identifier}/cancel").status_code == 200
    released.set()
    for _ in range(200):
        report = client.get(f"/api/experiments/{identifier}").json()
        if report["status"] != "running":
            break
        time.sleep(0.01)
    assert report["status"] == "cancelled", report
    assert not client.app.state.active.locked()


def test_technical_export_contains_settings_connections_and_no_credentials(lab):
    index, store, _, _ = lab
    remote = save_connection(
        store,
        Connection(
            name="Private MCP",
            url="https://mcp.test/mcp",
            token="private-mcp-token",
            client_secret="private-client-secret",
        ),
    )
    tool = save_endpoint(
        store,
        EndpointTool(
            name="custom",
            description="Example",
            url="http://127.0.0.1:8001/tool?api_key=private-url-key",
            token="private-tool-token",
            input_schema={"type": "object"},
        ),
    )
    graph = Graph(
        kind="query",
        result_node="a",
        nodes=(
            Node(id="q", type="query"),
            Node(id="a", type="agent", parameters={"prompt": "Prompt completo per il coding agent"}),
            Node(id="m", type="mcp_tools", parameters={"connection_id": remote["id"]}),
            Node(id="t", type="tools", parameters={"custom_tools": [tool["id"]]}),
        ),
        edges=(
            Edge(source="q", source_port="query", target="a", target_port="query"),
            Edge(source="m", source_port="tools", target="a", target_port="mcp"),
            Edge(source="t", source_port="tools", target="a", target_port="tools"),
        ),
    )
    content = technical_document(ExportRequest(name="My agent", graph=graph, index_id=index.id), store)
    for secret in ["private-mcp-token", "private-client-secret", "private-tool-token", "private-url-key"]:
        assert secret not in content
    assert "Prompt completo per il coding agent" in content
    assert graph.semantic_hash() in content
    assert "https://mcp.test/mcp" in content
    assert "input_schema" in content
    assert '"result_node": "a"' in content


def test_token_budget_is_shared_across_independent_ledgers(lab):
    from raglab.budgets import RequestBudget, current_budget
    from raglab.generation import ConfigurationError
    from raglab.pipeline import Ledger

    _, store, _, _ = lab
    performed = []
    token = current_budget.set(RequestBudget(10, 5000))
    try:
        Ledger(store, "first").call("model", 3000, lambda: (performed.append("first"), {}))
        with pytest.raises(ConfigurationError, match="budget"):
            Ledger(store, "second").call("judge", 3000, lambda: (performed.append("second"), {}))
        assert performed == ["first"]
        assert current_budget.get().tokens == 3000
    finally:
        current_budget.reset(token)


def test_atomic_storage_retries_temporary_windows_reader_lock(tmp_path, monkeypatch):
    import os

    from raglab.storage import write_json

    if os.name != "nt":
        pytest.skip("Windows file sharing behavior")
    original, attempts = os.replace, []

    def replace(source, target):
        attempts.append(source)
        if len(attempts) < 3:
            error = PermissionError("Temporary reader lock")
            error.winerror = 5
            raise error
        return original(source, target)

    monkeypatch.setattr("raglab.storage.os.replace", replace)
    path = tmp_path / "snapshot.json"
    write_json(path, {"status": "completed"})
    assert json.loads(path.read_text())["status"] == "completed"
    assert len(attempts) == 3
    assert list(tmp_path.iterdir()) == [path]


def test_correctness_requires_reference_answers(lab):
    index, store, _, _ = lab
    dataset = save(
        store,
        DatasetRequest(name="Questions only", index_id=index.id, questions=[Item(id="q", question="Q")]),
    )
    body = agent_request(lab).model_copy(update={"dataset_id": dataset["id"]})
    with pytest.raises(ValueError, match="reference"):
        plan(body, store, EmbeddingConfig())


def test_negative_questions_provide_explicit_abstention_reference(lab):
    index, store, counter, _ = lab
    dataset = save(
        store,
        DatasetRequest(
            name="Unknown",
            index_id=index.id,
            questions=[Item(id="unknown", question="Missing?", answerable=False)],
        ),
    )
    observed = []

    class NegativeJudge(Judge):
        def complete_json(self, system, payload):
            observed.append(payload)
            return super().complete_json(system, payload)

    body = agent_request(lab).model_copy(update={"dataset_id": dataset["id"]})
    result = search(
        body, store, counter, EmbeddingConfig(), task_generator=Agent(), judge_generator=NegativeJudge()
    )
    assert result["status"] == "completed", result.get("error")
    assert all(p["answerable"] is False and "astenersi" in p["REFERENCE"] for p in observed)
