from __future__ import annotations

import time

from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.smart_search import SearchDimension, SmartSearchOptimizer


def test_smart_search_optimizer_stratified_warmup_tpe_and_zoom():
    dims = [
        SearchDimension("r.top_k", "r", "top_k", "int", (2, 3, 4, 5, 6, 8, 10), "top_k"),
        SearchDimension("r.mode", "r", "mode", "choice", ("bm25", "dense", "hybrid"), "mode"),
        SearchDimension("c.tokens", "c", "context_tokens", "int", (800, 1200, 1600, 2400), "tokens"),
        SearchDimension("rr.__enabled__", "rr", "__enabled__", "toggle", (True, False), "rerank"),
    ]
    opt = SmartSearchOptimizer(dims, budget=24, seed=7)
    assert opt.warmup_count == 8

    # Warmup should cover all mode choices and never emit duplicates
    seen_keys = set()
    warmup_modes = set()
    for _ in range(24):
        cfg = opt.ask()
        assert cfg is not None
        key = tuple(sorted(cfg.items()))
        assert key not in seen_keys
        seen_keys.add(key)
        if len(seen_keys) <= opt.warmup_count:
            warmup_modes.add(cfg["r.mode"])
        # Synthetic objective favoring hybrid + top_k=6 + rerank=True
        score = (
            (1.0 if cfg["r.mode"] == "hybrid" else 0.2)
            + (0.5 if cfg["rr.__enabled__"] else 0.0)
            - abs(cfg["r.top_k"] - 6) * 0.1
        )
        opt.tell(cfg, score)

    assert warmup_modes == {"bm25", "dense", "hybrid"}

    # Coordinate zoom produces unseen adjacent numeric neighbors
    neighbors = opt.zoom_neighbors(
        {"r.top_k": 6, "r.mode": "hybrid", "c.tokens": 1200, "rr.__enabled__": True},
        max_neighbors=4,
    )
    assert len(neighbors) <= 4
    for nb in neighbors:
        assert tuple(sorted(nb.items())) not in seen_keys


def test_smart_search_experiment_end_to_end(tmp_path, counter):
    app = create_app(tmp_path / "ws", counter=counter)
    client = TestClient(app)

    up = client.post(
        "/api/documents/upload",
        files=[
            (
                "files",
                (
                    "guide.md",
                    (
                        b"# Guida Aster\n\nIl timeout di Aster e 17 secondi.\n\n"
                        b"# Guida Boreal\n\nIl timeout di Boreal e 29 secondi.\n\n"
                        b"# Guida Cobalto\n\nLa porta di Cobalto e 8081.\n"
                    ),
                ),
            )
        ],
    )
    assert up.status_code == 200, up.text
    idx_id = client.post(
        f"/api/imports/{up.json()['id']}/quick-index",
        json={"prepare_embeddings": False, "index_name": "Smart Test"},
    ).json()["index_id"]

    ds_res = client.post(
        "/api/datasets/import",
        json={
            "name": "Smart DS",
            "index_id": idx_id,
            "format": "json",
            "content": (
                '{"questions":['
                '{"id":"q1","split":"dev","question":"Timeout Aster?","expected_answer":"17",'
                '"sources":[{"document_name":"guide.md","quote":"Il timeout di Aster e 17 secondi."}]},'
                '{"id":"q2","split":"dev","question":"Timeout Boreal?","expected_answer":"29",'
                '"sources":[{"document_name":"guide.md","quote":"Il timeout di Boreal e 29 secondi."}]},'
                '{"id":"q3","split":"test","question":"Porta Cobalto?","expected_answer":"8081",'
                '"sources":[{"document_name":"guide.md","quote":"La porta di Cobalto e 8081."}]}'
                "]}"
            ),
        },
    )
    assert ds_res.status_code == 200, ds_res.text
    ds_id = ds_res.json()["id"]

    graph = client.get("/api/graphs/template/baseline").json()
    payload = {
        "name": "Smart Test Run",
        "mode": "smart_search",
        "smart_budget": "fast",
        "index_id": idx_id,
        "dataset_id": ds_id,
        "graph": graph,
        "objective": "evidence_recall_at_5",
        "evaluation_k": 5,
        "max_runs": 2000,
        "max_api_calls": 100,
        "validate_test": True,
    }

    plan_res = client.post("/api/experiments/plan", json=payload)
    assert plan_res.status_code == 200, plan_res.text
    plan_data = plan_res.json()
    assert plan_data["can_run"] is True
    assert plan_data["smart_search"]["budget"] == "fast"
    assert plan_data["smart_search"]["space_size"] > 10

    run_res = client.post("/api/experiments", json=payload)
    assert run_res.status_code == 200, run_res.text
    exp_id = run_res.json()["id"]

    report = None
    for _ in range(100):
        detail = client.get(f"/api/experiments/{exp_id}")
        assert detail.status_code == 200
        report = detail.json()
        if report["status"] != "running":
            break
        time.sleep(0.1)

    assert report is not None
    assert report["status"] == "completed", report.get("error")
    assert report["best"] is not None
    assert len(report["variants"]) >= 5
    phases = {v.get("phase") for v in report["variants"]}
    assert "baseline" in phases
    assert "warmup" in phases

    apply_res = client.post(
        f"/api/experiments/{exp_id}/apply",
        json={"graph": graph, "variant_id": None},
    )
    assert apply_res.status_code == 200, apply_res.text
    assert apply_res.json()["graph"]["nodes"]
