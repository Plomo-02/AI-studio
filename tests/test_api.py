import json

import httpx
from fastapi.testclient import TestClient
from pydantic import SecretStr

from raglab.api import create_app
from raglab.generation import LLMConfig, OpenRouterGenerator


def make_client(web_lab, *, generation=None, judging=None):
    _, store, counter, questions, _ = web_lab
    return TestClient(
        create_app(
            store.root,
            questions_path=questions,
            counter=counter,
            generator=generation,
            judge_generator=judging,
        )
    )


def test_api_retrieval_history_source_export_and_secret_exclusion(web_lab):
    client = make_client(web_lab)
    assert client.get("/api/status").json()["llm_configured"]
    assert "test-only-api-secret" not in client.get("/api/status").text
    assert len(client.get("/api/questions").json()) == 1
    response = client.post(
        "/api/query", json={"question": web_lab[-1].question, "benchmark_id": "dev-test", "generate": False}
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "retrieval_only"
    assert data["metrics"]["quality"]["available"]
    assert data["metrics"]["total_tokens"] is None
    assert data["metrics"]["cost_usd"] is None
    run_id = data["run_id"]
    assert client.get(f"/api/runs/{run_id}").json()["metrics"] == data["metrics"]
    assert client.get("/api/runs").json()[0]["id"] == run_id
    source = client.get(f"/api/runs/{run_id}/source/S1")
    assert source.status_code == 200
    citation = source.json()["citation"]["source"]
    assert "HTTPException" in source.json()["text"][citation["start"] : citation["end"]]
    chunk_id = data["retrieved"][0]["chunk"]["id"]
    assert client.get(f"/api/runs/{run_id}/chunks/{chunk_id}/source").status_code == 200
    exported = client.get(f"/api/runs/{run_id}/export")
    assert "attachment" in exported.headers["content-disposition"]
    assert "test-only-api-secret" not in exported.text


def test_legacy_report_json_link_redacts_endpoint_urls(web_lab):
    client = make_client(web_lab)
    run = client.post("/api/query", json={"question": "HTTPException", "generate": False}).json()
    store = web_lab[1]
    path = store.root / "runs" / f"{run['run_id']}.json"
    report = store.load_run(run["run_id"])
    report["trace"][0].update(
        endpoint_url="https://example.test/mcp?api_key=synthetic-secret",
        endpoint_definition={"url": "https://example.test/mcp?token=synthetic-token"},
    )
    store.finish_run(run["run_id"], report["status"], report)

    response = client.get(f"/reports/{run['run_id']}.json")
    assert response.status_code == 200
    assert "synthetic-secret" not in response.text
    assert "synthetic-token" not in response.text
    assert response.json()["trace"][0]["endpoint_url"].endswith("api_key=REPLACE_WITH_SECRET")
    assert client.head(f"/reports/{run['run_id']}.json").status_code == 200
    assert path.is_file()


def test_free_question_has_no_invented_reference_metrics(web_lab):
    result = (
        make_client(web_lab).post("/api/query", json={"question": "HTTPException", "generate": False}).json()
    )
    assert not result["metrics"]["quality"]["available"]
    assert result["metrics"]["quality"]["precision_at_k"] is None
    assert result["benchmark"] is None


def test_modified_reference_and_cross_origin_post_are_rejected(web_lab):
    client = make_client(web_lab)
    result = client.post("/api/query", json={"question": "different", "benchmark_id": "dev-test"})
    assert result.status_code == 422
    assert (
        client.post(
            "/api/query", json={"question": "hello"}, headers={"Origin": "https://unrelated.example"}
        ).status_code
        == 403
    )
    assert client.post("/api/query", json={"question": "   "}).status_code == 422
    assert client.get("/api/runs/not-a-run").status_code == 422


def test_judge_is_explicit_paid_call_and_repeated_read_is_not_billed(web_lab):
    calls = []

    def respond(request):
        payload = json.loads(request.content)
        calls.append(payload)
        if "Evaluate a RAG answer" in payload["messages"][0]["content"]:
            content = {
                key: {"score": 1, "explanation": "Supported by the reference."}
                for key in ("faithfulness", "answer_relevance", "answer_correctness")
            }
        else:
            content = {"answer": "Raise HTTPException.", "abstained": False, "citations": ["S1"]}
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(content)}}],
                "usage": {"total_tokens": 100, "cost": 0.0001},
                "provider": "Test upstream",
            },
        )

    generator = OpenRouterGenerator(
        LLMConfig(api_key=SecretStr("test-only-api-secret")), httpx.MockTransport(respond)
    )
    client = make_client(web_lab, generation=generator, judging=generator)
    run = client.post(
        "/api/query", json={"question": web_lab[-1].question, "benchmark_id": "dev-test"}
    ).json()
    assert run["status"] == "completed"
    assert run["judgment"] is None
    assert len(calls) == 1
    url = f"/api/runs/{run['run_id']}/judge"
    judged = client.post(url).json()
    assert judged["status"] == "completed"
    assert judged["grades"]["faithfulness"]["score"] == 1
    assert judged["cost"] == 0.0001
    assert client.post(url).json() == judged
    assert len(calls) == 2
    assert client.get(f"/api/runs/{run['run_id']}").json()["judgment"] == judged
