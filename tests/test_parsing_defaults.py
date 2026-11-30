from fastapi.testclient import TestClient
from test_user_platform import PASSWORD, platform, register


def upload(client):
    response = client.post(
        "/api/documents/upload",
        files={"files": ("prices.md", b"| Name | Price |\n| --- | --- |\n| Alpha | 10 |\n")},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_defaults_persist_per_account_without_files_and_preserve_credentials(lab):
    app = platform(lab)
    alice, bob = TestClient(app), TestClient(app)
    account = register(alice, "alice")
    register(bob, "bob")
    result = alice.post(
        "/api/account/settings",
        json={
            "settings": account["settings"],
            "key_action": "replace",
            "api_key": "test-personal-key",
            "persist_key": True,
        },
    )
    assert result.status_code == 200
    values = alice.get("/api/account/parsing-defaults").json()
    values["config"].update(table_strategy="json", ocr="off", image_strategy="skip")
    values.update(max_calls=0, max_tokens=12000)
    saved = alice.post("/api/account/parsing-defaults", json=values)
    assert saved.status_code == 200, saved.text
    assert saved.json()["settings"]["parsing"] == values
    assert saved.json()["key_configured"] and "test-personal-key" not in saved.text
    assert bob.get("/api/account/parsing-defaults").json()["config"]["table_strategy"] == "header_rows"
    assert alice.get("/api/imports").json() == []
    restarted = TestClient(platform(lab))
    assert (
        restarted.post("/api/auth/login", json={"username": "alice", "password": PASSWORD}).status_code == 200
    )
    assert restarted.get("/api/account/parsing-defaults").json() == values
    assert restarted.get("/api/account").json()["key_configured"]


def test_new_uploads_inherit_snapshots_and_explicit_overrides_still_work(lab):
    client = TestClient(platform(lab))
    register(client, "alice")
    values = client.get("/api/account/parsing-defaults").json()
    values["config"].update(table_strategy="json", ocr="off", image_strategy="skip")
    values["max_calls"] = 0
    assert client.post("/api/account/parsing-defaults", json=values).status_code == 200
    original = upload(client)
    assert (
        original["parsing_config"]["table_strategy"] == "json"
        and original["parsing_budget"]["max_calls"] == 0
    )
    values["config"]["table_strategy"] = "key_value"
    assert client.post("/api/account/parsing-defaults", json=values).status_code == 200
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
    assert client.get("/api/account/parsing-defaults").json()["config"]["table_strategy"] == "key_value"
    assert len(client.get(f"/api/imports/{original['id']}").json()["parsing_runs"]) == 2


def test_invalid_defaults_and_older_model_settings_payloads_do_not_reset_defaults(lab):
    client = TestClient(platform(lab))
    user = register(client, "alice")
    values = client.get("/api/account/parsing-defaults").json()
    values["config"]["image_strategy"] = "skip"
    assert client.post("/api/account/parsing-defaults", json=values).status_code == 200
    settings = user["settings"]
    settings.pop("parsing")
    settings["model"] = "vendor/new-model"
    assert client.post("/api/account/settings", json={"settings": settings}).status_code == 200
    assert client.get("/api/account/parsing-defaults").json()["config"]["image_strategy"] == "skip"
    assert (
        client.post("/api/account/parsing-defaults", json={"config": {"ocr": "invalid"}}).status_code == 422
    )
    assert client.get("/api/account/parsing-defaults").json() == values
