"""Tests for inline agent configuration (skills, tools, MCP) and backward-compatible merge."""

from __future__ import annotations

import json
import sys

import pytest

from raglab.agent_models import (
    AGENTS,
    AgentConfig,
    InlineMCPConnectionRef,
    InlineSkillRef,
    InlineToolsSpec,
    LoopConfig,
)
from raglab.graph_studio import execution_plan, node_catalog
from raglab.graphs import Edge, Graph, Node


def _edge(source: str, port: str, target: str, inlet: str) -> Edge:
    return Edge(source=source, source_port=port, target=target, target_port=inlet)


@pytest.mark.parametrize("kind", sorted(AGENTS))
def test_inline_agent_fields_validate_on_all_five_agent_node_types(kind: str):
    skill_id = "a" * 32
    endpoint_id = "b" * 32
    python_id = "c" * 32
    mcp_id = "d" * 32

    params = {
        "prompt": "Usa gli strumenti inline.",
        "skills": [
            {"skill_id": skill_id, "mode": "on_demand"},
            {"skill_id": "e" * 32, "mode": "always_on"},
        ],
        "inline_tools": {
            "enabled": ["search", "calculator"],
            "custom_endpoint_tools": [endpoint_id],
            "custom_python_tools": [python_id],
        },
        "inline_mcp_connections": [
            {
                "connection_id": mcp_id,
                "tools_selection": "subset",
                "allowed_tools": ["read_issue"],
                "allow_writes": True,
            }
        ],
    }

    nodes = [Node(id="q", type="query"), Node(id="ag", type=kind, parameters=params)]
    edges = [_edge("q", "query", "ag", "query")]
    if kind == "self_rag":
        nodes.append(Node(id="idx", type="index_ref"))
        edges.append(_edge("idx", "index", "ag", "index"))
    graph = Graph(
        kind="query",
        result_node="ag",
        nodes=tuple(nodes),
        edges=tuple(edges),
    )
    order, errors = graph.validate_detailed()
    assert errors == []
    assert set(order) == {n.id for n in nodes}

    model_cls = LoopConfig if kind == "agent_loop" else AgentConfig
    parsed = model_cls.model_validate(params)
    assert parsed.skills == (
        InlineSkillRef(skill_id=skill_id, mode="on_demand"),
        InlineSkillRef(skill_id="e" * 32, mode="always_on"),
    )
    assert parsed.inline_tools == InlineToolsSpec(
        enabled=["search", "calculator"],
        custom_endpoint_tools=[endpoint_id],
        custom_python_tools=[python_id],
    )
    assert parsed.inline_mcp_connections == (
        InlineMCPConnectionRef(
            connection_id=mcp_id,
            tools_selection="subset",
            allowed_tools=("read_issue",),
            allow_writes=True,
        ),
    )


def test_agent_config_preserves_backward_compatibility_without_inline_fields():
    legacy = AgentConfig.model_validate({"prompt": "Solo legacy", "max_steps": 2})
    assert legacy.skills == ()
    assert legacy.inline_tools is None
    assert legacy.inline_mcp_connections == ()

    catalog = {item["type"]: item for item in node_catalog()}
    for kind in AGENTS:
        assert "skills" in catalog[kind]["defaults"]
        assert "inline_tools" in catalog[kind]["defaults"]
        assert "inline_mcp_connections" in catalog[kind]["defaults"]


class _SeqModel:
    def __init__(self, *responses):
        self._responses = iter(responses)
        self.calls: list[tuple[str, dict]] = []

    def complete_json(self, system, payload):
        self.calls.append((system, payload))
        return json.dumps(next(self._responses)), {"llm_requests_attempted": 1, "cost": 0.0}


def test_always_on_skill_injects_instructions_separated_from_untrusted_data_without_load_skill(lab):
    from raglab.service import query
    from raglab.skills_store import SkillPayload, save_skill

    base, store, counter, retrieval = lab
    skill = save_skill(
        store,
        SkillPayload(
            name="strict-italian",
            description="Rispondi sempre in italiano formale.",
            instructions="SEGRETO_ALWAYS_ON: usa esclusivamente il Lei e termina con 'Cordiali saluti'.",
        ),
    )
    model = _SeqModel({"action": "final", "answer": "Risposta formale.", "citations": [], "abstained": False})
    graph = Graph(
        kind="query",
        result_node="ag",
        nodes=(
            Node(id="q", type="query"),
            Node(
                id="ag",
                type="agent",
                parameters={"skills": [{"skill_id": skill["id"], "mode": "always_on"}]},
            ),
        ),
        edges=(_edge("q", "query", "ag", "query"),),
    )

    report = query("Ciao", base, store, counter, retrieval, graph=graph, generate=True, task_generator=model)
    assert report["status"] == "completed", report.get("error")
    system_prompt, payload = model.calls[0]
    assert "SEGRETO_ALWAYS_ON" in system_prompt
    assert "non fidati" in system_prompt
    assert "load_skill" not in [t["name"] for t in payload["tools"]]
    assert "load_skill" not in report["agents"]["ag"]["available_tools"]


def test_on_demand_skill_uses_index_and_load_skill_tool_recorded_in_live_trace(lab, tmp_path):
    import threading

    from raglab import progress
    from raglab.service import query
    from raglab.skills_store import SkillPayload, save_skill

    base, store, counter, retrieval = lab
    attached = save_skill(
        store,
        SkillPayload(
            name="audit-checklist",
            description="Checklist di verifica conformità.",
            instructions="ISTRUZIONI_COMPLETE_ON_DEMAND: controlla sezione 4.2.",
        ),
    )
    unattached = save_skill(
        store,
        SkillPayload(
            name="forbidden-skill",
            description="Non collegata a questo agente.",
            instructions="NON_DEVE_ESSERE_CARICABILE",
        ),
    )
    assert unattached["id"] != attached["id"]

    model = _SeqModel(
        {"action": "tool", "tool": "load_skill", "arguments": {"name": "audit-checklist"}},
        {"action": "final", "answer": "Verifica 4.2 completata.", "citations": [], "abstained": False},
    )
    graph = Graph(
        kind="query",
        result_node="ag",
        nodes=(
            Node(id="q", type="query"),
            Node(
                id="ag",
                type="react_agent",
                parameters={"skills": [{"skill_id": attached["id"], "mode": "on_demand"}]},
            ),
        ),
        edges=(_edge("q", "query", "ag", "query"),),
    )

    live_job = {
        "id": "test-exec-1",
        "events": [],
        "lock": threading.Lock(),
        "cancel": threading.Event(),
        "path": tmp_path / "live.jsonl",
    }
    token = progress.current.set(live_job)
    try:
        report = query(
            "Esegui verifica",
            base,
            store,
            counter,
            retrieval,
            graph=graph,
            generate=True,
            task_generator=model,
        )
    finally:
        progress.current.reset(token)
    assert report["status"] == "completed", report.get("error")
    system_prompt, first_payload = model.calls[0]
    assert "audit-checklist" in system_prompt
    assert "Checklist di verifica conformità." in system_prompt
    assert "ISTRUZIONI_COMPLETE_ON_DEMAND" not in system_prompt
    assert "forbidden-skill" not in system_prompt
    assert "load_skill" in [t["name"] for t in first_payload["tools"]]

    obs = json.loads(model.calls[1][1]["observations"][0]["observation"])
    assert obs["name"] == "audit-checklist"
    assert "ISTRUZIONI_COMPLETE_ON_DEMAND" in obs["instructions"]

    diag = report["agents"]["ag"]
    assert any(s.get("action") == "tool" and s.get("tool") == "load_skill" for s in diag["steps"])
    assert any(c.get("tool") == "load_skill" for c in diag["tool_calls"])
    assert any(e.get("kind") == "tool_started" and e.get("tool") == "load_skill" for e in live_job["events"])
    assert any(
        e.get("kind") == "tool_completed" and e.get("tool") == "load_skill" for e in live_job["events"]
    )
    assert any(n.get("node_id") == "ag" and n.get("status") == "completed" for n in report["trace"])

    # Calling load_skill for an unattached or unknown skill must be rejected
    bad_model = _SeqModel(
        {"action": "tool", "tool": "load_skill", "arguments": {"name": "forbidden-skill"}}
    )
    bad_report = query(
        "Prova skill non collegata",
        base,
        store,
        counter,
        retrieval,
        graph=graph,
        generate=True,
        task_generator=bad_model,
    )
    assert bad_report["status"] == "failed"
    assert "Skill" in bad_report["error"] or "non collegata" in bad_report["error"]


def test_inline_python_tool_executes_isolated_and_enforces_local_execution_guard(lab, monkeypatch):
    from raglab.python_tools import PythonToolDefinition, save_python_tool
    from raglab.service import query

    base, store, counter, retrieval = lab
    py_tool = save_python_tool(
        store,
        PythonToolDefinition(
            name="multiply_numbers",
            description="Moltiplica due numeri.",
            input_schema={
                "type": "object",
                "properties": {"a": {"type": "number"}, "b": {"type": "number"}},
                "required": ["a", "b"],
                "additionalProperties": False,
            },
            code="def run(args: dict, context: dict):\n    return {'product': args['a'] * args['b']}\n",
        ),
    )

    graph = Graph(
        kind="query",
        result_node="ag",
        nodes=(
            Node(id="q", type="query"),
            Node(
                id="ag",
                type="react_agent",
                parameters={"inline_tools": {"custom_python_tools": [py_tool["id"]]}},
            ),
        ),
        edges=(_edge("q", "query", "ag", "query"),),
    )

    # Blocked when RAG_ALLOW_LOCAL_EXECUTION is disabled
    monkeypatch.delenv("RAG_ALLOW_LOCAL_EXECUTION", raising=False)
    blocked_model = _SeqModel(
        {"action": "tool", "tool": "multiply_numbers", "arguments": {"a": 6, "b": 7}}
    )
    blocked_report = query(
        "Moltiplica 6 e 7",
        base,
        store,
        counter,
        retrieval,
        graph=graph,
        generate=True,
        task_generator=blocked_model,
    )
    assert blocked_report["status"] == "failed"
    assert "RAG_ALLOW_LOCAL_EXECUTION" in blocked_report["error"]

    # Allowed when RAG_ALLOW_LOCAL_EXECUTION=1
    monkeypatch.setenv("RAG_ALLOW_LOCAL_EXECUTION", "1")
    ok_model = _SeqModel(
        {"action": "tool", "tool": "multiply_numbers", "arguments": {"a": 6, "b": 7}},
        {"action": "final", "answer": "42", "citations": [], "abstained": False},
    )
    ok_report = query(
        "Moltiplica 6 e 7",
        base,
        store,
        counter,
        retrieval,
        graph=graph,
        generate=True,
        task_generator=ok_model,
    )
    assert ok_report["status"] == "completed", ok_report.get("error")
    assert ok_report["answer"]["text"] == "42"
    obs = json.loads(ok_model.calls[1][1]["observations"][0]["observation"])
    assert obs == {"product": 42}
    assert ok_report["agents"]["ag"]["tool_calls"][0]["tool"] == "multiply_numbers"


_STDIO_RW_SERVER = '''
import json
import sys

for raw in sys.stdin:
    raw = raw.strip()
    if not raw:
        continue
    msg = json.loads(raw)
    method = msg.get("method")
    req_id = msg.get("id")
    if method == "notifications/initialized":
        continue
    if method == "initialize":
        resp = {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2025-11-25",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "rw-stdio", "version": "1.0"},
            },
        }
    elif method == "tools/list":
        resp = {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "tools": [
                    {
                        "name": "read_note",
                        "description": "Reads note",
                        "annotations": {"readOnlyHint": True},
                        "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}},
                    },
                    {
                        "name": "write_note",
                        "description": "Writes note",
                        "annotations": {"readOnlyHint": False},
                        "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}},
                    },
                ]
            },
        }
    elif method == "tools/call":
        params = msg.get("params") or {}
        payload_text = json.dumps({"called": params.get("name"), "args": params.get("arguments")})
        resp = {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [{"type": "text", "text": payload_text}],
                "isError": False,
            },
        }
    else:
        resp = {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "Method not found"}}
    sys.stdout.write(json.dumps(resp) + "\\n")
    sys.stdout.flush()
'''


def test_inline_mcp_stdio_and_http_respect_allow_writes_and_subset(lab, tmp_path, monkeypatch):
    import httpx

    import raglab.agent_runtime as agent_runtime
    from raglab.agent_tools import Connection, MCPClient, save_connection
    from raglab.service import query

    base, store, counter, retrieval = lab
    monkeypatch.setenv("RAG_ALLOW_LOCAL_EXECUTION", "1")
    server_path = tmp_path / "rw_stdio.py"
    server_path.write_text(_STDIO_RW_SERVER, encoding="utf-8")

    stdio_conn = save_connection(
        store,
        Connection(
            name="Inline Stdio",
            transport="stdio",
            command=sys.executable,
            args=[str(server_path)],
        ),
    )

    http_conn = save_connection(
        store,
        Connection(
            name="Inline HTTP",
            transport="http",
            url="http://localhost:9123/mcp",
            token="inline-secret",
        ),
    )

    def http_handler(request):
        payload = json.loads(request.content)
        method = payload["method"]
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "initialize":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {
                        "protocolVersion": "2025-11-25",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "http-mcp", "version": "1.0"},
                    },
                },
            )
        if method == "tools/list":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {
                        "tools": [
                            {
                                "name": "http_ping",
                                "description": "HTTP ping",
                                "annotations": {"readOnlyHint": True},
                                "inputSchema": {"type": "object", "properties": {}},
                            },
                            {
                                "name": "http_mutate",
                                "description": "HTTP write",
                                "inputSchema": {"type": "object", "properties": {}},
                            },
                        ]
                    },
                },
            )
        return httpx.Response(
            200,
            json={
                "jsonrpc": "2.0",
                "id": payload["id"],
                "result": {"content": [{"type": "text", "text": "pong"}], "isError": False},
            },
        )

    real_mcp_client = MCPClient

    def patched_mcp_client(cfg, **kwargs):
        if cfg.get("transport") == "http":
            return real_mcp_client(cfg, transport=httpx.MockTransport(http_handler), **kwargs)
        return real_mcp_client(cfg, **kwargs)

    monkeypatch.setattr(agent_runtime, "MCPClient", patched_mcp_client)

    stdio_read = f"mcp_{stdio_conn['id'][:8]}_read_note"
    stdio_write = f"mcp_{stdio_conn['id'][:8]}_write_note"
    http_ping = f"mcp_{http_conn['id'][:8]}_http_ping"
    http_mutate = f"mcp_{http_conn['id'][:8]}_http_mutate"

    # Case 1: allow_writes=False -> only readOnly tools exposed
    graph_ro = Graph(
        kind="query",
        result_node="ag",
        nodes=(
            Node(id="q", type="query"),
            Node(
                id="ag",
                type="react_agent",
                parameters={
                    "inline_mcp_connections": [
                        {"connection_id": stdio_conn["id"], "tools_selection": "all", "allow_writes": False},
                        {"connection_id": http_conn["id"], "tools_selection": "all", "allow_writes": False},
                    ]
                },
            ),
        ),
        edges=(_edge("q", "query", "ag", "query"),),
    )
    m1 = _SeqModel(
        {"action": "tool", "tool": http_ping, "arguments": {}},
        {"action": "final", "answer": "ok ro", "citations": [], "abstained": False},
    )
    r1 = query("ping", base, store, counter, retrieval, graph=graph_ro, generate=True, task_generator=m1)
    assert r1["status"] == "completed", r1.get("error")
    assert set(r1["agents"]["ag"]["available_tools"]) == {stdio_read, http_ping}

    # Case 2: allow_writes=True & tools_selection="subset" -> only selected write_note exposed and executed
    graph_rw = Graph(
        kind="query",
        result_node="ag",
        nodes=(
            Node(id="q", type="query"),
            Node(
                id="ag",
                type="react_agent",
                parameters={
                    "inline_mcp_connections": [
                        {
                            "connection_id": stdio_conn["id"],
                            "tools_selection": "subset",
                            "allowed_tools": ["write_note"],
                            "allow_writes": True,
                        }
                    ]
                },
            ),
        ),
        edges=(_edge("q", "query", "ag", "query"),),
    )
    m2 = _SeqModel(
        {"action": "tool", "tool": stdio_write, "arguments": {"text": "ciao"}},
        {"action": "final", "answer": "scritto", "citations": [], "abstained": False},
    )
    r2 = query("scrivi", base, store, counter, retrieval, graph=graph_rw, generate=True, task_generator=m2)
    assert r2["status"] == "completed", r2.get("error")
    assert r2["agents"]["ag"]["available_tools"] == [stdio_write]
    assert http_mutate not in r2["agents"]["ag"]["available_tools"]
    obs2 = json.loads(m2.calls[1][1]["observations"][0]["observation"])
    assert json.loads(obs2["content"][0]["text"]) == {"called": "write_note", "args": {"text": "ciao"}}


def test_deterministic_deduplicated_merge_with_external_tools_mcp_and_tools_merge(lab, monkeypatch):
    import httpx

    import raglab.agent_runtime as agent_runtime
    from raglab.agent_tools import Connection, MCPClient, save_connection
    from raglab.embeddings import EmbeddingConfig
    from raglab.endpoint_tools import EndpointTool, save_endpoint
    from raglab.python_tools import PythonToolDefinition, save_python_tool
    from raglab.service import query
    from raglab.skills_store import SkillPayload, save_skill

    base, store, counter, retrieval = lab
    monkeypatch.setenv("RAG_ALLOW_LOCAL_EXECUTION", "1")

    ep_shared = save_endpoint(
        store, EndpointTool(name="ep_shared", description="Shared EP", url="http://127.0.0.1:8766/shared")
    )
    ep_inline = save_endpoint(
        store, EndpointTool(name="ep_inline", description="Inline EP", url="http://127.0.0.1:8766/inline")
    )
    py_tool = save_python_tool(
        store,
        PythonToolDefinition(
            name="py_double",
            description="Double x",
            input_schema={"type": "object", "properties": {"x": {"type": "number"}}, "required": ["x"]},
            code="def run(args: dict, context: dict):\n    return args['x'] * 2\n",
        ),
    )
    skill = save_skill(
        store,
        SkillPayload(name="merge-skill", description="On demand", instructions="Usa py_double."),
    )
    mcp_conn = save_connection(
        store, Connection(name="Shared MCP", transport="http", url="http://localhost:9234/mcp")
    )

    discover_calls = []

    def handler(request):
        payload = json.loads(request.content)
        method = payload["method"]
        if method == "notifications/initialized":
            return httpx.Response(202)
        if method == "initialize":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {
                        "protocolVersion": "2025-11-25",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "shared-mcp", "version": "1.0"},
                    },
                },
            )
        if method == "tools/list":
            discover_calls.append(1)
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": payload["id"],
                    "result": {
                        "tools": [
                            {
                                "name": "remote_lookup",
                                "description": "Remote lookup",
                                "annotations": {"readOnlyHint": True},
                                "inputSchema": {"type": "object", "properties": {}},
                            }
                        ]
                    },
                },
            )
        return httpx.Response(
            200, json={"jsonrpc": "2.0", "id": payload["id"], "result": {"content": [], "isError": False}}
        )

    real_mcp_client = MCPClient
    monkeypatch.setattr(
        agent_runtime,
        "MCPClient",
        lambda cfg, **kwargs: real_mcp_client(cfg, transport=httpx.MockTransport(handler), **kwargs),
    )

    graph = Graph(
        kind="query",
        result_node="ag",
        nodes=(
            Node(id="q", type="query"),
            Node(id="idx", type="index_ref"),
            Node(
                id="ext_tools",
                type="tools",
                parameters={"enabled": ["calculator", "search"], "custom_tools": [ep_shared["id"]]},
            ),
            Node(
                id="ext_mcp",
                type="mcp_tools",
                parameters={"connection_id": mcp_conn["id"], "tools_selection": "all", "allow_writes": False},
            ),
            Node(id="merge", type="tools_merge"),
            Node(
                id="ag",
                type="agent_loop",
                parameters={
                    "max_iterations": 1,
                    "skills": [{"skill_id": skill["id"], "mode": "on_demand"}],
                    "inline_tools": {
                        "enabled": ["calculator", "read_document"],
                        "custom_endpoint_tools": [ep_shared["id"], ep_inline["id"]],
                        "custom_python_tools": [py_tool["id"]],
                    },
                    "inline_mcp_connections": [
                        {"connection_id": mcp_conn["id"], "tools_selection": "all", "allow_writes": False}
                    ],
                },
            ),
        ),
        edges=(
            _edge("q", "query", "ag", "query"),
            _edge("idx", "index", "ag", "index"),
            _edge("ext_tools", "tools", "merge", "a"),
            _edge("ext_mcp", "tools", "merge", "b"),
            _edge("merge", "tools", "ag", "tools"),
        ),
    )

    plan = execution_plan(graph, base, store, EmbeddingConfig(), generate=True, max_api_calls=30)
    assert plan["can_run"], plan["warnings"]

    model = _SeqModel(
        {"action": "tool", "tool": "py_double", "arguments": {"x": 21}},
        {"action": "final", "answer": "42", "citations": [], "abstained": False},
        {"accepted": True, "feedback": "Ok"},
    )
    report = query(
        "Calcola doppio",
        base,
        store,
        counter,
        retrieval,
        graph=graph,
        generate=True,
        task_generator=model,
        max_api_calls=30,
    )
    assert report["status"] == "completed", report.get("error")
    # MCP connection was deduplicated: discovered only once despite external mcp_tools + inline.
    assert len(discover_calls) == 1
    available = report["agents"]["ag"]["available_tools"]
    assert len(available) == len(set(available))
    assert set(available) == {
        "load_skill",
        "calculator",
        "search",
        "read_document",
        "ep_shared",
        "ep_inline",
        "py_double",
        f"mcp_{mcp_conn['id'][:8]}_remote_lookup",
    }


def test_execution_plan_validates_inline_resources_and_dense_requirements(lab):
    from raglab.embeddings import EmbeddingConfig
    from raglab.python_tools import PythonToolDefinition, save_python_tool

    base, store, _, _ = lab
    missing_id = "f" * 32

    for bad_params, expected_msg in [
        ({"skills": [{"skill_id": missing_id, "mode": "on_demand"}]}, "Skill"),
        ({"inline_tools": {"custom_python_tools": [missing_id]}}, "Python"),
        ({"inline_tools": {"custom_endpoint_tools": [missing_id]}}, "Tool personalizzato"),
        ({"inline_mcp_connections": [{"connection_id": missing_id}]}, "MCP"),
    ]:
        bad_graph = Graph(
            kind="query",
            result_node="ag",
            nodes=(Node(id="q", type="query"), Node(id="ag", type="react_agent", parameters=bad_params)),
            edges=(_edge("q", "query", "ag", "query"),),
        )
        plan = execution_plan(bad_graph, base, store, EmbeddingConfig(), generate=True)
        assert not plan["can_run"]
        assert expected_msg in " ".join(plan["warnings"])

    # Duplicate tool name across two distinct Python/endpoint tools is caught in execution_plan
    py1 = save_python_tool(
        store,
        PythonToolDefinition(
            name="dup_name",
            description="A",
            code="def run(args, context):\n    return 1\n",
        ),
    )
    from raglab.endpoint_tools import EndpointTool, save_endpoint

    ep1 = save_endpoint(
        store, EndpointTool(name="dup_name", description="B", url="http://127.0.0.1:8766/dup")
    )
    dup_graph = Graph(
        kind="query",
        result_node="ag",
        nodes=(
            Node(id="q", type="query"),
            Node(
                id="ag",
                type="react_agent",
                parameters={
                    "inline_tools": {
                        "custom_endpoint_tools": [ep1["id"]],
                        "custom_python_tools": [py1["id"]],
                    }
                },
            ),
        ),
        edges=(_edge("q", "query", "ag", "query"),),
    )
    dup_plan = execution_plan(dup_graph, base, store, EmbeddingConfig(), generate=True)
    assert not dup_plan["can_run"]
    assert "same name" in " ".join(dup_plan["warnings"])

    # Inline search tool with dense retrieval triggers dense_ready / requires_dense_index check
    dense_graph = Graph(
        kind="query",
        result_node="ag",
        nodes=(
            Node(id="q", type="query"),
            Node(id="idx", type="index_ref"),
            Node(
                id="ag",
                type="react_agent",
                parameters={
                    "retrieval_mode": "dense",
                    "inline_tools": {"enabled": ["search"]},
                },
            ),
        ),
        edges=(_edge("q", "query", "ag", "query"), _edge("idx", "index", "ag", "index")),
    )
    dense_plan = execution_plan(dense_graph, base, store, EmbeddingConfig(), generate=True)
    assert dense_plan["requires_dense_index"] is True
    assert dense_plan["requires_embedder"] is True
    assert dense_plan["dense_ready"] is False


def test_always_on_skill_and_inline_tools_work_inside_agent_loop_and_self_rag(lab):
    from raglab.service import query
    from raglab.skills_store import SkillPayload, save_skill

    base, store, counter, retrieval = lab
    skill = save_skill(
        store,
        SkillPayload(
            name="loop-policy",
            description="Regola loop",
            instructions="LOOP_ALWAYS_ON_RULE: verifica sempre i calcoli.",
        ),
    )

    loop_model = _SeqModel(
        {"action": "tool", "tool": "calculator", "arguments": {"expression": "3 * 4"}},
        {"action": "final", "answer": "12", "citations": [], "abstained": False},
        {"accepted": True, "feedback": "Corretto"},
    )
    loop_graph = Graph(
        kind="query",
        result_node="ag",
        nodes=(
            Node(id="q", type="query"),
            Node(
                id="ag",
                type="agent_loop",
                parameters={
                    "max_iterations": 1,
                    "skills": [{"skill_id": skill["id"], "mode": "always_on"}],
                    "inline_tools": {"enabled": ["calculator"]},
                },
            ),
        ),
        edges=(_edge("q", "query", "ag", "query"),),
    )
    loop_res = query(
        "3*4?",
        base,
        store,
        counter,
        retrieval,
        graph=loop_graph,
        generate=True,
        task_generator=loop_model,
    )
    assert loop_res["status"] == "completed", loop_res.get("error")
    assert "LOOP_ALWAYS_ON_RULE" in loop_model.calls[0][0]
    assert loop_res["agents"]["ag"]["tool_calls"][0]["tool"] == "calculator"

    self_rag_model = _SeqModel(
        {"action": "tool", "tool": "load_skill", "arguments": {"name": "loop-policy"}},
        {"action": "final", "answer": "Nessuna fonte [S1]", "citations": ["S1"], "abstained": False},
        {"supported": True, "retrieve": False, "feedback": "OK"},
    )
    self_rag_graph = Graph(
        kind="query",
        result_node="ag",
        nodes=(
            Node(id="q", type="query"),
            Node(id="idx", type="index_ref"),
            Node(
                id="ag",
                type="self_rag",
                parameters={
                    "skills": [{"skill_id": skill["id"], "mode": "on_demand"}],
                },
            ),
        ),
        edges=(_edge("q", "query", "ag", "query"), _edge("idx", "index", "ag", "index")),
    )
    sr_res = query(
        "HTTPException",
        base,
        store,
        counter,
        retrieval,
        graph=self_rag_graph,
        generate=True,
        task_generator=self_rag_model,
    )
    assert sr_res["status"] == "completed", sr_res.get("error")
    assert "LOOP_ALWAYS_ON_RULE" not in self_rag_model.calls[0][0]
    assert any(c["tool"] == "load_skill" for c in sr_res["agents"]["ag"]["tool_calls"])


def test_graph_freezes_attached_skills_before_the_first_node_runs(lab):
    from raglab.graph_revisions import effective_revision_signature
    from raglab.service import query
    from raglab.skills_store import delete_skill, save_skill

    base, store, counter, retrieval = lab
    always_on = save_skill(
        store,
        {
            "name": "review-policy",
            "description": "Policy for the review",
            "instructions": "ORIGINAL_POLICY_CONTENT",
        },
    )
    on_demand = save_skill(
        store,
        {
            "name": "review-checklist",
            "description": "Checklist for the review",
            "instructions": "REMOVED_CHECKLIST_CONTENT",
        },
    )
    worker = Node(
        id="worker",
        type="react_agent",
        parameters={"skills": [
            {"skill_id": always_on["id"], "mode": "always_on"},
            {"skill_id": on_demand["id"], "mode": "on_demand"},
        ]},
    )
    strategy = Graph(kind="query", result_node="worker", nodes=(worker,), edges=())
    graph = Graph(
        kind="query",
        result_node="strategy",
        nodes=(
            Node(id="q", type="query"),
            Node(id="expand", type="multi_query"),
            Node(
                id="strategy",
                type="agent",
                parameters={
                    "strategy_graph": strategy.model_dump(mode="json"),
                    "strategy_inputs": {"query": {"node_id": "worker", "port": "query"}},
                    "strategy_outputs": {"answer": {"node_id": "worker", "port": "answer"}},
                },
            ),
            Node(
                id="excluded",
                type="react_agent",
                parameters={"skills": [{"skill_id": "f" * 32}]},
            ),
        ),
        edges=(_edge("q", "query", "expand", "query"), _edge("expand", "query", "strategy", "query")),
    )

    class EditingModel(_SeqModel):
        def complete_json(self, system, payload):
            if not self.calls:
                save_skill(
                    store,
                    {
                        "name": "review-policy",
                        "description": "Updated policy description",
                        "instructions": "UPDATED_POLICY_CONTENT",
                    },
                    always_on["id"],
                )
                delete_skill(store, on_demand["id"])
            return super().complete_json(system, payload)

    model = EditingModel(
        {"queries": ["Review"]},
        {"action": "tool", "tool": "load_skill", "arguments": {"name": on_demand["name"]}},
        {"action": "final", "answer": "Review complete", "citations": [], "abstained": False},
    )
    expected = effective_revision_signature(graph, store)["workspace_dependencies"]
    report = query(
        "Review", base, store, counter, retrieval, graph=graph, generate=True, task_generator=model
    )

    assert report["status"] == "completed", report.get("error")
    assert "ORIGINAL_POLICY_CONTENT" in model.calls[1][0]
    assert "UPDATED_POLICY_CONTENT" not in model.calls[1][0]
    assert "Checklist for the review" in model.calls[1][0]
    observation = json.loads(model.calls[2][1]["observations"][0]["observation"])
    assert observation["instructions"] == "REMOVED_CHECKLIST_CONTENT"
    dependencies = report["workspace_dependencies"]
    assert dependencies == expected
    assert {tuple(item["node_path"]) for item in dependencies} == {("strategy", "worker")}
    assert {item["resource_id"] for item in dependencies} == {always_on["id"], on_demand["id"]}
    fingerprint = json.dumps(dependencies)
    for skill in (always_on, on_demand):
        assert all(skill[key] not in fingerprint for key in ("name", "description", "instructions"))
    current = effective_revision_signature(graph, store)["workspace_dependencies"]
    current_hashes = {item["resource_id"]: item["config_hash"] for item in current}
    assert all(current_hashes.get(item["resource_id"]) != item["config_hash"] for item in expected)


def test_standalone_agent_loop_keeps_skills_between_iterations(lab):
    from raglab.agent_runtime import run_agent
    from raglab.pipeline import Ledger
    from raglab.pipeline_models import QueryBundle, SearchInput
    from raglab.skills_store import delete_skill, save_skill

    base, store, counter, _ = lab
    skill = save_skill(
        store, {"name": "worker-policy", "description": "Policy", "instructions": "Initial rule"}
    )
    ledger = Ledger(store, store.start_run())
    ledger.begin("loop")

    class EditingModel(_SeqModel):
        def complete_json(self, system, payload):
            if len(self.calls) == 1:
                delete_skill(store, skill["id"])
            return super().complete_json(system, payload)

    final = {"action": "final", "answer": "Reviewed", "citations": [], "abstained": False}
    model = EditingModel(final, {"accepted": False, "feedback": "Retry"}, final, {"accepted": True})
    result = run_agent(
        "agent_loop",
        {"query": QueryBundle(original="Review", searches=(SearchInput(query="Review"),))},
        {"skills": [{"skill_id": skill["id"], "mode": "always_on"}]},
        base,
        store,
        counter,
        ledger,
        model,
    )
    assert result["diagnostics"]["accepted"]
    assert "Initial rule" in model.calls[0][0]
    assert "Initial rule" in model.calls[2][0]



