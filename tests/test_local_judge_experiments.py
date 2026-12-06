from __future__ import annotations

import json
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.graphs import default_graphs
from raglab.models import RetrievalConfig


@contextmanager
def local_chat_server(name: str):
    """Run a local OpenAI/Ollama-compatible HTTP server recording chat completion calls."""
    calls: list[dict] = []
    lock = threading.Lock()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:
            if self.path != "/v1/chat/completions":
                self.send_response(404)
                self.end_headers()
                return
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
            with lock:
                calls.append(payload)
            system_msg = payload["messages"][0]["content"]
            if "Evaluate a RAG answer" in system_msg:
                user_data = json.loads(payload["messages"][1]["content"])
                has_ref = user_data.get("REFERENCE") is not None
                body_content = {
                    "faithfulness": {"score": 1.0, "explanation": f"Giudizio {name} fedele."},
                    "answer_relevance": {"score": 1.0, "explanation": f"Giudizio {name} pertinente."},
                    "answer_correctness": {
                        "score": 1.0 if has_ref else None,
                        "explanation": f"Giudizio {name} {'corretto' if has_ref else 'senza riferimento'}.",
                    },
                }
            else:
                body_content = {
                    "answer": f"Risposta {name}: usa HTTPException con status_code.",
                    "abstained": False,
                    "citations": ["S1"],
                }
            response = {
                "id": f"{name}-chatcmpl-1",
                "model": payload["model"],
                "choices": [
                    {
                        "index": 0,
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": json.dumps(body_content)},
                    }
                ],
                "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
            }
            encoded = json.dumps(response).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        host, port = server.server_address
        yield f"http://{host}:{port}", calls
    finally:
        server.shutdown()
        server.server_close()


def _create_provider(client: TestClient, *, name: str, kind: str, base_url: str, chat: bool = True) -> dict:
    resp = client.post(
        "/api/providers",
        json={
            "name": name,
            "kind": kind,
            "base_url": base_url,
            "capabilities": {
                "chat": chat,
                "embeddings": not chat,
                "vision": False,
                "rerank": False,
                "late_chunking": False,
            },
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _create_dataset(client: TestClient, index) -> dict:
    doc = next(d for d in index.documents if d.name == "errors.md")
    quote = doc.text[doc.text.index("Raise HTTPException") :].strip()
    resp = client.post(
        "/api/datasets",
        json={
            "name": "Local Judge Dataset",
            "index_id": index.id,
            "questions": [
                {
                    "id": "q-dev-1",
                    "question": "How do I raise HTTPException?",
                    "expected_answer": "Raise HTTPException with status_code.",
                    "split": "dev",
                    "sources": [{"document_name": "errors.md", "quote": quote}],
                },
                {
                    "id": "q-test-1",
                    "question": "How are BackgroundTasks scheduled?",
                    "expected_answer": "Use BackgroundTasks to schedule small background tasks.",
                    "split": "test",
                    "sources": [
                        {
                            "document_name": "background.md",
                            "quote": "Use BackgroundTasks to schedule small background tasks.",
                        }
                    ],
                },
            ],
        },
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def _poll_experiment(client: TestClient, exp_id: str) -> dict:
    for _ in range(400):
        report = client.get(f"/api/experiments/{exp_id}").json()
        if report["status"] != "running":
            return report
        time.sleep(0.01)
    raise AssertionError("Experiment did not finish in time")


def _clear_env(monkeypatch) -> None:
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("RAG_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("RAG_LLM_MODEL", raising=False)


def test_single_run_judge_uses_workspace_ollama_profile_offline(lab, monkeypatch):
    _clear_env(monkeypatch)
    index, store, counter, _ = lab
    with local_chat_server("ollama") as (base_url, calls):
        client = TestClient(create_app(store.root, counter=counter))
        ollama = _create_provider(client, name="Ollama Local", kind="ollama", base_url=base_url)
        roles = client.put(
            "/api/providers/roles",
            json={"generation_provider_id": ollama["id"], "generation_model": "llama3.2:latest"},
        )
        assert roles.status_code == 200, roles.text

        query_resp = client.post(
            "/api/query",
            json={"question": "How do I raise HTTPException?", "index_id": index.id, "generate": True},
        )
        assert query_resp.status_code == 200, query_resp.text
        run_id = query_resp.json()["run_id"]

        judge_resp = client.post(f"/api/runs/{run_id}/judge")
        assert judge_resp.status_code == 200, judge_resp.text
        judgment = judge_resp.json()
        assert judgment["status"] == "completed", judgment.get("error")
        assert judgment["grades"]["faithfulness"]["score"] == 1.0
        assert judgment["grades"]["answer_relevance"]["score"] == 1.0
        assert judgment["grades"]["answer_correctness"]["score"] is None
        assert judgment["provider_id"] == ollama["id"]
        assert judgment["model"] == "llama3.2:latest"
        assert judgment["cost"] == 0.0

        loaded = client.get(f"/api/runs/{run_id}").json()["judgment"]
        assert loaded == judgment
        assert len(calls) == 2
        assert all(c["model"] == "llama3.2:latest" for c in calls)


def test_experiment_answer_correctness_uses_workspace_generation_profile_offline(lab, monkeypatch):
    _clear_env(monkeypatch)
    index, store, counter, _ = lab
    with local_chat_server("ollama") as (base_url, calls):
        client = TestClient(create_app(store.root, counter=counter))
        ollama = _create_provider(client, name="Ollama Gen", kind="ollama", base_url=base_url)
        assert (
            client.put(
                "/api/providers/roles",
                json={"generation_provider_id": ollama["id"], "generation_model": "qwen2.5:7b"},
            ).status_code
            == 200
        )

        dataset = _create_dataset(client, index)
        graph = default_graphs(index.chunk_config, RetrievalConfig(top_k=1))[1]
        exp_resp = client.post(
            "/api/experiments",
            json={
                "name": "Local Correctness",
                "index_id": index.id,
                "dataset_id": dataset["id"],
                "graph": graph.model_dump(mode="json"),
                "axes": [{"node_id": "retrieve", "field": "top_k", "values": [1, 2]}],
                "objective": "answer_correctness",
                "validate_test": True,
            },
        )
        assert exp_resp.status_code == 200, exp_resp.text
        report = _poll_experiment(client, exp_resp.json()["id"])

        assert report["status"] == "completed", report.get("error")
        assert report["best"] is not None
        assert len(report["holdout"]) >= 1
        assert report["plan"]["judge"] == {"provider_id": ollama["id"], "model": "qwen2.5:7b"}
        assert report["judge"] == {"provider_id": ollama["id"], "model": "qwen2.5:7b"}

        first_run_id = report["variants"][0]["rows"][0]["run_id"]
        stored_judgment = client.get(f"/api/runs/{first_run_id}").json()["judgment"]
        assert stored_judgment["provider_id"] == ollama["id"]
        assert stored_judgment["model"] == "qwen2.5:7b"
        assert stored_judgment["cost"] == 0.0
        assert len(calls) > 0


def test_experiment_explicit_judge_override_routes_to_separate_provider_and_model(lab, monkeypatch):
    _clear_env(monkeypatch)
    index, store, counter, _ = lab
    with (
        local_chat_server("gen") as (gen_url, gen_calls),
        local_chat_server("judge") as (judge_url, judge_calls),
    ):
        client = TestClient(create_app(store.root, counter=counter))
        gen_provider = _create_provider(client, name="Local Gen", kind="ollama", base_url=gen_url)
        judge_provider = _create_provider(
            client, name="Local Judge", kind="openai_compatible", base_url=f"{judge_url}/v1"
        )
        assert (
            client.put(
                "/api/providers/roles",
                json={"generation_provider_id": gen_provider["id"], "generation_model": "gen-model-v1"},
            ).status_code
            == 200
        )

        dataset = _create_dataset(client, index)
        graph = default_graphs(index.chunk_config, RetrievalConfig(top_k=1))[1]
        payload = {
            "name": "Override Judge",
            "index_id": index.id,
            "dataset_id": dataset["id"],
            "graph": graph.model_dump(mode="json"),
            "axes": [{"node_id": "retrieve", "field": "top_k", "values": [1, 2]}],
            "objective": "answer_correctness",
            "judge_provider_id": judge_provider["id"],
            "judge_model": "judge-model-v2",
            "validate_test": True,
        }
        plan_resp = client.post("/api/experiments/plan", json=payload)
        assert plan_resp.status_code == 200, plan_resp.text
        assert plan_resp.json()["judge"] == {
            "provider_id": judge_provider["id"],
            "model": "judge-model-v2",
        }

        exp_resp = client.post("/api/experiments", json=payload)
        assert exp_resp.status_code == 200, exp_resp.text
        report = _poll_experiment(client, exp_resp.json()["id"])

        assert report["status"] == "completed", report.get("error")
        expected_judge = {"provider_id": judge_provider["id"], "model": "judge-model-v2"}
        assert report["plan"]["judge"] == expected_judge
        assert report["judge"] == expected_judge

        assert len(gen_calls) > 0
        assert len(judge_calls) > 0
        assert all(c["model"] == "gen-model-v1" for c in gen_calls)
        assert all(c["model"] == "judge-model-v2" for c in judge_calls)
        assert all("Evaluate a RAG answer" not in c["messages"][0]["content"] for c in gen_calls)
        assert all("Evaluate a RAG answer" in c["messages"][0]["content"] for c in judge_calls)

        trial_runs = [row["run_id"] for v in report["variants"] for row in v["rows"]]
        trial_runs += [row["run_id"] for h in report["holdout"] for row in h["rows"]]
        for run_id in trial_runs:
            stored = client.get(f"/api/runs/{run_id}").json()["judgment"]
            assert stored["provider_id"] == judge_provider["id"]
            assert stored["model"] == "judge-model-v2"
            assert stored["cost"] == 0.0


def test_invalid_judge_provider_returns_422_on_plan_and_start(lab, monkeypatch):
    _clear_env(monkeypatch)
    index, store, counter, _ = lab
    client = TestClient(create_app(store.root, counter=counter))
    no_chat = _create_provider(
        client,
        name="Embed Only",
        kind="ollama",
        base_url="http://127.0.0.1:11434/v1",
        chat=False,
    )
    dataset = _create_dataset(client, index)
    graph = default_graphs(index.chunk_config, RetrievalConfig(top_k=1))[1]

    for bad_id in ("missing-provider-id", no_chat["id"]):
        payload = {
            "name": "Invalid Judge",
            "index_id": index.id,
            "dataset_id": dataset["id"],
            "graph": graph.model_dump(mode="json"),
            "axes": [{"node_id": "retrieve", "field": "top_k", "values": [1, 2]}],
            "objective": "answer_correctness",
            "judge_provider_id": bad_id,
            "judge_model": "some-model",
        }
        plan_err = client.post("/api/experiments/plan", json=payload)
        assert plan_err.status_code == 422
        assert "extra_forbidden" not in plan_err.text
        start_err = client.post("/api/experiments", json=payload)
        assert start_err.status_code == 422
        assert "extra_forbidden" not in start_err.text
