import json
from functools import partial

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from raglab.api import create_app
from raglab.endpoint_tools import (
    MAX_RESPONSE,
    EndpointTool,
    call_endpoint,
    endpoint,
    save_endpoint,
    validate_arguments,
)
from raglab.generation import ConfigurationError, GenerationError
from raglab.graph_studio import CATEGORIES, execution_plan, node_catalog
from raglab.graphs import Edge, Graph, Node
from raglab.pipeline import Ledger
from raglab.service import query
from raglab.storage import Store

SCHEMA = {
    "type": "object",
    "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
    "required": ["a", "b"],
    "additionalProperties": False,
}


def config(**updates):
    return EndpointTool(
        name="somma",
        description="Somma due numeri",
        url="http://localhost:8766/somma",
        input_schema=SCHEMA,
        **updates,
    )


def graph_for(identifier=None):
    return Graph(
        kind="query",
        result_node="agent",
        nodes=(
            Node(id="q", type="query"),
            Node(
                id="tools",
                type="tools",
                parameters={"enabled": [], "custom_tools": [identifier] if identifier else []},
            ),
            Node(id="agent", type="react_agent", parameters={"max_tool_calls": 1}),
        ),
        edges=(
            Edge(source="q", source_port="query", target="agent", target_port="query"),
            Edge(source="tools", source_port="tools", target="agent", target_port="tools"),
        ),
    )


def test_registry_create_update_delete_and_token_is_never_public(lab, tmp_path):
    _, store, counter, _ = lab
    client = TestClient(create_app(store.root, counter=counter))
    body = config(token="private-endpoint-secret").model_dump(mode="json", exclude={"token"})
    response = client.post("/api/tools/endpoints", json={**body, "token": "private-endpoint-secret"})
    assert response.status_code == 200, response.text
    public = response.json()
    assert public["has_token"] and "token" not in public and "secret" not in public
    identifier = public["id"]
    saved_text = (store.root / ".endpoint-tools" / f"{identifier}.json").read_text(encoding="utf-8")
    assert "private-endpoint-secret" not in saved_text
    assert endpoint(store, identifier, private=True)["token"] == "private-endpoint-secret"
    response = client.post(
        f"/api/tools/endpoints/{identifier}", json={**body, "description": "Nuova descrizione"}
    )
    assert response.status_code == 200 and response.json()["has_token"]
    assert endpoint(store, identifier, private=True)["token"] == "private-endpoint-secret"
    assert client.post("/api/tools/endpoints", json=body).status_code == 422
    with pytest.raises(ValueError, match="questo account"):
        endpoint(Store(tmp_path / "other-account"), identifier)
    response = client.post(f"/api/tools/endpoints/{identifier}", json={**body, "token": ""})
    assert not response.json()["has_token"] and not endpoint(store, identifier, private=True)["token"]
    assert len(client.get("/api/tools/endpoints").json()) == 1
    assert client.post(f"/api/tools/endpoints/{identifier}/delete", json={}).status_code == 200
    assert client.get("/api/tools/endpoints").json() == []


def test_agent_sees_selected_tool_schema_calls_python_endpoint_and_records_result(lab, monkeypatch):
    from examples.custom_tools import app

    base, store, counter, retrieval = lab
    public = save_endpoint(store, config())
    python_server = TestClient(app)
    calls, payloads = [], []

    def transport(request):
        calls.append(json.loads(request.content))
        response = python_server.post("/somma", json=calls[-1])
        return httpx.Response(response.status_code, json=response.json())

    monkeypatch.setattr(
        "raglab.agent_runtime.call_endpoint", partial(call_endpoint, transport=httpx.MockTransport(transport))
    )

    class Agent:
        def complete_json(self, system, payload):
            payloads.append(payload)
            result = (
                {"action": "tool", "tool": "somma", "arguments": {"a": 2, "b": 5}}
                if not payload["observations"]
                else {"action": "final", "answer": "7", "citations": [], "abstained": False}
            )
            return json.dumps(result), {"llm_requests_attempted": 1, "cost": 0.0}

    result = query(
        "Somma 2 e 5",
        base,
        store,
        counter,
        retrieval,
        graph=graph_for(public["id"]),
        generate=True,
        task_generator=Agent(),
    )
    assert result["status"] == "completed", result.get("error")
    assert payloads[0]["tools"] == [
        {"name": "somma", "description": "Somma due numeri", "inputSchema": SCHEMA}
    ]
    assert calls == [{"a": 2, "b": 5}]
    assert json.loads(payloads[1]["observations"][0]["observation"]) == {"risultato": 7}
    assert result["agents"]["agent"]["tool_calls"][0]["endpoint_id"] == public["id"]
    assert result["pipeline"]["requests_attempted"] == 3
    assert "endpoint_tool" in {c["kind"] for c in result["pipeline"]["calls"]}
    result = query(
        "Somma", base, store, counter, retrieval, graph=graph_for(), generate=True, task_generator=Agent()
    )
    assert result["status"] == "failed" and "non collegato" in result["error"]
    assert len(calls) == 1


@pytest.mark.parametrize("arguments", [{"a": 2}, {"a": "2", "b": 5}, {"a": 2, "b": 5, "extra": 1}])
def test_invalid_arguments_never_contact_endpoint_or_consume_request_budget(lab, arguments):
    _, store, _, _ = lab
    tool = endpoint(store, save_endpoint(store, config())["id"], private=True)
    ledger = Ledger(store, store.start_run())
    calls = []
    with pytest.raises(ValueError):
        call_endpoint(
            tool,
            arguments,
            ledger=ledger,
            transport=httpx.MockTransport(lambda request: calls.append(request)),
        )
    assert not calls and not ledger.calls and ledger.reserved_calls == 0


@pytest.mark.parametrize("case", ["http", "redirect", "invalid_json", "timeout", "large"])
def test_endpoint_errors_are_bounded_counted_and_do_not_expose_credentials(lab, case):
    _, store, _, _ = lab
    tool = endpoint(store, save_endpoint(store, config(token="private-secret"))["id"], private=True)
    calls = []

    def server(request):
        calls.append(request)
        assert request.headers["authorization"] == "Bearer private-secret"
        if case == "timeout":
            raise httpx.ReadTimeout("private-secret", request=request)
        return {
            "http": httpx.Response(500),
            "redirect": httpx.Response(307, headers={"Location": "/other"}),
            "invalid_json": httpx.Response(
                200, content=b"not json", headers={"content-type": "application/json"}
            ),
            "large": httpx.Response(200, content=b"x" * (MAX_RESPONSE + 1)),
        }[case]

    ledger = Ledger(store, store.start_run())
    with pytest.raises(GenerationError) as error:
        call_endpoint(tool, {"a": 2, "b": 5}, ledger=ledger, transport=httpx.MockTransport(server))
    assert "private-secret" not in str(error.value)
    assert len(calls) == 1 and ledger.summary()["requests_attempted"] == 1
    assert ledger.calls[0]["status"] == "failed"


def test_budget_blocks_http_call_before_network(lab):
    _, store, _, _ = lab
    tool = endpoint(store, save_endpoint(store, config())["id"], private=True)
    ledger = Ledger(store, store.start_run(), max_calls=1)
    calls = []

    def server(request):
        calls.append(request)
        return httpx.Response(200, json=7)

    transport = httpx.MockTransport(server)
    assert call_endpoint(tool, {"a": 2, "b": 5}, ledger=ledger, transport=transport) == 7
    with pytest.raises(ConfigurationError):
        call_endpoint(tool, {"a": 2, "b": 5}, ledger=ledger, transport=transport)
    assert len(calls) == 1


def test_missing_endpoint_blocks_pipeline_before_agent_call(lab):
    base, store, _, _ = lab
    from raglab.embeddings import EmbeddingConfig

    plan = execution_plan(graph_for("f" * 32), base, store, EmbeddingConfig(), generate=True)
    assert not plan["can_run"] and "Tool personalizzato" in " ".join(plan["warnings"])


def test_schema_local_refs_work_and_external_refs_are_rejected():
    values = config().model_dump(exclude={"input_schema"})
    schema = {
        "type": "object",
        "properties": {"n": {"$ref": "#/$defs/N"}},
        "$defs": {"N": {"type": "integer"}},
    }
    tool = EndpointTool(**values, input_schema=schema)
    validate_arguments(tool.model_dump(), {"n": 2})
    with pytest.raises(ValueError):
        validate_arguments(tool.model_dump(), {"n": "two"})
    schema["properties"]["n"]["$ref"] = "http://localhost/private"
    with pytest.raises(ValidationError, match="riferimenti"):
        EndpointTool(**values, input_schema=schema)


def test_all_node_types_have_one_category_with_rag_and_agent_architectures():
    nodes = node_catalog()
    assert {n["category"] for n in nodes} == set(CATEGORIES)
    assert len({n["type"] for n in nodes}) == len(nodes)
    assert next(n for n in nodes if n["type"] == "self_rag")["category"] == "rag"
    assert next(n for n in nodes if n["type"] == "react_agent")["category"] == "agents"


def test_authenticated_accounts_cannot_access_each_others_endpoints(tmp_path, lab):
    from raglab.platform import create_app as platform_app

    _, _, counter, _ = lab
    app = platform_app(
        tmp_path / "platform", workspace_factory=lambda root, tokens: create_app(root, counter=counter)
    )
    first, second, anonymous = TestClient(app), TestClient(app), TestClient(app)
    assert anonymous.get("/api/tools/endpoints").status_code == 401
    for client, username in [(first, "first_user"), (second, "second_user")]:
        assert (
            client.post(
                "/api/auth/register", json={"username": username, "password": "local-test-password"}
            ).status_code
            == 200
        )
    body = config().model_dump(mode="json", exclude={"token"})
    identifier = first.post("/api/tools/endpoints", json=body).json()["id"]
    assert first.get("/api/tools/endpoints").json()[0]["id"] == identifier
    assert second.get("/api/tools/endpoints").json() == []
    assert second.post(f"/api/tools/endpoints/{identifier}", json=body).status_code == 422
    assert (
        second.post(
            f"/api/tools/endpoints/{identifier}/test", json={"arguments": {"a": 2, "b": 5}}
        ).status_code
        == 422
    )


def test_manual_test_validates_schema_and_reports_plain_text_response(lab, monkeypatch):
    _, store, counter, _ = lab
    identifier = save_endpoint(store, config())["id"]
    calls = []

    def server(request):
        calls.append(request)
        return httpx.Response(200, text="sette")

    monkeypatch.setattr(
        "raglab.endpoint_tools.call_endpoint", partial(call_endpoint, transport=httpx.MockTransport(server))
    )
    client = TestClient(create_app(store.root, counter=counter))
    assert (
        client.post(f"/api/tools/endpoints/{identifier}/test", json={"arguments": {"a": "two"}}).status_code
        == 422
    )
    assert not calls
    assert (
        client.post(f"/api/tools/endpoints/{identifier}/test", json={"arguments": {"a": 2, "b": 5}}).json()[
            "result"
        ]
        == "sette"
    )
    assert len(calls) == 1
