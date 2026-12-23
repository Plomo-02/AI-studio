from __future__ import annotations

from fastapi.testclient import TestClient

from raglab.api import create_app


def test_folder_upload_preserves_relative_paths_and_rejects_traversal(tmp_path, counter):
    app = create_app(tmp_path / "ws", counter=counter)
    client = TestClient(app)

    bad = client.post(
        "/api/documents/upload",
        files=[("files", ("../secret.md", b"# Secret\n\nDenied.\n"))],
    )
    assert bad.status_code == 422

    upload = client.post(
        "/api/documents/upload",
        files=[
            ("files", ("api.md", b"# API\n\nDocumentazione API.\n")),
            ("files", ("servizi/aster.md", b"# Aster\n\nIl timeout di Aster e 17 secondi.\n")),
        ],
    )
    assert upload.status_code == 200, upload.text
    import_id = upload.json()["id"]

    res = client.post(
        f"/api/imports/{import_id}/quick-index",
        json={"prepare_embeddings": False, "index_name": "Novera Corpus"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["name"] == "Novera Corpus"

    status = client.get("/api/status").json()
    assert status["index"]["name"] == "Novera Corpus"
    assert set(status["index"]["names"]) == {"api.md", "servizi/aster.md"}


def test_multi_rag_index_naming_renaming_and_switching(tmp_path, counter):
    app = create_app(tmp_path / "ws", counter=counter)
    client = TestClient(app)

    up1 = client.post(
        "/api/documents/upload",
        files=[("files", ("contratti.md", b"# Contratto\n\nClausola penale 10%.\n"))],
    )
    idx1 = client.post(
        f"/api/imports/{up1.json()['id']}/quick-index",
        json={"prepare_embeddings": False, "index_name": "Contratti"},
    ).json()["index_id"]

    up2 = client.post(
        "/api/documents/upload",
        files=[("files", ("manuale.md", b"# Manuale\n\nGuida operativa.\n"))],
    )
    idx2 = client.post(
        f"/api/imports/{up2.json()['id']}/quick-index",
        json={
            "prepare_embeddings": False,
            "chunking": {"strategy": "recursive", "max_tokens": 256, "overlap": 32},
        },
    ).json()["index_id"]

    # Rename idx2
    rename = client.patch(f"/api/indexes/{idx2}", json={"name": "Manuali Tecnici"})
    assert rename.status_code == 200, rename.text
    assert rename.json() == {"id": idx2, "name": "Manuali Tecnici"}

    # Unknown index returns 404
    assert client.patch("/api/indexes/" + ("0" * 64), json={"name": "X"}).status_code == 404

    indexes = client.get("/api/indexes").json()
    by_id = {item["id"]: item for item in indexes["versions"]}
    assert by_id[idx1]["name"] == "Contratti"
    assert by_id[idx2]["name"] == "Manuali Tecnici"

    detail1 = client.get(f"/api/indexes/{idx1}").json()
    assert detail1["name"] == "Contratti"

    # Switch back to idx1
    act = client.post(f"/api/indexes/{idx1}/activate")
    assert act.status_code == 200
    assert client.get("/api/status").json()["index"]["id"] == idx1
    assert client.get("/api/status").json()["index"]["name"] == "Contratti"


def test_golden_dataset_import_falls_back_to_unique_basename(tmp_path, counter):
    app = create_app(tmp_path / "ws", counter=counter)
    client = TestClient(app)

    up = client.post(
        "/api/documents/upload",
        files=[("files", ("aster.md", b"# Aster\n\nIl timeout di Aster e 17 secondi.\n"))],
    )
    idx_id = client.post(
        f"/api/imports/{up.json()['id']}/quick-index",
        json={"prepare_embeddings": False, "index_name": "Flat Corpus"},
    ).json()["index_id"]

    res = client.post(
        "/api/datasets/import",
        json={
            "name": "Novera",
            "index_id": idx_id,
            "format": "json",
            "content": (
                '{"questions":[{"id":"aster-timeout","question":"Timeout?",'
                '"expected_answer":"17 secondi","sources":[{"document_name":"servizi/aster.md",'
                '"quote":"Il timeout di Aster e 17 secondi."}]}]}'
            ),
        },
    )
    assert res.status_code == 200, res.text
    assert res.json()["questions"][0]["evidence_sets"][0][0]["start"] >= 0

    # Ambiguous basename across two folders must be rejected
    up2 = client.post(
        "/api/documents/upload",
        files=[
            ("files", ("a/note.md", b"# A\n\nContenuto univoco A.\n")),
            ("files", ("b/note.md", b"# B\n\nContenuto univoco B.\n")),
        ],
    )
    idx2 = client.post(
        f"/api/imports/{up2.json()['id']}/quick-index",
        json={"prepare_embeddings": False},
    ).json()["index_id"]
    ambiguous = client.post(
        "/api/datasets/import",
        json={
            "name": "Ambiguous",
            "index_id": idx2,
            "format": "json",
            "content": (
                '{"questions":[{"id":"q1","question":"Q?",'
                '"expected_answer":"A","sources":[{"document_name":"note.md",'
                '"quote":"Contenuto univoco A."}]}]}'
            ),
        },
    )
    assert ambiguous.status_code == 422
    assert "ambiguo" in ambiguous.text


def test_delete_index_force_overrides_active_and_provenance_guards(tmp_path, counter):
    app = create_app(tmp_path / "ws", counter=counter)
    client = TestClient(app)

    up = client.post(
        "/api/documents/upload",
        files=[("files", ("doc.md", b"# Doc\n\nContenuto test.\n"))],
    )
    idx_id = client.post(
        f"/api/imports/{up.json()['id']}/quick-index",
        json={"prepare_embeddings": False, "index_name": "Da eliminare"},
    ).json()["index_id"]

    # Without force, deleting the active index returns 409
    blocked = client.delete(f"/api/indexes/{idx_id}")
    assert blocked.status_code == 409

    # With force=true, it deletes the index and removes its custom name
    forced = client.delete(f"/api/indexes/{idx_id}?force=true")
    assert forced.status_code == 200
    assert forced.json() == {"deleted": True}
    assert client.get("/api/indexes").json()["versions"] == []
    assert client.get("/api/status").json()["index"] is None
