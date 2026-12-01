import json

import httpx
from fastapi.testclient import TestClient
from pydantic import SecretStr

from raglab.api import create_app
from raglab.generation import LLMConfig, OpenRouterGenerator


def _make_client(web_lab, *, generation=None):
    _, store, counter, questions, _ = web_lab
    return TestClient(
        create_app(
            store.root,
            questions_path=questions,
            counter=counter,
            generator=generation,
        )
    )


def test_runs_history_includes_enriched_metadata_for_llm_and_retrieval_only_runs(web_lab):
    index, _, _, _, question = web_lab

    def respond(_request):
        content = {"answer": "Raise HTTPException.", "abstained": False, "citations": ["S1"]}
        return httpx.Response(
            200,
            json={
                "model": "openai/gpt-4.1-mini",
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(content)}}],
                "usage": {"prompt_tokens": 60, "completion_tokens": 20, "total_tokens": 80, "cost": 0.00042},
                "provider": "Test upstream",
            },
        )

    generator = OpenRouterGenerator(
        LLMConfig(api_key=SecretStr("test-only-api-secret"), model="openai/gpt-4.1-mini"),
        httpx.MockTransport(respond),
    )
    client = _make_client(web_lab, generation=generator)

    llm_resp = client.post(
        "/api/query",
        json={"question": question.question, "benchmark_id": "dev-test", "generate": True},
    )
    assert llm_resp.status_code == 200
    llm_run = llm_resp.json()

    ret_resp = client.post(
        "/api/query",
        json={"question": "HTTPException", "generate": False, "mode": "bm25"},
    )
    assert ret_resp.status_code == 200
    ret_run = ret_resp.json()

    runs = client.get("/api/runs").json()
    by_id = {r["id"]: r for r in runs}

    llm_summary = by_id[llm_run["run_id"]]
    assert llm_summary["status"] == "completed"
    assert llm_summary["started_at"]
    assert llm_summary["question"] == question.question
    assert llm_summary["model"] == "openai/gpt-4.1-mini"
    assert isinstance(llm_summary["duration_ms"], (int, float)) and llm_summary["duration_ms"] >= 0
    assert llm_summary["cost_reported_usd"] == 0.00042
    assert llm_summary["cost_partial"] is False
    assert llm_summary["index_id"] == index.id
    assert llm_summary["graph_hash"] == llm_run["graph_hash"]
    assert llm_summary["mode"] == "bm25"
    assert llm_summary["generation_enabled"] is True

    ret_summary = by_id[ret_run["run_id"]]
    assert ret_summary["status"] == "retrieval_only"
    assert ret_summary["started_at"]
    assert ret_summary["question"] == "HTTPException"
    assert ret_summary["model"] is None
    assert isinstance(ret_summary["duration_ms"], (int, float)) and ret_summary["duration_ms"] >= 0
    assert ret_summary["cost_reported_usd"] == 0.0
    assert ret_summary["cost_partial"] is False
    assert ret_summary["index_id"] == index.id
    assert ret_summary["graph_hash"] == ret_run["graph_hash"]
    assert ret_summary["mode"] == "bm25"
    assert ret_summary["generation_enabled"] is False


def test_runs_history_surfaces_partial_cost_and_flowgraph_mode(web_lab):
    index, store, _, _, _ = web_lab
    client = _make_client(web_lab)

    run_id = store.start_run()
    store.finish_run(
        run_id,
        "completed",
        {
            "question": "Come funziona il flowgraph?",
            "index_id": index.id,
            "graph_hash": "abc123graph",
            "pipeline_implementation": "composable-v2",
            "generation_enabled": True,
            "response_model": "anthropic/claude-3.5-sonnet",
            "duration_ms": 1420.5,
            "pipeline": {
                "requests_attempted": 2,
                "cost_reported_usd": 0.0015,
                "cost_partial": True,
                "has_unknown_cost": True,
                "calls": [],
            },
        },
    )

    runs = client.get("/api/runs").json()
    item = next(r for r in runs if r["id"] == run_id)
    assert item["status"] == "completed"
    assert item["question"] == "Come funziona il flowgraph?"
    assert item["model"] == "anthropic/claude-3.5-sonnet"
    assert item["duration_ms"] == 1420.5
    assert item["cost_reported_usd"] == 0.0015
    assert item["cost_partial"] is True
    assert item["index_id"] == index.id
    assert item["graph_hash"] == "abc123graph"
    assert item["mode"] == "flowgraph"
    assert item["generation_enabled"] is True


def test_runs_history_handles_cancelled_interrupted_and_corrupt_runs_safely(web_lab):
    _, store, _, _, _ = web_lab
    client = _make_client(web_lab)

    # 1. Interrupted run with no artifact
    no_artifact_id = store.start_run()
    store.reconcile_runs("new-boot")

    # 2. Cancelled run with partial JSON report
    cancelled_id = store.start_run()
    store.finish_run(
        cancelled_id,
        "cancelled",
        {
            "question": "Domanda annullata",
            "generation_enabled": True,
            "duration_ms": 310.0,
        },
    )

    # 3. Run whose artifact blob is corrupt on disk
    corrupt_id = store.start_run()
    bad_hash = store.put_bytes(b"{not-valid-json")
    with store.connection() as db:
        db.execute(
            "UPDATE runs SET status='failed', artifact_hash=? WHERE id=?",
            (bad_hash, corrupt_id),
        )

    # 4. Run whose artifact blob is missing on disk
    missing_blob_id = store.start_run()
    with store.connection() as db:
        db.execute(
            "UPDATE runs SET status='failed', artifact_hash=? WHERE id=?",
            ("0" * 64, missing_blob_id),
        )

    resp = client.get("/api/runs")
    assert resp.status_code == 200
    by_id = {r["id"]: r for r in resp.json()}

    interrupted = by_id[no_artifact_id]
    assert interrupted["status"] == "interrupted"
    assert interrupted["started_at"]
    assert interrupted["question"] == "Esecuzione interrotta"
    assert interrupted["model"] is None
    assert interrupted["cost_reported_usd"] is None
    assert interrupted["cost_partial"] is False
    assert interrupted["index_id"] is None
    assert interrupted["graph_hash"] is None
    assert interrupted["mode"] is None
    assert interrupted["generation_enabled"] is None

    cancelled = by_id[cancelled_id]
    assert cancelled["status"] == "cancelled"
    assert cancelled["question"] == "Domanda annullata"
    assert cancelled["duration_ms"] == 310.0
    assert cancelled["cost_partial"] is False
    assert cancelled["generation_enabled"] is True

    corrupt = by_id[corrupt_id]
    assert corrupt["status"] == "failed"
    assert corrupt["started_at"]
    assert corrupt["question"] == "Esecuzione interrotta"

    missing_blob = by_id[missing_blob_id]
    assert missing_blob["status"] == "failed"
    assert missing_blob["started_at"]
    assert missing_blob["question"] == "Esecuzione interrotta"


def test_recent_runs_default_limit_is_50(web_lab):
    _, store, _, _, _ = web_lab
    for i in range(25):
        rid = store.start_run()
        store.finish_run(rid, "completed", {"question": f"Q{i}"})

    runs = store.recent_runs()
    assert len(runs) == 25
