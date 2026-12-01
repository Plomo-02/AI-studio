import json
import threading
import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from raglab.agent_models import AgentConfig
from raglab.agent_tools import Connection, MCPClient, connection, save_connection
from raglab.api import create_app
from raglab.decisions import DecisionConnection, decide, save
from raglab.generation import GenerationError
from raglab.graphs import Edge, Graph, Node
from raglab.mcp_oauth import raw_connection
from raglab.pipeline import Ledger
from raglab.pipeline_models import MemoryConfig, QueryBundle, SearchInput
from raglab.service import query


def edge(source, port, target, inlet):
    return Edge(source=source, source_port=port, target=target, target_port=inlet)


def final(text):
    return {"action": "final", "answer": text, "citations": [], "abstained": False}


class Model:
    def __init__(self, *responses):
        self.responses, self.calls = iter(responses), []

    def complete_json(self, system, payload):
        self.calls.append(payload)
        return json.dumps(next(self.responses)), {"requests_attempted": 1, "cost": 0.0}


def agent_graph(kind="agent_loop", **parameters):
    return Graph(
        kind="query",
        result_node="a",
        nodes=(Node(id="q", type="query"), Node(id="a", type=kind, parameters=parameters)),
        edges=(edge("q", "query", "a", "query"),),
    )


@pytest.mark.parametrize("provider", ["jev", "laya"])
@pytest.mark.parametrize(
    "kind,answer",
    [
        ("choice", {"choice": "a", "confidence": 0.9, "probabilities": {"a": 0.9, "b": 0.1}}),
        ("noul", {"noul": 0.9}),
        ("score", {"score": 0.9, "confidence": 0.9}),
    ],
)
def test_typed_decision_real_http_contract_and_private_credentials(lab, provider, kind, answer):
    _, store, _, _ = lab
    config = DecisionConnection(
        name="Test", url="http://127.0.0.1:8001/v1/systemone", token="private-key", provider=provider
    )
    saved = save(store, config)
    assert "private-key" not in json.dumps(saved)
    assert "private-key" not in (store.root / ".decision-connections" / f"{saved['id']}.json").read_text()
    ledger = Ledger(store, uuid4().hex)
    ledger.begin("decision")

    def handler(request):
        assert request.headers["authorization"] == "Bearer private-key"
        payload = json.loads(request.content)
        assert payload["questions"]["route"]["type"] == kind
        assert payload["state"]["question"] == "test"
        return httpx.Response(
            200,
            json={
                "model": provider,
                "answers": {"route": {"type": kind, **answer}},
                "usage": {"input_tokens": 10},
            },
        )

    result = decide(
        {"query": QueryBundle(original="test", searches=(SearchInput(query="test"),))},
        {"mode": provider, "connection_id": saved["id"], "question_type": kind},
        store,
        ledger,
        transport=httpx.MockTransport(handler),
    )
    assert result["route_a"] is not None and result["route_b"] is None
    assert result["decision"]["route"] == "a"
    assert ledger.summary()["requests_attempted"] == 1
    assert ledger.summary()["cost_reported_usd"] is None


def test_uncertain_decision_fallback_and_malformed_response(lab):
    _, store, _, _ = lab
    identifier = save(
        store, DecisionConnection(name="Jev", url="https://api.typesafe.ai/v1/systemone", provider="jev")
    )["id"]
    inputs = {"query": QueryBundle(original="test", searches=(SearchInput(query="test"),))}
    params = {"connection_id": identifier, "confidence_threshold": 0.7}
    transport = httpx.MockTransport(
        lambda r: httpx.Response(200, json={"answers": {"route": {"choice": "a", "confidence": 0.51}}})
    )
    result = decide(inputs, params, store, Ledger(store, uuid4().hex), transport=transport)
    assert result["route_a"] is None and result["route_b"] is not None
    assert result["decision"]["fallback_used"]
    with pytest.raises(GenerationError, match="Scelta fuori"):
        decide(
            inputs,
            params,
            store,
            Ledger(store, uuid4().hex),
            transport=httpx.MockTransport(
                lambda r: httpx.Response(
                    200, json={"answers": {"route": {"choice": "invented", "confidence": 0.9}}}
                )
            ),
        )


def test_loop_passes_feedback_repeats_and_stops_early(lab):
    index, store, counter, retrieval = lab
    model = Model(
        final("Prima bozza"),
        {"accepted": False, "feedback": "Aggiungi dettaglio"},
        final("Corretta"),
        {"accepted": True, "feedback": "OK"},
    )
    result = query(
        "Test",
        index,
        store,
        counter,
        retrieval,
        graph=agent_graph(max_steps=1, max_iterations=3),
        generate=True,
        task_generator=model,
    )
    assert result["status"] == "completed", result.get("error")
    assert result["answer"]["text"] == "Corretta"
    assert model.calls[2]["previous"] == "Prima bozza"
    assert model.calls[2]["review_feedback"] == "Aggiungi dettaglio"
    assert result["agents"]["a"]["stop_reason"] == "accepted"
    assert len(result["agents"]["a"]["iterations"]) == 2
    assert result["pipeline"]["requests_attempted"] == 4


@pytest.mark.parametrize("on_limit,abstained", [("abstain", True), ("last_answer", False)])
def test_loop_limit_is_enforced_and_explicit(lab, on_limit, abstained):
    index, store, counter, retrieval = lab
    model = Model(final("Bozza"), {"accepted": False, "feedback": "No"})
    result = query(
        "Test",
        index,
        store,
        counter,
        retrieval,
        graph=agent_graph(max_steps=1, max_iterations=1, on_limit=on_limit),
        generate=True,
        task_generator=model,
    )
    assert result["answer"]["abstained"] is abstained
    assert result["agents"]["a"]["stop_reason"] == "iteration_limit"


@pytest.mark.parametrize("require_sources", [True, False])
def test_calculator_result_obeys_the_configured_corpus_citation_requirement(lab, require_sources):
    index, store, counter, retrieval = lab
    model = Model(
        {"action": "tool", "tool": "calculator", "arguments": {"expression": "5 + 8"}},
        final("13"),
    )
    graph = Graph(
        kind="query",
        result_node="a",
        nodes=(
            Node(id="q", type="query"),
            Node(id="t", type="tools", parameters={"enabled": ["calculator"]}),
            Node(id="a", type="react_agent", parameters={"require_sources": require_sources}),
        ),
        edges=(edge("q", "query", "a", "query"), edge("t", "tools", "a", "tools")),
    )
    result = query(
        "Usa la calcolatrice per 5 + 8",
        index,
        store,
        counter,
        retrieval,
        graph=graph,
        generate=True,
        task_generator=model,
    )
    assert result["agents"]["a"]["tool_calls"][0]["result"] == 13
    if require_sources:
        assert result["status"] == "failed"
        assert result["error"] == "Questa risposta dell'agente richiede citazioni del corpus"
    else:
        assert result["status"] == "completed"
        assert result["answer"]["text"] == "13"
        assert not result["answer"]["citations"]


def test_explicit_abstention_needs_no_corpus_citation_even_with_required_sources(lab):
    index, store, counter, retrieval = lab
    model = Model(
        {
            "action": "final",
            "answer": "Informazione assente dalle fonti.",
            "citations": [],
            "abstained": True,
        },
        {"accepted": True, "feedback": "Astensione corretta"},
    )
    result = query(
        "Informazione non disponibile",
        index,
        store,
        counter,
        retrieval,
        graph=agent_graph(require_sources=True),
        generate=True,
        task_generator=model,
    )
    assert result["status"] == "completed", result.get("error")
    assert result["answer"]["abstained"] and not result["answer"]["citations"]


@pytest.mark.parametrize("answer,passed", [("13", True), ("14", False), ("13. Il servizio è attivo", False)])
@pytest.mark.parametrize("explicit_kind", [True, False])
def test_calculator_exception_is_narrow_and_failed_workers_keep_their_audit(
    lab, answer, passed, explicit_kind
):
    index, store, counter, retrieval = lab
    model = Model(
        {"action": "tool", "tool": "calculator", "arguments": {"expression": "5 + 8"}},
        {
            **final(answer),
            **({"answer_kind": "calculation"} if explicit_kind else {}),
            "reasoning": "private-not-retained",
        },
        {"accepted": True, "feedback": "OK"},
    )
    graph = agent_graph(require_sources=True, citation_policy="corpus_or_calculator")
    graph = graph.model_copy(
        update={
            "nodes": (*graph.nodes, Node(id="t", type="tools", parameters={"enabled": ["calculator"]})),
            "edges": (*graph.edges, edge("t", "tools", "a", "tools")),
        }
    )
    result = query("5 + 8", index, store, counter, retrieval, graph=graph, task_generator=model)
    assert (result["status"] == "completed") is passed
    audit = result["agents"]["a"]
    assert audit["tool_calls"][0]["result"] == 13
    assert "private-not-retained" not in json.dumps(audit)
    if not passed:
        assert audit["iterations"][0]["status"] == "failed"
        assert audit["iterations"][0]["worker"]["responses"][-1]["answer"] == answer


def test_complexity_model_port_changes_model_actually_requested(lab, monkeypatch):
    index, store, counter, retrieval = lab
    seen = []

    class Remote:
        def __init__(self, config):
            self.config = config

        def complete_json(self, system, payload):
            seen.append(self.config.model)
            return json.dumps(final("Risposta")), {"requests_attempted": 1, "cost": 0}

    monkeypatch.setenv("OPENROUTER_API_KEY", "offline-test")
    monkeypatch.setattr("raglab.pipeline.OpenRouterGenerator", Remote)
    graph = Graph(
        kind="query",
        result_node="a",
        nodes=(
            Node(id="q", type="query"),
            Node(
                id="r",
                type="complexity_router",
                parameters={
                    "mode": "keywords",
                    "keywords": ["semplice"],
                    "easy_model": "test/easy",
                    "hard_model": "test/hard",
                },
            ),
            Node(id="a", type="agent"),
        ),
        edges=(
            edge("q", "query", "r", "query"),
            edge("r", "query", "a", "query"),
            edge("r", "model", "a", "model"),
        ),
    )
    for question in ["semplice", "complessa"]:
        result = query(question, index, store, counter, retrieval, graph=graph, generate=True)
        assert result["status"] == "completed", result.get("error")
    assert seen == ["test/easy", "test/hard"]


def test_agent_memory_uses_chat_policy_and_node_override(lab):
    index, store, counter, retrieval = lab
    session = store.create_conversation(index.id, "Chat", MemoryConfig().model_dump())
    store.append_conversation_turn(
        session["id"],
        session["revision"],
        {
            "run_id": uuid4().hex,
            "question": "Ricorda il nome Ada",
            "answer": {"text": "Ada", "abstained": False},
            "status": "completed",
        },
    )
    model = Model(final("ok"), final("ok"))
    for memory in [None, {"strategy": "none"}]:
        result = query(
            "Chi?",
            index,
            store,
            counter,
            retrieval,
            graph=agent_graph("agent", memory=memory),
            generate=True,
            task_generator=model,
            conversation_id=session["id"],
        )
        assert result["status"] == "completed", result.get("error")
    assert model.calls[0]["conversation_memory"]
    assert "Ada" in json.dumps(model.calls[0]["conversation_memory"])
    assert model.calls[1]["conversation_memory"] == []
    assert AgentConfig().memory is None


def test_live_events_arrive_before_completion_and_cancel_stops_next_action(lab):
    index, store, counter, _ = lab
    entered, released = threading.Event(), threading.Event()

    class Blocking:
        def complete_json(self, system, payload):
            entered.set()
            assert released.wait(5)
            return json.dumps(final("Draft")), {"requests_attempted": 1, "cost": 0}

    client = TestClient(create_app(store.root, counter=counter, task_generator=Blocking()))
    response = client.post(
        "/api/executions",
        json={"question": "Test", "index_id": index.id, "graph": agent_graph(max_steps=1).model_dump()},
    )
    assert response.status_code == 200, response.text
    identifier = response.json()["id"]
    assert entered.wait(5)
    running = client.get(f"/api/executions/{identifier}").json()
    assert running["status"] == "running"
    assert any(e["kind"] == "call_started" for e in running["events"])
    assert client.post("/api/executions", json={"question": "Second"}).status_code == 409
    client.post(f"/api/executions/{identifier}/cancel")
    released.set()
    for _ in range(200):
        result = client.get(f"/api/executions/{identifier}").json()
        if result["status"] != "running":
            break
        time.sleep(0.01)
    assert result["status"] == "cancelled"
    assert result["result"]["status"] == "cancelled"
    assert any(e["kind"] == "execution_finished" and e["status"] == "cancelled" for e in result["events"])
    assert len(result["result"]["pipeline"]["calls"]) == 1
    logs = client.get(f"/api/executions/{identifier}/logs")
    assert logs.status_code == 200 and '"kind": "call_started"' in logs.text
    other = TestClient(create_app(store.root.parent / "other", counter=counter))
    assert other.get(f"/api/executions/{identifier}").status_code == 404
    assert other.get(f"/api/executions/{identifier}/logs").status_code == 404


def test_mcp_negotiates_supported_older_version(lab):
    _, store, _, _ = lab

    def handler(request):
        data = json.loads(request.content)
        if data["method"] == "initialize":
            result = {"protocolVersion": "2025-03-26"}
        elif data["method"] == "notifications/initialized":
            assert request.headers["MCP-Protocol-Version"] == "2025-03-26"
            return httpx.Response(202)
        else:
            assert request.headers["MCP-Protocol-Version"] == "2025-03-26"
            result = {"tools": []}
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": data["id"], "result": result})

    saved = save_connection(store, Connection(name="Older", url="https://mcp.test/"))
    assert (
        MCPClient(
            connection(store, saved["id"], private=True), transport=httpx.MockTransport(handler)
        ).discover()
        == []
    )


def test_mcp_oauth_pkce_callback_token_refresh_and_account_isolation(lab, monkeypatch):
    _, store, counter, _ = lab
    real_client = httpx.Client
    calls = []

    def handler(request):
        calls.append(request)
        if ".well-known/oauth-protected-resource" in request.url.path:
            value = {
                "resource": "https://mcp.test/mcp",
                "authorization_servers": ["https://auth.test"],
                "scopes_supported": ["read"],
            }
        elif ".well-known/oauth-authorization-server" in request.url.path:
            value = {
                "issuer": "https://auth.test",
                "authorization_endpoint": "https://auth.test/authorize",
                "token_endpoint": "https://auth.test/token",
                "registration_endpoint": "https://auth.test/register",
                "code_challenge_methods_supported": ["S256"],
            }
        elif request.url.path == "/register":
            value = {"client_id": "studio-client"}
        elif request.url.path == "/token":
            data = parse_qs(request.content.decode())
            assert data["resource"] == ["https://mcp.test/mcp"]
            assert data["client_id"] == ["studio-client"]
            if data["grant_type"] == ["authorization_code"]:
                assert len(data["code_verifier"][0]) >= 43
            value = {"access_token": "private-access", "refresh_token": "private-refresh", "expires_in": 3600}
        else:
            return httpx.Response(401)
        return httpx.Response(200, json=value)

    monkeypatch.setattr(
        "raglab.mcp_oauth.httpx.Client",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    client = TestClient(create_app(store.root, counter=counter))
    created = client.post(
        "/api/mcp/connections", json={"name": "OAuth test", "url": "https://mcp.test/mcp", "auth": "oauth"}
    ).json()
    assert not created["authorized"]
    started = client.post(f"/api/mcp/connections/{created['id']}/authorize").json()
    query_params = parse_qs(urlsplit(started["authorization_url"]).query)
    assert query_params["code_challenge_method"] == ["S256"]
    state = query_params["state"][0]
    assert client.get(f"/api/mcp/oauth/callback?state={state}&code=ok").status_code == 200
    assert client.get(f"/api/mcp/oauth/callback?state={state}&code=ok").status_code == 400
    assert "private-access" not in client.get("/api/mcp/connections").text
    assert connection(store, created["id"], private=True)["token"] == "private-access"
    value, path, cipher = raw_connection(store, created["id"])
    oauth = json.loads(cipher.decrypt(value["oauth_secret"].encode()))
    oauth["expires_at"] = 0
    from raglab.storage import write_json

    value["oauth_secret"] = cipher.encrypt(json.dumps(oauth).encode()).decode()
    write_json(path, value)
    assert connection(store, created["id"], private=True)["token"] == "private-access"
    assert len([r for r in calls if r.url.path == "/token"]) == 2


@pytest.mark.parametrize("allowed,expected", [([], []), (["echo"], ["echo"])])
def test_explicit_mcp_selection_cannot_grant_unselected_tools(lab, monkeypatch, allowed, expected):
    from raglab.agent_runtime import Toolset

    index, store, counter, _ = lab
    saved = save_connection(store, Connection(name="Tools", url="https://mcp.test/mcp"))
    monkeypatch.setattr(
        MCPClient,
        "discover",
        lambda self: [{"name": name, "annotations": {"readOnlyHint": True}} for name in ["echo", "other"]],
    )
    tools = Toolset(
        [
            [
                {
                    "kind": "mcp",
                    "connection_id": saved["id"],
                    "allowed_tools": allowed,
                    "tools_selection": "selected",
                    "allow_writes": False,
                }
            ]
        ],
        index,
        store,
        counter,
        Ledger(store, uuid4().hex),
        5,
    )
    assert [name.rsplit("_", 1)[-1] for name in tools.catalog] == expected
    with pytest.raises(ValueError, match="non collegato"):
        tools.call("mcp_" + saved["id"][:8] + "_other", {})


def test_background_execution_preserves_private_account_settings(lab, monkeypatch):
    from raglab.runtime import settings

    index, store, counter, _ = lab

    class PrivateModel:
        def __init__(self, config):
            self.config = config

        def complete_json(self, system, payload):
            from raglab.runtime import api_key

            assert api_key() == "account-only-secret"
            return json.dumps(final("Private account")), {"requests_attempted": 1, "cost": 0}

    monkeypatch.setattr("raglab.pipeline.OpenRouterGenerator", PrivateModel)
    token = settings.set({"OPENROUTER_API_KEY": "account-only-secret", "RAG_LLM_MODEL": "test/private"})
    try:
        client = TestClient(create_app(store.root, counter=counter))
        response = client.post(
            "/api/executions",
            json={"question": "Test", "index_id": index.id, "graph": agent_graph("agent").model_dump()},
        )
        assert response.status_code == 200, response.text
        identifier = response.json()["id"]
        for _ in range(200):
            response = client.get(f"/api/executions/{identifier}")
            result = response.json()
            if result["status"] != "running":
                break
            time.sleep(0.01)
        assert result["result"]["status"] == "completed", result
        assert result["result"]["execution_id"] == identifier
        assert store.load_run(result["result"]["run_id"])["execution_id"] == identifier
        assert "account-only-secret" not in response.text
        assert result["result"]["pipeline"]["calls"][0]["model"] == "test/private"
    finally:
        settings.reset(token)


@pytest.mark.parametrize("method", ["client_secret_basic", "client_secret_post"])
def test_oauth_client_secret_authentication_methods(method):
    from raglab.mcp_oauth import token_request

    def handler(request):
        data = parse_qs(request.content.decode())
        if method == "client_secret_basic":
            assert request.headers["authorization"].startswith("Basic ")
            assert "client_secret" not in data
        else:
            assert "authorization" not in request.headers
            assert data["client_secret"] == ["private-secret"]
        return httpx.Response(200, json={"access_token": "private-access"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = token_request(
            client,
            {
                "client_id": "studio",
                "client_secret": "private-secret",
                "token_auth_method": method,
                "token_endpoint": "https://auth.test/token",
            },
            {"grant_type": "authorization_code", "code": "test"},
        )
        assert result["access_token"] == "private-access"


@pytest.mark.parametrize(
    "kind,answer",
    [
        ("choice", {"choice": "a", "confidence": 0.9}),
        ("noul", {"noul": 0.9}),
        ("score", {"score": 0.9, "confidence": 0.9}),
    ],
)
def test_decision_node_executes_complete_catalog_configuration(lab, monkeypatch, kind, answer):
    from raglab.graph_studio import node_catalog

    index, store, counter, retrieval = lab
    identifier = save(
        store, DecisionConnection(name="Jev", url="https://api.typesafe.ai/v1/systemone", provider="jev")
    )["id"]
    params = next(n["defaults"] for n in node_catalog() if n["type"] == "decision")
    params.update(connection_id=identifier, question_type=kind)
    real_client = httpx.Client
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200, json={"model": "jev-latest", "answers": {"route": {"type": kind, **answer}}}
        )
    )
    monkeypatch.setattr(
        "raglab.decisions.httpx.Client", lambda **kwargs: real_client(**{**kwargs, "transport": transport})
    )
    graph = Graph(
        kind="query",
        result_node="a",
        nodes=(
            Node(id="q", type="query"),
            Node(id="d", type="decision", parameters=params),
            Node(id="a", type="agent"),
        ),
        edges=(edge("q", "query", "d", "query"), edge("d", "route_a", "a", "query")),
    )
    result = query(
        "Test",
        index,
        store,
        counter,
        retrieval,
        graph=graph,
        generate=True,
        task_generator=Model(final("Corretta")),
    )
    assert result["status"] == "completed", result.get("error")
    assert next(e for e in result["trace"] if e["node_id"] == "d")["diagnostics"]["answer"]["type"] == kind
