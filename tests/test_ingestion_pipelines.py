from __future__ import annotations

from fastapi.testclient import TestClient

from raglab.api import create_app


def test_ingestion_pipelines_crud_and_validation(tmp_path, counter):
    app = create_app(tmp_path / "ws", counter=counter)
    client = TestClient(app)

    # 1. Initially empty
    res_list = client.get("/api/ingestion-pipelines")
    assert res_list.status_code == 200
    assert res_list.json() == []

    # 2. Blank name is rejected with 422
    res_blank = client.post("/api/ingestion-pipelines", json={"name": "   "})
    assert res_blank.status_code == 422

    # 3. Create a named pipeline with custom chunking and parsing
    res_create = client.post(
        "/api/ingestion-pipelines",
        json={
            "name": "Contratti PDF + Recursive 512",
            "description": "Pipeline per contratti lunghi con OCR forzato",
            "parsing": {"mode": "layout", "ocr": "all", "table_detection": "lines"},
            "chunking": {"strategy": "recursive", "max_tokens": 512, "overlap": 64},
            "collection_mode": "append",
            "prepare_embeddings": True,
            "late_chunking_mode": "off",
        },
    )
    assert res_create.status_code == 200, res_create.text
    created = res_create.json()
    assert created["name"] == "Contratti PDF + Recursive 512"
    assert created["description"] == "Pipeline per contratti lunghi con OCR forzato"
    assert created["parsing"]["ocr"] == "all"
    assert created["parsing"]["table_detection"] == "lines"
    assert created["chunking"]["strategy"] == "recursive"
    assert created["chunking"]["max_tokens"] == 512
    assert created["collection_mode"] == "append"
    assert created["prepare_embeddings"] is True
    pipeline_id = created["id"]
    created_at = created["created_at"]

    # 4. List returns created pipeline
    res_list2 = client.get("/api/ingestion-pipelines")
    assert res_list2.status_code == 200
    assert len(res_list2.json()) == 1
    assert res_list2.json()[0]["id"] == pipeline_id

    # 5. Update existing pipeline preserves created_at and updates updated_at
    res_update = client.post(
        "/api/ingestion-pipelines",
        json={
            "id": pipeline_id,
            "name": "Contratti PDF v2",
            "description": "Aggiornata",
            "parsing": {"mode": "text", "ocr": "off", "table_detection": "none"},
            "chunking": {"strategy": "tokens", "max_tokens": 256, "overlap": 32},
            "collection_mode": "replace",
            "prepare_embeddings": False,
            "late_chunking_mode": "off",
        },
    )
    assert res_update.status_code == 200, res_update.text
    updated = res_update.json()
    assert updated["id"] == pipeline_id
    assert updated["name"] == "Contratti PDF v2"
    assert updated["created_at"] == created_at
    assert updated["updated_at"] >= created["updated_at"]
    assert updated["prepare_embeddings"] is False

    # 6. Delete pipeline & 404 on missing
    res_del = client.delete(f"/api/ingestion-pipelines/{pipeline_id}")
    assert res_del.status_code == 200
    assert res_del.json() == {"deleted": True, "id": pipeline_id}
    assert client.get("/api/ingestion-pipelines").json() == []

    res_del_missing = client.delete(f"/api/ingestion-pipelines/{pipeline_id}")
    assert res_del_missing.status_code == 404


def test_quick_index_accepts_saved_pipeline_parsing_and_chunking(tmp_path, counter):
    app = create_app(tmp_path / "ws", counter=counter)
    client = TestClient(app)

    upload = client.post(
        "/api/documents/upload",
        files={
            "files": (
                "manual.md",
                (
                    b"# Sezione 1\n\nContenuto tecnico dettagliato per testare il chunking.\n\n"
                    b"# Sezione 2\n\nAltro contenuto.\n"
                ),
            )
        },
    )
    assert upload.status_code == 200, upload.text
    import_id = upload.json()["id"]

    res = client.post(
        f"/api/imports/{import_id}/quick-index",
        json={
            "collection_mode": "replace",
            "prepare_embeddings": False,
            "late_chunking_mode": "off",
            "parsing": {"mode": "text", "ocr": "off"},
            "chunking": {"strategy": "recursive", "max_tokens": 256, "overlap": 32},
        },
    )
    assert res.status_code == 200, res.text
    payload = res.json()
    assert payload["active"] is True
    assert payload["documents"] == 1
    assert payload["chunks"] >= 1

    status = client.get("/api/status").json()
    assert status["index"]["chunk_config"]["strategy"] == "recursive"
    assert status["index"]["chunk_config"]["max_tokens"] == 256
