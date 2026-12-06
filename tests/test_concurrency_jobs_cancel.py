from __future__ import annotations

import json
import threading
import time

from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.graphs import Edge, Graph, Node


def edge(source, source_port, target, target_port):
    return Edge(
        source=source,
        source_port=source_port,
        target=target,
        target_port=target_port,
    )


def agent_graph(max_steps=3):
    return Graph(
        kind="query",
        result_node="a",
        nodes=(
            Node(id="q", type="query"),
            Node(id="i", type="index_ref"),
            Node(
                id="a",
                type="react_agent",
                parameters={"max_steps": max_steps, "max_tool_calls": 4, "require_sources": False},
            ),
        ),
        edges=(edge("q", "query", "a", "query"), edge("i", "index", "a", "index")),
    )


def test_flowgraph_execution_cancel_sets_cancelled_status_everywhere(lab):
    index, store, counter, _ = lab
    entered, released = threading.Event(), threading.Event()

    class BlockingAgent:
        def complete_json(self, system, payload):
            entered.set()
            assert released.wait(5)
            return json.dumps(
                {"action": "tool", "tool": "search", "arguments": {"query": "HTTPException"}}
            ), {"requests_attempted": 1, "cost": 0.0}

    client = TestClient(create_app(store.root, counter=counter, task_generator=BlockingAgent()))
    response = client.post(
        "/api/executions",
        json={
            "question": "How do I raise HTTPException?",
            "index_id": index.id,
            "graph": agent_graph().model_dump(),
        },
    )
    assert response.status_code == 200, response.text
    execution_id = response.json()["id"]
    assert entered.wait(5)

    assert client.post(f"/api/executions/{execution_id}/cancel").status_code == 200
    released.set()

    polled = None
    for _ in range(200):
        polled = client.get(f"/api/executions/{execution_id}").json()
        if polled["status"] != "running":
            break
        time.sleep(0.01)

    assert polled is not None
    assert polled["status"] == "cancelled", polled
    assert polled["result"] is not None
    assert polled["result"]["status"] == "cancelled"
    assert any(
        event["kind"] == "execution_finished" and event["status"] == "cancelled"
        for event in polled["events"]
    )
    agent_trace = next(e for e in polled["result"]["trace"] if e["node_id"] == "a")
    assert agent_trace["status"] == "cancelled"

    run_id = polled["result"]["run_id"]
    persisted = store.load_run(run_id)
    assert persisted["status"] == "cancelled"
    assert any(r["id"] == run_id and r["status"] == "cancelled" for r in store.recent_runs())


def test_unrelated_operations_succeed_without_409_during_experiment_knowledge_and_advisor(tmp_path, lab):
    _, base_store, counter, _ = lab
    from raglab.knowledge.models import BuildConfig
    from raglab.models import ChunkConfig
    from raglab.platform import create_app as create_platform_app
    from raglab.service import ingest

    entered, released = threading.Event(), threading.Event()

    class BlockingModel:
        def complete_json(self, system, payload):
            entered.set()
            assert released.wait(5)
            return json.dumps(
                {"action": "final", "answer": "Risposta [S1]", "citations": [], "abstained": False}
            ), {"requests_attempted": 1, "cost": 0.0}

    holder: list = []

    def factory(root, _tok):
        ws = create_app(root, counter=counter, task_generator=BlockingModel())
        holder.append(ws)
        return ws

    platform = create_platform_app(tmp_path / "platform", workspace_factory=factory)
    client = TestClient(platform)
    assert client.post(
        "/api/auth/register", json={"username": "alice", "password": "secure-password-123"}
    ).status_code == 200

    # Trigger workspace creation and populate an index inside Alice's workspace
    assert client.get("/api/status").status_code == 200
    ws_app = holder[0]
    source = tmp_path / "corpus2"
    source.mkdir()
    (source / "doc.md").write_text("# Doc\nFastAPI usa HTTPException.\n", encoding="utf-8")
    index = ingest(source, ws_app.state.store, counter, ChunkConfig(max_tokens=16, overlap=4))

    # 1. Start a live Flowgraph execution and hold it open
    exec_resp = client.post(
        "/api/executions",
        json={"question": "Test", "index_id": index.id, "graph": agent_graph().model_dump()},
    )
    assert exec_resp.status_code == 200, exec_resp.text
    exec_id = exec_resp.json()["id"]
    assert entered.wait(5)

    # Independent operations must NOT get 409 while Flowgraph execution is running
    conv = client.post("/api/conversations", json={"index_id": index.id, "title": "Chat parallela"})
    assert conv.status_code == 200, conv.text
    upload = client.post(
        "/api/documents/upload",
        files=[("files", ("note.md", b"# Note\nContenuto di prova.\n", "text/markdown"))],
    )
    assert upload.status_code == 200, upload.text
    saved_settings = client.post(
        "/api/account/settings",
        json={"settings": {"model": "openai/gpt-4o-mini"}, "key_action": "keep"},
    )
    assert saved_settings.status_code == 200, saved_settings.text
    saved_parsing = client.post("/api/account/parsing-defaults", json={})
    assert saved_parsing.status_code == 200, saved_parsing.text
    kg_job = client.post(
        "/api/knowledge/jobs",
        json={"index_id": index.id, "config": BuildConfig().model_dump(mode="json")},
    )
    assert kg_job.status_code == 200, kg_job.text
    kg_run = client.post(f"/api/knowledge/jobs/{kg_job.json()['job_id']}/run", json={})
    assert kg_run.status_code == 200, kg_run.text

    # Cancel and finish execution
    client.post(f"/api/executions/{exec_id}/cancel")
    released.set()
    for _ in range(200):
        if client.get(f"/api/executions/{exec_id}").json()["status"] != "running":
            break
        time.sleep(0.01)

    # 2. Simulate Advisor holding app.state.active directly
    assert ws_app.state.active.acquire(blocking=False)
    try:
        conv_resp = client.post("/api/conversations", json={"index_id": index.id, "title": "Con advisor"})
        assert conv_resp.status_code == 200
        assert (
            client.post(
                "/api/documents/upload",
                files=[("files", ("note2.md", b"# Note 2\nTesto.\n", "text/markdown"))],
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/account/settings",
                json={"settings": {"model": "openai/gpt-4o-mini"}, "key_action": "keep"},
            ).status_code
            == 200
        )
        # Even a Flowgraph execution must not be blocked by advisor's active lock
        entered.clear()
        released.clear()
        exec2 = client.post(
            "/api/executions",
            json={"question": "Con advisor", "index_id": index.id, "graph": agent_graph().model_dump()},
        )
        assert exec2.status_code == 200, exec2.text
        assert entered.wait(5)
        released.set()
        for _ in range(200):
            if client.get(f"/api/executions/{exec2.json()['id']}").json()["status"] != "running":
                break
            time.sleep(0.01)
    finally:
        ws_app.state.active.release()


def test_experiment_and_knowledge_build_do_not_block_unrelated_operations(tmp_path, counter):
    from raglab.datasets import DatasetRequest, Item
    from raglab.datasets import save as save_dataset
    from raglab.experiments import Axis, SearchRequest
    from raglab.knowledge.models import BuildConfig
    from raglab.models import ChunkConfig
    from raglab.platform import create_app as create_platform_app
    from raglab.service import ingest

    entered, released = threading.Event(), threading.Event()

    class SlowModel:
        def complete_json(self, system, payload):
            entered.set()
            assert released.wait(5)
            return json.dumps(
                {"action": "final", "answer": "OK", "citations": [], "abstained": False}
            ), {"requests_attempted": 1, "cost": 0.0}

    holder: list = []
    platform = create_platform_app(
        tmp_path / "platform",
        workspace_factory=lambda root, _tok: (
            holder.append(ws := create_app(root, counter=counter, task_generator=SlowModel())) or ws
        ),
    )
    client = TestClient(platform)
    assert client.post(
        "/api/auth/register", json={"username": "bob", "password": "secure-password-123"}
    ).status_code == 200
    assert client.get("/api/status").status_code == 200
    ws_app = holder[0]
    store = ws_app.state.store

    source = tmp_path / "corpus"
    source.mkdir()
    (source / "doc.md").write_text("# Doc\nFastAPI usa HTTPException per errori.\n", encoding="utf-8")
    index = ingest(source, store, counter, ChunkConfig(max_tokens=16, overlap=4))
    dataset = save_dataset(
        store,
        DatasetRequest(
            name="Mini",
            index_id=index.id,
            questions=[
                Item(
                    id="q1",
                    question="Cosa usa FastAPI?",
                    expected_answer="HTTPException",
                    split="dev",
                    sources=[{"document_name": "doc.md", "quote": "FastAPI usa HTTPException per errori."}],
                )
            ],
        ),
    )
    req = SearchRequest(
        name="Exp concurrent",
        index_id=index.id,
        dataset_id=dataset["id"],
        graph=agent_graph(max_steps=1),
        objective="evidence_recall_at_5",
        axes=[Axis(node_id="a", field="top_k", values=[2, 3])],
        max_api_calls=10,
        max_estimated_tokens=50000,
    )
    exp = client.post("/api/experiments", json=req.model_dump(mode="json"))
    assert exp.status_code == 200, exp.text
    exp_id = exp.json()["id"]
    assert entered.wait(5)

    # Independent operations succeed while experiment is running
    conv_exp = client.post("/api/conversations", json={"index_id": index.id, "title": "Durante exp"})
    assert conv_exp.status_code == 200
    assert (
        client.post(
            "/api/documents/upload",
            files=[("files", ("extra.md", b"# Extra\nContenuto.\n", "text/markdown"))],
        ).status_code
        == 200
    )
    assert (
        client.post(
            "/api/account/settings",
            json={"settings": {"model": "openai/gpt-4o-mini"}, "key_action": "keep"},
        ).status_code
        == 200
    )
    # GraphRAG build can also run independently of an experiment
    kg_job = client.post(
        "/api/knowledge/jobs",
        json={"index_id": index.id, "config": BuildConfig().model_dump(mode="json")},
    )
    assert kg_job.status_code == 200
    assert client.post(f"/api/knowledge/jobs/{kg_job.json()['job_id']}/run", json={}).status_code == 200

    client.post(f"/api/experiments/{exp_id}/cancel")
    released.set()
    for _ in range(200):
        if client.get(f"/api/experiments/{exp_id}").json()["status"] != "running":
            break
        time.sleep(0.01)


def test_same_resource_lock_still_returns_409(lab):
    index, store, counter, _ = lab
    client = TestClient(create_app(store.root, counter=counter))
    conv = client.post("/api/conversations", json={"index_id": index.id, "title": "C1"}).json()
    conv2 = client.post("/api/conversations", json={"index_id": index.id, "title": "C2"}).json()

    # Hold lock for conv["id"] specifically via public locks registry
    assert client.app.state.locks.try_acquire(f"conversation:{conv['id']}")
    try:
        busy = client.post(
            f"/api/conversations/{conv['id']}/settings",
            json={"revision": conv["revision"], "title": "C1-new", "config": conv["config"]},
        )
        assert busy.status_code == 409
        other = client.post(
            f"/api/conversations/{conv2['id']}/settings",
            json={"revision": conv2["revision"], "title": "C2-new", "config": conv2["config"]},
        )
        assert other.status_code == 200
    finally:
        client.app.state.locks.release(f"conversation:{conv['id']}")


def _wait_job(client, job_id, *, timeout_iters=300):
    for _ in range(timeout_iters):
        payload = client.get(f"/api/jobs/{job_id}").json()
        if payload["status"] != "running":
            return payload
        time.sleep(0.01)
    raise AssertionError(f"Job {job_id} did not finish in time")


class _FakeEmbedder:
    def __init__(self, *, dims=8, on_embed=None):
        from raglab.embeddings import EmbeddingConfig

        self.config = EmbeddingConfig(
            model="openai/text-embedding-3-small",
            dimensions=dims,
            batch_size=1,
            price_per_million_snapshot=0.0,
        )
        self.on_embed = on_embed

    def embed(self, inputs):
        import numpy as np

        if self.on_embed is not None:
            self.on_embed(inputs)
        vectors = np.ones((len(inputs), self.config.dimensions), dtype=np.float32)
        return vectors, {"requests_attempted": 1, "cost": 0.0}


def test_async_jobs_background_execution_and_workspace_isolation(tmp_path, lab):
    index, store, counter, _ = lab
    from raglab.knowledge.models import BuildConfig

    embedder = _FakeEmbedder()
    client = TestClient(create_app(store.root, counter=counter, embedder=embedder))

    # 1. Upload & background parse
    up = client.post(
        "/api/documents/upload",
        files=[("files", ("alpha.md", b"# Alpha\nTesto di esempio molto chiaro.\n", "text/markdown"))],
    )
    assert up.status_code == 200, up.text
    import_id = up.json()["id"]

    parse_resp = client.post(f"/api/imports/{import_id}/parse", params={"background": "true"}, json={})
    assert parse_resp.status_code == 202, parse_resp.text
    parse_job = parse_resp.json()
    assert parse_job["status"] == "running"
    assert parse_job["kind"] == "parse"
    assert parse_job["owner_boot_id"]
    done_parse = _wait_job(client, parse_job["job_id"])
    assert done_parse["status"] == "completed", done_parse
    assert done_parse["result"]["status"] == "parsed"

    # 2. Background import index
    idx_resp = client.post(f"/api/imports/{import_id}/index", params={"background": "true"}, json={})
    assert idx_resp.status_code == 202, idx_resp.text
    done_idx = _wait_job(client, idx_resp.json()["job_id"])
    assert done_idx["status"] == "completed", done_idx
    new_index_id = done_idx["result"]["index_id"]

    # 3. Background chunking apply
    chunk_resp = client.post(
        "/api/chunking/apply",
        params={"background": "true"},
        json={
            "source_index_id": new_index_id,
            "config": {"max_tokens": 24, "overlap": 4},
            "activate": True,
        },
    )
    assert chunk_resp.status_code == 202, chunk_resp.text
    done_chunk = _wait_job(client, chunk_resp.json()["job_id"])
    assert done_chunk["status"] == "completed", done_chunk
    assert done_chunk["result"]["index_id"]

    # 4. Background semantic index
    sem_resp = client.post("/api/semantic-index", params={"background": "true"})
    assert sem_resp.status_code == 202, sem_resp.text
    done_sem = _wait_job(client, sem_resp.json()["job_id"])
    assert done_sem["status"] == "completed", done_sem
    assert done_sem["result"]["ready"] is True

    # 5. Background knowledge build
    kg_created = client.post(
        "/api/knowledge/jobs",
        json={"index_id": done_chunk["result"]["index_id"], "config": BuildConfig().model_dump(mode="json")},
    ).json()
    kg_resp = client.post(
        f"/api/knowledge/jobs/{kg_created['job_id']}/run", params={"background": "true"}, json={}
    )
    assert kg_resp.status_code == 202, kg_resp.text
    done_kg = _wait_job(client, kg_resp.json()["job_id"])
    assert done_kg["status"] == "completed", done_kg
    graph_id = done_kg["result"]["graph"]["id"]

    # 6. Background knowledge vectors
    vec_resp = client.post(
        f"/api/knowledge/{graph_id}/vectors", params={"background": "true"}, json={}
    )
    assert vec_resp.status_code == 202, vec_resp.text
    done_vec = _wait_job(client, vec_resp.json()["job_id"])
    assert done_vec["status"] == "completed", done_vec
    assert done_vec["result"]["knowledge_graph_id"] == graph_id

    # Listing & isolation across workspaces
    listed = client.get("/api/jobs").json()
    assert len(listed) >= 6
    other = TestClient(create_app(tmp_path / "other_ws", counter=counter))
    assert other.get(f"/api/jobs/{parse_job['job_id']}").status_code == 404
    assert other.post(f"/api/jobs/{parse_job['job_id']}/cancel").status_code == 404


def test_async_job_cooperative_cancellation(tmp_path, lab):
    index, store, counter, _ = lab
    from raglab.knowledge.models import BuildConfig

    entered, released = threading.Event(), threading.Event()
    embed_calls = []

    def slow_embed(inputs):
        embed_calls.append(list(inputs))
        if len(embed_calls) == 1:
            entered.set()
            assert released.wait(5)

    client = TestClient(
        create_app(store.root, counter=counter, embedder=_FakeEmbedder(on_embed=slow_embed))
    )
    # Semantic index has 2+ chunks in lab (batch_size=1), so cancelling after batch 1 stops batch 2!
    assert len(index.chunks) >= 2
    sem_resp = client.post("/api/semantic-index", params={"background": "true"})
    assert sem_resp.status_code == 202, sem_resp.text
    job_id = sem_resp.json()["job_id"]
    assert entered.wait(5)

    cancel_resp = client.post(f"/api/jobs/{job_id}/cancel")
    assert cancel_resp.status_code == 200, cancel_resp.text
    assert cancel_resp.json()["cancel_requested"] is True
    released.set()

    done = _wait_job(client, job_id)
    assert done["status"] == "cancelled", done
    assert len(embed_calls) == 1

    # Also test cancelling a knowledge build via /api/jobs/{job_id}/cancel
    kg_entered, kg_released = threading.Event(), threading.Event()

    class BlockingKG:
        def complete_json(self, system, payload):
            kg_entered.set()
            assert kg_released.wait(5)
            return json.dumps({"entities": [], "relations": []}), {"requests_attempted": 1, "cost": 0.0}

    client_kg = TestClient(create_app(tmp_path / "ws_kg", counter=counter, task_generator=BlockingKG()))
    # Copy index into ws_kg
    client_kg.app.state.store.save_index(index)
    client_kg.app.state.store.activate_index(index.id)
    kg_job = client_kg.post(
        "/api/knowledge/jobs",
        json={
            "index_id": index.id,
            "config": BuildConfig(method="llm_open").model_dump(mode="json"),
        },
    ).json()
    run_resp = client_kg.post(
        f"/api/knowledge/jobs/{kg_job['job_id']}/run", params={"background": "true"}, json={}
    )
    assert run_resp.status_code == 202, run_resp.text
    assert kg_entered.wait(5)
    assert client_kg.post(f"/api/jobs/{kg_job['job_id']}/cancel").status_code == 200
    kg_released.set()
    done_kg = _wait_job(client_kg, kg_job["job_id"])
    assert done_kg["status"] == "cancelled", done_kg
    assert client_kg.get(f"/api/knowledge/jobs/{kg_job['job_id']}").json()["status"] == "cancelled"


def test_startup_reconciliation_uses_boot_id_and_tolerates_corrupted_files(tmp_path, counter):
    import os
    from uuid import uuid4

    from raglab.storage import Store, write_json

    ws = tmp_path / "reconcile_ws"
    store = Store(ws)

    # 1. Stale async job with SAME os.getpid() but different owner_boot_id
    stale_job_id = uuid4().hex
    write_json(
        ws / "jobs" / f"{stale_job_id}.json",
        {
            "job_id": stale_job_id,
            "kind": "parse",
            "status": "running",
            "owner_pid": os.getpid(),
            "owner_boot_id": "previous-boot-id",
            "created_at": "2026-01-01T00:00:00+00:00",
        },
    )
    # Corrupted async job file
    (ws / "jobs").mkdir(parents=True, exist_ok=True)
    (ws / "jobs" / "corrupted.json").write_text("{broken json", encoding="utf-8")

    # 2. Stale knowledge job with SAME os.getpid() but different owner_boot_id
    stale_kg_id = uuid4().hex
    store.save_knowledge_job(
        {
            "job_id": stale_kg_id,
            "status": "running",
            "phase": "extraction",
            "owner_pid": os.getpid(),
            "owner_boot_id": "previous-boot-id",
        }
    )
    # Corrupted knowledge job file & broken DB row
    (ws / "knowledge-jobs" / "corrupted.json").write_text("{broken json", encoding="utf-8")
    corrupt_kg_id = uuid4().hex
    with store.connection() as db:
        db.execute(
            "INSERT INTO knowledge_jobs VALUES (?,?,?)",
            (corrupt_kg_id, "running", "0" * 64),
        )

    # 3. Stale experiment with different owner_boot_id + corrupted experiment file
    stale_exp_id = uuid4().hex
    write_json(
        ws / "experiments" / f"{stale_exp_id}.json",
        {
            "id": stale_exp_id,
            "name": "Stale exp",
            "status": "running",
            "owner_boot_id": "previous-boot-id",
            "created_at": "2026-01-01T00:00:00+00:00",
        },
    )
    (ws / "experiments").mkdir(parents=True, exist_ok=True)
    (ws / "experiments" / "corrupted.json").write_text("{broken json", encoding="utf-8")

    # 4. Stale run in runs table from previous boot
    stale_run_id = store.start_run(boot_id="previous-boot-id")

    # Booting a fresh app in the SAME process (same os.getpid()) must reconcile everything without crashing
    app = create_app(ws, counter=counter)
    client = TestClient(app)

    assert client.get(f"/api/jobs/{stale_job_id}").json()["status"] == "interrupted"
    assert client.get(f"/api/knowledge/jobs/{stale_kg_id}").json()["status"] == "interrupted"
    assert client.get(f"/api/experiments/{stale_exp_id}").json()["status"] == "interrupted"
    assert client.get("/api/experiments").status_code == 200
    assert any(r["id"] == stale_run_id and r["status"] == "interrupted" for r in store.recent_runs())


def test_knowledge_build_in_background_allows_unrelated_ops_and_blocks_second_build(tmp_path, lab):
    index, store, counter, _ = lab
    from raglab.knowledge.models import BuildConfig

    entered, released = threading.Event(), threading.Event()

    class BlockingKG:
        def complete_json(self, system, payload):
            entered.set()
            assert released.wait(5)
            return json.dumps({"entities": [], "relations": []}), {"requests_attempted": 1, "cost": 0.0}

    client = TestClient(create_app(store.root, counter=counter, task_generator=BlockingKG()))
    job1 = client.post(
        "/api/knowledge/jobs",
        json={"index_id": index.id, "config": BuildConfig(method="llm_open").model_dump(mode="json")},
    ).json()
    job2 = client.post(
        "/api/knowledge/jobs",
        json={"index_id": index.id, "config": BuildConfig(method="llm_open").model_dump(mode="json")},
    ).json()

    run1 = client.post(f"/api/knowledge/jobs/{job1['job_id']}/run", params={"background": "true"}, json={})
    assert run1.status_code == 202
    assert entered.wait(5)

    # Second GraphRAG build is blocked with 409
    second_kg = client.post(
        f"/api/knowledge/jobs/{job2['job_id']}/run", params={"background": "true"}, json={}
    )
    assert second_kg.status_code == 409
    # Unrelated operations succeed without 409
    kg_conv = client.post("/api/conversations", json={"index_id": index.id, "title": "Con KG"})
    assert kg_conv.status_code == 200
    assert (
        client.post(
            "/api/documents/upload",
            files=[("files", ("parallel.md", b"# Parallel\nTesto.\n", "text/markdown"))],
        ).status_code
        == 200
    )

    client.post(f"/api/jobs/{job1['job_id']}/cancel")
    released.set()
    done = _wait_job(client, job1["job_id"])
    assert done["status"] == "cancelled"


def test_observability_client_thread_safety_and_flush_on_shutdown(tmp_path, counter, monkeypatch):
    import sys
    from types import ModuleType

    from raglab import observability
    from raglab.platform import create_app as create_platform_app

    created = []
    flushed = []

    class FakeLangfuse:
        def __init__(self, **kwargs):
            time.sleep(0.02)
            created.append(self)

        def flush(self):
            flushed.append(True)

    fake_mod = ModuleType("langfuse")
    fake_mod.Langfuse = FakeLangfuse
    monkeypatch.setitem(sys.modules, "langfuse", fake_mod)
    monkeypatch.setattr(observability, "_client", None)
    monkeypatch.setenv("RAG_TRACE_ENABLED", "true")
    monkeypatch.delenv("RAG_TRACE_ENV_FILE", raising=False)

    barrier = threading.Barrier(8)
    instances = []
    lock = threading.Lock()

    def worker():
        barrier.wait(5)
        inst = observability.client()
        with lock:
            instances.append(inst)

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)

    assert len(created) == 1
    assert len(instances) == 8
    assert all(inst is created[0] for inst in instances)

    # Lifespan shutdown on workspace app flushes observability
    with TestClient(create_app(tmp_path / "ws_obs", counter=counter)):
        pass
    assert len(flushed) == 1

    # Lifespan shutdown on platform app flushes observability
    with TestClient(create_platform_app(tmp_path / "platform_obs")):
        pass
    assert len(flushed) == 2

    monkeypatch.setattr(observability, "_client", None)


def test_concurrent_models_catalog_and_oauth_pending_thread_safety(tmp_path, counter, monkeypatch):
    import httpx

    from raglab.platform import create_app as create_platform_app

    fetch_count = 0
    fetch_lock = threading.Lock()

    def handler(request):
        nonlocal fetch_count
        if request.url.path == "/api/v1/models":
            with fetch_lock:
                fetch_count += 1
            time.sleep(0.02)
            return httpx.Response(200, json={"data": [{"id": "openai/gpt-4o-mini", "name": "GPT-4o Mini"}]})
        return httpx.Response(200, json={"data": []})

    monkeypatch.setattr(
        "raglab.platform.pooled_client",
        lambda **kwargs: httpx.Client(transport=httpx.MockTransport(handler)),
    )
    platform = create_platform_app(tmp_path / "platform_cat")
    client = TestClient(platform)
    assert (
        client.post(
            "/api/auth/register", json={"username": "carol", "password": "secure-password-123"}
        ).status_code
        == 200
    )

    errors = []
    results = []
    barrier = threading.Barrier(6)

    def hit_catalog():
        try:
            barrier.wait(5)
            resp = client.get("/api/models/catalog")
            assert resp.status_code == 200
            results.append(len(resp.json()["models"]))
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=hit_catalog) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)

    assert not errors
    assert results == [1] * 6
    assert fetch_count == 1

    # Also verify concurrent OAuth authorize/pending state mutations are thread-safe
    from urllib.parse import parse_qs, urlsplit

    conn = client.post(
        "/api/mcp/connections",
        json={"name": "OAuth", "url": "https://mcp.test/mcp", "auth": "oauth", "client_id": "cid"},
    )
    assert conn.status_code == 200, conn.text
    conn_id = conn.json()["id"]

    def oauth_handler(request):
        if ".well-known/oauth-protected-resource" in request.url.path:
            return httpx.Response(
                200,
                json={"resource": "https://mcp.test/mcp", "authorization_servers": ["https://auth.test"]},
            )
        if ".well-known/oauth-authorization-server" in request.url.path:
            return httpx.Response(
                200,
                json={
                    "issuer": "https://auth.test",
                    "authorization_endpoint": "https://auth.test/authorize",
                    "token_endpoint": "https://auth.test/token",
                    "code_challenge_methods_supported": ["S256"],
                },
            )
        return httpx.Response(200, json={"access_token": "tok", "token_type": "Bearer"})

    monkeypatch.setattr(
        "raglab.mcp_oauth.pooled_client",
        lambda **kwargs: httpx.Client(transport=httpx.MockTransport(oauth_handler)),
    )
    oauth_errors = []
    states = []
    oauth_barrier = threading.Barrier(6)

    def authorize_once():
        try:
            oauth_barrier.wait(5)
            resp = client.post(f"/api/mcp/connections/{conn_id}/authorize")
            assert resp.status_code == 200, resp.text
            query_params = parse_qs(urlsplit(resp.json()["authorization_url"]).query)
            with fetch_lock:
                states.append(query_params["state"][0])
        except Exception as exc:
            oauth_errors.append(exc)

    oauth_threads = [threading.Thread(target=authorize_once) for _ in range(6)]
    for t in oauth_threads:
        t.start()
    for t in oauth_threads:
        t.join(timeout=5)
    assert not oauth_errors
    assert len(set(states)) == 6
    cb = client.get("/api/mcp/oauth/callback", params={"state": states[0], "code": "abc"})
    assert cb.status_code == 200


def test_parse_document_and_prepare_semantics_check_cancellation_between_steps(lab):
    import io

    import numpy as np
    import pytest
    from pypdf import PdfWriter

    from raglab.document_parsing import parse_document
    from raglab.embeddings import EmbeddingConfig
    from raglab.models import ChunkConfig, Document, TextUnit
    from raglab.pdf_models import Element, ParseConfig
    from raglab.pipeline import Ledger
    from raglab.progress import ExecutionCancelledError
    from raglab.semantic_chunking import prepare_semantics

    _, store, counter, _ = lab
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.add_blank_page(width=200, height=200)
    pdf_buf = io.BytesIO()
    writer.write(pdf_buf)

    pages_seen = 0

    class FakeParser:
        def parse(self, raw, mime, task, context, ledger):
            return [Element(kind="text", text="Pagina valida")], None

    def cancel_on_second_page():
        nonlocal pages_seen
        pages_seen += 1
        if pages_seen >= 2:
            raise ExecutionCancelledError("Parsing annullato")

    with pytest.raises(ExecutionCancelledError):
        parse_document(
            "two-pages.pdf",
            pdf_buf.getvalue(),
            ParseConfig(mode="vision"),
            store,
            Ledger(store, "c" * 32),
            FakeParser(),
            check_cancelled=cancel_on_second_page,
        )
    assert pages_seen == 2

    doc = Document(
        id="d" * 64,
        name="long.md",
        raw_hash="r" * 64,
        canonical_hash="c" * 64,
        parser="test",
        format="markdown",
        text=" ".join(f"Frase numero {i} con contenuto sufficiente per batch separati." for i in range(40)),
        units=(TextUnit(start=0, end=2000),),
    )

    class TwoDimEmbedder:
        config = EmbeddingConfig(dimensions=2, batch_size=2, max_batch_bytes=2000)

        def embed(self, texts):
            return np.ones((len(texts), 2), dtype=np.float32), {"requests_attempted": 1, "cost": 0}

    batches_seen = 0

    def cancel_on_second_batch():
        nonlocal batches_seen
        batches_seen += 1
        if batches_seen >= 2:
            raise ExecutionCancelledError("Chunking semantico annullato")

    with pytest.raises(ExecutionCancelledError):
        prepare_semantics(
            [doc],
            ChunkConfig(strategy="semantic", max_tokens=120, semantic_min_tokens=16),
            counter,
            store,
            TwoDimEmbedder(),
            check_cancelled=cancel_on_second_batch,
        )
    assert batches_seen == 2


def test_models_catalog_fetches_when_monotonic_uptime_below_300s(tmp_path, monkeypatch):
    import httpx

    from raglab.platform import create_app as create_platform_app

    orig_monotonic = time.monotonic
    t0 = orig_monotonic()
    monkeypatch.setattr("time.monotonic", lambda: 10.0 + (orig_monotonic() - t0))

    def handler(request):
        if request.url.path == "/api/v1/models":
            return httpx.Response(200, json={"data": [{"id": "openai/gpt-4o-mini", "name": "GPT-4o Mini"}]})
        return httpx.Response(200, json={"data": []})

    monkeypatch.setattr(
        "raglab.platform.pooled_client",
        lambda **kwargs: httpx.Client(transport=httpx.MockTransport(handler)),
    )
    platform = create_platform_app(tmp_path / "platform_low_uptime")
    client = TestClient(platform)
    assert (
        client.post(
            "/api/auth/register", json={"username": "dave", "password": "secure-password-123"}
        ).status_code
        == 200
    )
    resp = client.get("/api/models/catalog")
    assert resp.status_code == 200
    assert len(resp.json()["models"]) == 1
