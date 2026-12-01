from __future__ import annotations

from fastapi.testclient import TestClient

from raglab.api import create_app


def _client(web_lab, **kwargs) -> TestClient:
    _, store, counter, questions, _ = web_lab
    return TestClient(
        create_app(store.root, questions_path=questions, counter=counter, **kwargs)
    )


def test_flowgraph_versions_created_at_rename_and_delete(web_lab):
    client = _client(web_lab)
    graph = client.get("/api/graphs/template/baseline").json()

    saved = client.post("/api/graphs", json={"name": "Bozza iniziale", "graph": graph})
    assert saved.status_code == 200
    graph_id = saved.json()["id"]

    versions = client.get("/api/graphs")
    assert versions.status_code == 200
    items = versions.json()
    assert len(items) == 1
    assert items[0]["id"] == graph_id
    assert items[0]["name"] == "Bozza iniziale"
    assert isinstance(items[0]["created_at"], str) and items[0]["created_at"]

    assert client.patch(f"/api/graphs/{graph_id}", json={"name": "   "}).status_code == 422

    renamed = client.patch(f"/api/graphs/{graph_id}", json={"name": "Pipeline rinominata"})
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Pipeline rinominata"
    assert client.get(f"/api/graphs/{graph_id}").json()["name"] == "Pipeline rinominata"
    assert client.get("/api/graphs").json()[0]["name"] == "Pipeline rinominata"

    deleted = client.delete(f"/api/graphs/{graph_id}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get("/api/graphs").json() == []
    assert client.get(f"/api/graphs/{graph_id}").status_code == 404
    assert client.delete(f"/api/graphs/{graph_id}").status_code == 404
    assert client.patch(f"/api/graphs/{graph_id}", json={"name": "Altro"}).status_code == 404


def test_conversations_patch_and_cascade_delete(web_lab):
    index, store, _, _, _ = web_lab
    client = _client(web_lab)

    created = client.post(
        "/api/conversations",
        json={"index_id": index.id, "title": "Chat iniziale"},
    )
    assert created.status_code == 200
    conv = created.json()
    conv_id = conv["id"]

    # Add a turn via /api/query (without rewrite/LLM call, using generate=False)
    turn_run = client.post(
        "/api/query",
        json={
            "question": "HTTPException",
            "generate": False,
            "conversation_id": conv_id,
            "conversation_revision": conv["revision"],
        },
    )
    assert turn_run.status_code == 200
    assert client.get(f"/api/conversations/{conv_id}").json()["turns"] == 1

    # Also save a memory summary through Store to verify cascade cleanup
    store.save_memory_summary(
        {
            "id": "sum-1",
            "conversation_id": conv_id,
            "policy_hash": "0" * 64,
            "through_sequence": 1,
            "summary": "Riassunto",
        }
    )

    assert client.patch(f"/api/conversations/{conv_id}", json={"title": "   "}).status_code == 422
    renamed = client.patch(f"/api/conversations/{conv_id}", json={"title": "Chat rinominata"})
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "Chat rinominata"
    assert client.get(f"/api/conversations/{conv_id}").json()["title"] == "Chat rinominata"

    # Lock held on conversation returns 409
    with client.app.state.locks.hold(f"conversation:{conv_id}"):
        assert client.delete(f"/api/conversations/{conv_id}").status_code == 409

    deleted = client.delete(f"/api/conversations/{conv_id}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(f"/api/conversations/{conv_id}").status_code == 404
    assert client.delete(f"/api/conversations/{conv_id}").status_code == 404
    assert client.get(f"/api/conversations?index_id={index.id}").json() == []
    assert store.conversation_turns(conv_id) == []
    assert store.memory_summary(conv_id, "0" * 64, 10) is None


def test_golden_datasets_rename_and_delete(web_lab):
    index, _, _, _, _ = web_lab
    client = _client(web_lab)

    created = client.post(
        "/api/datasets",
        json={
            "name": "Dataset iniziale",
            "index_id": index.id,
            "questions": [
                {
                    "id": "q-1",
                    "question": "How do I raise HTTPException?",
                    "expected_answer": "Raise HTTPException.",
                    "sources": [{"document_name": "errors.md", "quote": "Raise HTTPException"}],
                }
            ],
        },
    )
    assert created.status_code == 200
    dataset_id = created.json()["id"]

    assert client.patch(f"/api/datasets/{dataset_id}", json={"name": "   "}).status_code == 422
    renamed = client.patch(f"/api/datasets/{dataset_id}", json={"name": "Dataset rinominato"})
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Dataset rinominato"
    assert client.get(f"/api/datasets/{dataset_id}").json()["name"] == "Dataset rinominato"
    assert client.get("/api/datasets").json()[0]["name"] == "Dataset rinominato"

    deleted = client.delete(f"/api/datasets/{dataset_id}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get("/api/datasets").json() == []
    assert client.get(f"/api/datasets/{dataset_id}").status_code == 404
    assert client.delete(f"/api/datasets/{dataset_id}").status_code == 404
    assert client.patch(f"/api/datasets/{dataset_id}", json={"name": "Altro"}).status_code == 404


def test_runs_delete_and_live_lock_protection(web_lab):
    _, store, _, _, _ = web_lab
    client = _client(web_lab)

    run_resp = client.post("/api/query", json={"question": "HTTPException", "generate": False})
    assert run_resp.status_code == 200
    run_id = run_resp.json()["run_id"]
    assert client.get("/api/runs").json()[0]["id"] == run_id
    assert (store.root / "runs" / f"{run_id}.json").is_file()
    assert (store.root / "runs" / f"{run_id}.html").is_file()

    # Save judgment to ensure judgments row is also cleaned up
    store.save_judgment(run_id, {"status": "completed", "grades": None})

    with client.app.state.locks.hold(f"judge:{run_id}"):
        assert client.delete(f"/api/runs/{run_id}").status_code == 409

    # Running run cannot be deleted while live
    live_run_id = store.start_run()
    assert client.delete(f"/api/runs/{live_run_id}").status_code == 409

    deleted = client.delete(f"/api/runs/{run_id}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get(f"/api/runs/{run_id}").status_code == 404
    assert client.delete(f"/api/runs/{run_id}").status_code == 404
    assert all(r["id"] != run_id for r in client.get("/api/runs").json())
    assert not (store.root / "runs" / f"{run_id}.json").exists()
    assert not (store.root / "runs" / f"{run_id}.html").exists()
    assert not (store.root / "runs" / run_id).exists()
    assert store.load_judgment(run_id) is None
    assert store.load_web_metadata(run_id) == {}


def test_index_provenance_protection_and_unused_deletion(web_lab):
    index, _, _, _, _ = web_lab
    client = _client(web_lab)

    # 404 for unknown index
    missing_id = "f" * 64
    assert client.delete(f"/api/indexes/{missing_id}").status_code == 404

    # Active index cannot be deleted -> 409
    active_del = client.delete(f"/api/indexes/{index.id}")
    assert active_del.status_code == 409
    detail = active_del.json()["detail"].lower()
    assert "provenienza" in detail or "attivo" in detail

    # Create a second index with activate=False (unused draft)
    draft_resp = client.post(
        "/api/chunking/apply",
        json={
            "config": {"strategy": "tokens", "max_tokens": 12, "overlap": 2},
            "source_index_id": index.id,
            "activate": False,
        },
    )
    assert draft_resp.status_code == 200
    assert draft_resp.json()["active"] is False
    draft_id = draft_resp.json()["index_id"]
    assert draft_id != index.id

    # Run a query referencing draft_id (via index_id)
    run_resp = client.post(
        "/api/query",
        json={"question": "HTTPException", "generate": False, "index_id": draft_id},
    )
    assert run_resp.status_code == 200
    run_id = run_resp.json()["run_id"]

    # Deleting draft_id while referenced by run_id -> 409
    ref_del = client.delete(f"/api/indexes/{draft_id}")
    assert ref_del.status_code == 409
    assert "provenienza" in ref_del.json()["detail"].lower()

    # Also test multi-index Flowgraph source_index_ids protection
    baseline = client.get("/api/graphs/template/baseline").json()
    idx_node = next(n for n in baseline["nodes"] if n["type"] == "index_ref")
    idx_node["parameters"]["index_id"] = draft_id
    multi_run = client.post(
        "/api/query",
        json={"question": "HTTPException", "generate": False, "graph": baseline},
    )
    assert multi_run.status_code == 200
    multi_run_id = multi_run.json()["run_id"]

    # Delete first run; still referenced by multi_run_id -> 409
    assert client.delete(f"/api/runs/{run_id}").status_code == 200
    assert client.delete(f"/api/indexes/{draft_id}").status_code == 409

    # Delete second run; now draft_id is unreferenced and inactive -> 200
    assert client.delete(f"/api/runs/{multi_run_id}").status_code == 200
    ok_del = client.delete(f"/api/indexes/{draft_id}")
    assert ok_del.status_code == 200
    assert ok_del.json() == {"deleted": True}
    assert all(v["id"] != draft_id for v in client.get("/api/indexes").json()["versions"])
    assert client.delete(f"/api/indexes/{draft_id}").status_code == 404


def test_knowledge_graph_provenance_and_index_dependency_protection(web_lab):
    index, _, _, _, _ = web_lab
    client = _client(web_lab)

    assert client.delete(f"/api/knowledge/{'e' * 64}").status_code == 404

    # Create secondary index (not active) and build a KG on it
    draft_resp = client.post(
        "/api/chunking/apply",
        json={
            "config": {"strategy": "tokens", "max_tokens": 12, "overlap": 2},
            "source_index_id": index.id,
            "activate": False,
        },
    )
    assert draft_resp.status_code == 200
    sec_index_id = draft_resp.json()["index_id"]

    # Build KG1 (structure, local, no LLM) on sec_index_id -> becomes active KG for sec_index_id
    job1 = client.post(
        "/api/knowledge/jobs",
        json={"index_id": sec_index_id, "config": {"method": "structure"}},
    ).json()
    res1 = client.post(f"/api/knowledge/jobs/{job1['job_id']}/run").json()
    kg1_id = res1["graph"]["id"]

    # Active KG cannot be deleted -> 409
    active_kg_del = client.delete(f"/api/knowledge/{kg1_id}")
    assert active_kg_del.status_code == 409
    assert "provenienza" in active_kg_del.json()["detail"].lower()

    # Index with dependent KG cannot be deleted even though index is inactive -> 409
    dep_idx_del = client.delete(f"/api/indexes/{sec_index_id}")
    assert dep_idx_del.status_code == 409
    dep_detail = dep_idx_del.json()["detail"].lower()
    assert "graphrag" in dep_detail or "provenienza" in dep_detail

    # Run a Flowgraph query referencing kg1_id
    graph = client.get("/api/graphs/template/graphrag").json()
    for node in graph["nodes"]:
        if node["type"] == "index_ref":
            node["parameters"]["index_id"] = sec_index_id
        if node["type"] == "graph_retrieve":
            node["parameters"]["knowledge_graph_id"] = kg1_id
    kg_run = client.post(
        "/api/query",
        json={"question": "HTTPException", "generate": False, "graph": graph},
    )
    assert kg_run.status_code == 200
    kg_run_id = kg_run.json()["run_id"]

    # Build & activate KG2 (cooccurrence) on sec_index_id so KG1 is no longer active
    job2 = client.post(
        "/api/knowledge/jobs",
        json={"index_id": sec_index_id, "config": {"method": "cooccurrence"}},
    ).json()
    res2 = client.post(f"/api/knowledge/jobs/{job2['job_id']}/run").json()
    kg2_id = res2["graph"]["id"]
    assert kg2_id != kg1_id

    # KG1 is inactive, yet still referenced by kg_run_id -> 409
    ref_kg_del = client.delete(f"/api/knowledge/{kg1_id}")
    assert ref_kg_del.status_code == 409
    assert "provenienza" in ref_kg_del.json()["detail"].lower()

    # Delete kg_run_id -> now KG1 can be deleted cleanly
    assert client.delete(f"/api/runs/{kg_run_id}").status_code == 200
    ok_kg_del = client.delete(f"/api/knowledge/{kg1_id}")
    assert ok_kg_del.status_code == 200
    assert ok_kg_del.json() == {"deleted": True}
    assert client.get(f"/api/knowledge/{kg1_id}").status_code == 404
    assert all(
        v["id"] != kg1_id
        for v in client.get(f"/api/knowledge?index_id={sec_index_id}").json()["versions"]
    )


def test_resource_crud_strict_account_isolation(lab):
    from raglab.platform import create_app as create_platform_app

    _, store, counter, _ = lab
    app = create_platform_app(
        store.root,
        workspace_factory=lambda root, tok: create_app(root, tok, counter=counter),
    )
    alice, bob = TestClient(app), TestClient(app)
    assert (
        alice.post(
            "/api/auth/register",
            json={"username": "alice", "password": "test-password-12345", "claim_existing": True},
        ).status_code
        == 200
    )
    assert (
        bob.post(
            "/api/auth/register",
            json={"username": "bob", "password": "test-password-12345", "claim_existing": False},
        ).status_code
        == 200
    )

    alice_index_id = alice.get("/api/status").json()["index"]["id"]

    # Alice creates a draft index, graph version, conversation, dataset, run, and KG
    draft_idx = alice.post(
        "/api/chunking/apply",
        json={
            "config": {"strategy": "tokens", "max_tokens": 12, "overlap": 2},
            "source_index_id": alice_index_id,
            "activate": False,
        },
    ).json()["index_id"]

    graph = alice.get("/api/graphs/template/baseline").json()
    graph_id = alice.post("/api/graphs", json={"name": "Alice graph", "graph": graph}).json()["id"]
    conv_id = alice.post(
        "/api/conversations", json={"index_id": alice_index_id, "title": "Alice chat"}
    ).json()["id"]
    dataset_id = alice.post(
        "/api/datasets",
        json={
            "name": "Alice dataset",
            "index_id": alice_index_id,
            "questions": [
                {
                    "id": "q-1",
                    "question": "How do I raise HTTPException?",
                    "expected_answer": "Raise HTTPException.",
                    "sources": [{"document_name": "errors.md", "quote": "Raise HTTPException"}],
                }
            ],
        },
    ).json()["id"]
    run_id = alice.post(
        "/api/query", json={"question": "HTTPException", "generate": False}
    ).json()["run_id"]
    kg_job = alice.post(
        "/api/knowledge/jobs",
        json={"index_id": draft_idx, "config": {"method": "structure"}},
    ).json()
    kg_id = alice.post(f"/api/knowledge/jobs/{kg_job['job_id']}/run").json()["graph"]["id"]

    # Bob cannot rename or delete any of Alice's resources
    assert bob.patch(f"/api/graphs/{graph_id}", json={"name": "Hacked"}).status_code == 404
    assert bob.delete(f"/api/graphs/{graph_id}").status_code == 404
    assert bob.patch(f"/api/conversations/{conv_id}", json={"title": "Hacked"}).status_code == 404
    assert bob.delete(f"/api/conversations/{conv_id}").status_code == 404
    assert bob.patch(f"/api/datasets/{dataset_id}", json={"name": "Hacked"}).status_code == 404
    assert bob.delete(f"/api/datasets/{dataset_id}").status_code == 404
    assert bob.delete(f"/api/runs/{run_id}").status_code == 404
    assert bob.delete(f"/api/indexes/{draft_idx}").status_code == 404
    assert bob.delete(f"/api/knowledge/{kg_id}").status_code == 404

    # Alice's resources are all intact
    assert alice.get(f"/api/graphs/{graph_id}").json()["name"] == "Alice graph"
    assert alice.get(f"/api/conversations/{conv_id}").json()["title"] == "Alice chat"
    assert alice.get(f"/api/datasets/{dataset_id}").json()["name"] == "Alice dataset"
    assert alice.get(f"/api/runs/{run_id}").status_code == 200
    assert alice.get(f"/api/knowledge/{kg_id}").status_code == 200


def test_chunking_catalog_and_report_branding(web_lab):
    _, store, _, _, _ = web_lab
    client = _client(web_lab)
    catalog = client.get("/api/chunking/catalog").json()
    semantic = next(item for item in catalog if item["id"] == "semantic")
    assert "Qwen" not in semantic["description"]
    assert "embedding tramite OpenRouter" in semantic["description"]

    run_id = client.post("/api/query", json={"question": "HTTPException", "generate": False}).json()[
        "run_id"
    ]
    html = (store.root / "runs" / f"{run_id}.html").read_text(encoding="utf-8")
    assert f"<title>AI Studio — {run_id}</title>" in html


def test_delete_index_conflicts_when_referenced_by_conversation(web_lab):
    index, _, _, _, _ = web_lab
    client = _client(web_lab)
    old_index = client.post(
        "/api/chunking/apply",
        json={
            "config": {"strategy": "tokens", "max_tokens": 14, "overlap": 2},
            "source_index_id": index.id,
            "activate": False,
        },
    ).json()["index_id"]

    conv_id = client.post(
        "/api/conversations",
        json={"index_id": old_index, "title": "Chat legata a vecchio indice"},
    ).json()["id"]

    blocked = client.delete(f"/api/indexes/{old_index}")
    assert blocked.status_code == 409, blocked.text
    assert "conversazioni" in blocked.json()["detail"].lower()

    assert client.delete(f"/api/conversations/{conv_id}").status_code == 200
    assert client.delete(f"/api/indexes/{old_index}").status_code == 200
