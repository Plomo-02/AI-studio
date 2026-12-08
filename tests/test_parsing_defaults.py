from fastapi.testclient import TestClient

from raglab.api import create_app


def upload(client):
    response = client.post(
        "/api/documents/upload",
        files={"files": ("prices.md", b"| Name | Price |\n| --- | --- |\n| Alpha | 10 |\n")},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_defaults_persist_in_workspace_across_restart_and_recover_from_corrupt_file(tmp_path, counter):
    ws = tmp_path / "ws"
    client = TestClient(create_app(ws, counter=counter))
    values = client.get("/api/parsing-defaults").json()
    values["config"].update(table_strategy="json", ocr="off", image_strategy="skip")
    values.update(max_calls=0, max_tokens=12000)

    saved = client.post("/api/parsing-defaults", json=values)
    assert saved.status_code == 200, saved.text
    assert saved.json() == values
    assert client.get("/api/imports").json() == []

    # Legacy account parsing-defaults endpoint is gone
    assert client.get("/api/account/parsing-defaults").status_code == 404

    restarted = TestClient(create_app(ws, counter=counter))
    assert restarted.get("/api/parsing-defaults").json() == values

    # Corrupted file degrades cleanly to default ParsingDefaults instead of HTTP 500
    (ws / "parsing-defaults.json").write_text("{corrupt json", encoding="utf-8")
    recovered = restarted.get("/api/parsing-defaults")
    assert recovered.status_code == 200
    assert recovered.json()["config"]["table_strategy"] == "header_rows"


def test_new_uploads_inherit_snapshots_and_explicit_overrides_still_work(tmp_path, counter):
    client = TestClient(create_app(tmp_path / "ws", counter=counter))
    values = client.get("/api/parsing-defaults").json()
    values["config"].update(table_strategy="json", ocr="off", image_strategy="skip")
    values["max_calls"] = 0
    assert client.post("/api/parsing-defaults", json=values).status_code == 200

    original = upload(client)
    assert (
        original["parsing_config"]["table_strategy"] == "json"
        and original["parsing_budget"]["max_calls"] == 0
    )

    values["config"]["table_strategy"] = "key_value"
    assert client.post("/api/parsing-defaults", json=values).status_code == 200
    newer = upload(client)
    assert newer["parsing_config"]["table_strategy"] == "key_value"

    planned = client.post(f"/api/imports/{original['id']}/plan", json={}).json()
    assert planned["config"]["table_strategy"] == "json"
    assert client.post(f"/api/imports/{original['id']}/parse", json={}).status_code == 200
    stored = client.get(f"/api/imports/{original['id']}").json()
    assert '"headers"' in stored["documents"][0]["text"]

    config = {**original["parsing_config"], "table_strategy": "html"}
    changed = client.post(f"/api/imports/{original['id']}/parse", json={"config": config})
    assert changed.status_code == 200 and "<table>" in changed.json()["documents"][0]["text"]
    assert client.get("/api/parsing-defaults").json()["config"]["table_strategy"] == "key_value"
    assert len(client.get(f"/api/imports/{original['id']}").json()["parsing_runs"]) == 2


def test_invalid_defaults_and_role_updates_do_not_reset_parsing_defaults(tmp_path, counter):
    client = TestClient(create_app(tmp_path / "ws", counter=counter))
    values = client.get("/api/parsing-defaults").json()
    values["config"]["image_strategy"] = "skip"
    assert client.post("/api/parsing-defaults", json=values).status_code == 200

    assert (
        client.put("/api/providers/roles", json={"generation_model": "vendor/new-model"}).status_code == 200
    )
    assert client.get("/api/parsing-defaults").json()["config"]["image_strategy"] == "skip"

    assert client.post("/api/parsing-defaults", json={"config": {"ocr": "invalid"}}).status_code == 422
    assert client.get("/api/parsing-defaults").json() == values
