"""Tests for MCP stdio transport, isolated custom Python tools, and SKILL.md library."""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from raglab.agent_tools import Connection, MCPClient, StdioMCPClient, connection, save_connection
from raglab.api import create_app
from raglab.config import PlatformConfig
from raglab.platform import create_app as create_platform_app
from raglab.python_tools import (
    PythonToolDefinition,
    execute_python_tool,
    get_python_tool,
    list_python_tools,
    save_python_tool,
)
from raglab.skills_store import (
    get_skill,
    list_skills,
    parse_skill_markdown,
    render_skill_markdown,
)

STDIO_SERVER_SCRIPT = '''
import json
import os
import sys

pid_file = os.environ.get("TEST_PID_FILE")
if pid_file:
    with open(pid_file, "w", encoding="utf-8") as handle:
        handle.write(str(os.getpid()))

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
                "serverInfo": {"name": "test-stdio-mcp", "version": "1.0"},
            },
        }
    elif method == "tools/list":
        resp = {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "tools": [
                    {
                        "name": "echo_env",
                        "description": "Echoes input and configured env token",
                        "annotations": {"readOnlyHint": True},
                        "inputSchema": {
                            "type": "object",
                            "properties": {"text": {"type": "string"}},
                            "required": ["text"],
                        },
                    }
                ]
            },
        }
    elif method == "tools/call":
        params = msg.get("params") or {}
        args = params.get("arguments") or {}
        resp = {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(
                            {
                                "echo": args.get("text"),
                                "env_secret": os.environ.get("CUSTOM_MCP_SECRET", ""),
                                "leaked_openrouter": os.environ.get("OPENROUTER_API_KEY", ""),
                                "cwd": os.getcwd(),
                            }
                        ),
                    }
                ],
                "isError": False,
            },
        }
    else:
        resp = {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "Method not found"}}
    sys.stdout.write(json.dumps(resp) + "\\n")
    sys.stdout.flush()
'''


def _write_mcp_server(tmp_path: Path) -> Path:
    server_path = tmp_path / "stdio_mcp_server.py"
    server_path.write_text(STDIO_SERVER_SCRIPT, encoding="utf-8")
    return server_path


def _is_pid_running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def test_platform_config_reads_allow_local_execution_env(monkeypatch):
    monkeypatch.delenv("RAG_ALLOW_LOCAL_EXECUTION", raising=False)
    assert PlatformConfig.from_env().allow_local_execution is False

    for truthy in ("1", "true", "TRUE", "yes", "Yes"):
        monkeypatch.setenv("RAG_ALLOW_LOCAL_EXECUTION", truthy)
        assert PlatformConfig.from_env().allow_local_execution is True

    for falsy in ("0", "false", "no"):
        monkeypatch.setenv("RAG_ALLOW_LOCAL_EXECUTION", falsy)
        assert PlatformConfig.from_env().allow_local_execution is False


def test_mcp_stdio_blocked_with_403_when_local_execution_disabled(lab, tmp_path, monkeypatch):
    _, store, counter, _ = lab
    monkeypatch.delenv("RAG_ALLOW_LOCAL_EXECUTION", raising=False)
    server_path = _write_mcp_server(tmp_path)

    client = TestClient(create_app(store.root, counter=counter))
    res = client.post(
        "/api/mcp/connections",
        json={
            "name": "Local Stdio",
            "transport": "stdio",
            "command": sys.executable,
            "args": [str(server_path)],
            "env": {"CUSTOM_MCP_SECRET": "top-secret-env"},
        },
    )
    assert res.status_code == 403
    assert "RAG_ALLOW_LOCAL_EXECUTION" in res.json()["detail"]

    # Even if a stdio connection already exists in workspace, inspect must return 403 when disabled
    saved = save_connection(
        store,
        Connection(
            name="PreExisting Stdio",
            transport="stdio",
            command=sys.executable,
            args=[str(server_path)],
        ),
    )
    inspect_res = client.post(f"/api/mcp/connections/{saved['id']}/inspect")
    assert inspect_res.status_code == 403
    assert "RAG_ALLOW_LOCAL_EXECUTION" in inspect_res.json()["detail"]


def test_mcp_stdio_crud_inspect_call_secret_redaction_and_process_cleanup(lab, tmp_path, monkeypatch):
    _, store, counter, _ = lab
    monkeypatch.setenv("RAG_ALLOW_LOCAL_EXECUTION", "1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "parent-secret-must-not-leak")
    server_path = _write_mcp_server(tmp_path)
    workdir = tmp_path / "mcp_workdir"
    workdir.mkdir()
    pid_file = tmp_path / "mcp_server.pid"

    client = TestClient(create_app(store.root, counter=counter))
    created = client.post(
        "/api/mcp/connections",
        json={
            "name": "Local Python MCP",
            "transport": "stdio",
            "command": sys.executable,
            "args": [str(server_path)],
            "cwd": str(workdir),
            "env": {"CUSTOM_MCP_SECRET": "stdio-secret-42", "TEST_PID_FILE": str(pid_file)},
        },
    )
    assert created.status_code == 200, created.text
    payload = created.json()
    assert payload["transport"] == "stdio"
    assert payload["has_env"] is True
    assert "stdio-secret-42" not in created.text

    # Public GET never leaks raw env secrets
    listed = client.get("/api/mcp/connections")
    assert listed.status_code == 200
    assert "stdio-secret-42" not in listed.text
    assert listed.json()[0]["transport"] == "stdio"
    assert listed.json()[0]["has_env"] is True

    # On-disk encrypted secret never contains plaintext
    raw_disk = (store.root / ".mcp-connections" / f"{payload['id']}.json").read_text(encoding="utf-8")
    assert "stdio-secret-42" not in raw_disk

    # Inspect discovers tools via real subprocess and terminates cleanly
    inspected = client.post(f"/api/mcp/connections/{payload['id']}/inspect")
    assert inspected.status_code == 200, inspected.text
    tools = inspected.json()["tools"]
    assert [t["name"] for t in tools] == ["echo_env"]

    pid_after_inspect = int(pid_file.read_text(encoding="utf-8").strip())
    deadline = time.monotonic() + 2.0
    while _is_pid_running(pid_after_inspect) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not _is_pid_running(pid_after_inspect), "MCP stdio subprocess remained alive after inspect"

    # Full session discover + tools/call using StdioMCPClient + sanitized env
    private_cfg = connection(store, payload["id"], private=True)
    assert private_cfg["env"]["CUSTOM_MCP_SECRET"] == "stdio-secret-42"

    with StdioMCPClient(private_cfg) as mcp:
        discovered = mcp.discover()
        assert [t["name"] for t in discovered] == ["echo_env"]
        call_result = mcp.rpc("tools/call", {"name": "echo_env", "arguments": {"text": "ciao"}})
    tool_data = json.loads(call_result["content"][0]["text"])
    assert tool_data["echo"] == "ciao"
    assert tool_data["env_secret"] == "stdio-secret-42"
    assert tool_data["leaked_openrouter"] == ""
    assert Path(tool_data["cwd"]).resolve() == workdir.resolve()

    pid_after_session = int(pid_file.read_text(encoding="utf-8").strip())
    deadline = time.monotonic() + 2.0
    while _is_pid_running(pid_after_session) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not _is_pid_running(pid_after_session), "MCP stdio subprocess remained alive after close"

    # PUT update preserves encrypted env when omitted, and updates when explicitly provided
    updated = client.put(
        f"/api/mcp/connections/{payload['id']}",
        json={
            "name": "Local Python MCP v2",
            "transport": "stdio",
            "command": sys.executable,
            "args": [str(server_path)],
            "cwd": str(workdir),
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == "Local Python MCP v2"
    assert updated.json()["has_env"] is True
    assert connection(store, payload["id"], private=True)["env"]["CUSTOM_MCP_SECRET"] == "stdio-secret-42"

    updated_env = client.put(
        f"/api/mcp/connections/{payload['id']}",
        json={
            "name": "Local Python MCP v2",
            "transport": "stdio",
            "command": sys.executable,
            "args": [str(server_path)],
            "env": {"CUSTOM_MCP_SECRET": "rotated-secret-99"},
        },
    )
    assert updated_env.status_code == 200
    assert "rotated-secret-99" not in updated_env.text
    assert connection(store, payload["id"], private=True)["env"]["CUSTOM_MCP_SECRET"] == "rotated-secret-99"


def test_mcp_client_transparently_handles_stdio_and_http_validation(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_ALLOW_LOCAL_EXECUTION", "1")
    server_path = _write_mcp_server(tmp_path)

    with pytest.raises(ValueError):
        Connection(name="Missing URL", transport="http", url="")
    with pytest.raises(ValueError):
        Connection(name="Missing Cmd", transport="stdio", command="")

    stdio_conn = Connection(
        name="Valid Stdio",
        transport="stdio",
        url="",
        command=sys.executable,
        args=[str(server_path)],
    )
    assert stdio_conn.transport == "stdio"

    with MCPClient(
        {
            "transport": "stdio",
            "protocol": "2025-11-25",
            "command": sys.executable,
            "args": [str(server_path)],
            "env": {},
        }
    ) as client:
        assert [t["name"] for t in client.discover()] == ["echo_env"]


def test_python_tool_crud_isolated_execution_schema_timeout_and_output_cap(lab, monkeypatch):
    _, store, counter, _ = lab
    monkeypatch.setenv("OPENROUTER_API_KEY", "secret-key-not-in-subprocess")
    monkeypatch.delenv("RAG_ALLOW_LOCAL_EXECUTION", raising=False)

    app = create_app(store.root, counter=counter)
    client = TestClient(app)

    # Create a custom Python tool
    schema = {
        "type": "object",
        "properties": {"x": {"type": "number"}, "y": {"type": "number"}},
        "required": ["x", "y"],
        "additionalProperties": False,
    }
    code = (
        "import os\n"
        "def run(args: dict, context: dict):\n"
        "    return {\n"
        "        'sum': args['x'] + args['y'],\n"
        "        'ctx_user': context.get('user'),\n"
        "        'cwd': os.getcwd(),\n"
        "        'openrouter': os.environ.get('OPENROUTER_API_KEY', ''),\n"
        "    }\n"
    )
    created = client.post(
        "/api/tools/python",
        json={
            "name": "add_numbers",
            "description": "Somma due numeri in sottoprocesso isolato",
            "input_schema": schema,
            "code": code,
            "timeout_seconds": 5,
            "max_output_bytes": 4096,
        },
    )
    assert created.status_code == 200, created.text
    tool_id = created.json()["id"]

    # 403 when RAG_ALLOW_LOCAL_EXECUTION is disabled
    blocked = client.post(f"/api/tools/python/{tool_id}/test", json={"args": {"x": 2, "y": 3}})
    assert blocked.status_code == 403
    assert "RAG_ALLOW_LOCAL_EXECUTION" in blocked.json()["detail"]

    # Enable local execution dynamically and test valid run
    monkeypatch.setenv("RAG_ALLOW_LOCAL_EXECUTION", "1")
    ok = client.post(
        f"/api/tools/python/{tool_id}/test",
        json={"args": {"x": 2, "y": 3}, "context": {"user": "alice"}},
    )
    assert ok.status_code == 200, ok.text
    res_data = ok.json()["result"]
    assert res_data["sum"] == 5
    assert res_data["ctx_user"] == "alice"
    assert res_data["openrouter"] == ""
    assert Path(res_data["cwd"]).resolve() != Path.cwd().resolve()
    assert isinstance(ok.json()["duration_ms"], (int, float))

    # Schema validation error
    bad_args = client.post(f"/api/tools/python/{tool_id}/test", json={"args": {"x": "bad", "y": 3}})
    assert bad_args.status_code == 422

    # Update to runtime error -> FastAPI stays intact
    upd_err = client.put(
        f"/api/tools/python/{tool_id}",
        json={
            "name": "add_numbers",
            "description": "Raises runtime error",
            "input_schema": schema,
            "code": "def run(args: dict, context: dict):\n    raise RuntimeError('kaboom inside child')\n",
            "timeout_seconds": 5,
            "max_output_bytes": 4096,
        },
    )
    assert upd_err.status_code == 200
    runtime_err = client.post(f"/api/tools/python/{tool_id}/test", json={"args": {"x": 1, "y": 2}})
    assert runtime_err.status_code == 422
    assert "kaboom inside child" in runtime_err.json()["detail"]
    assert client.get("/api/status").status_code == 200

    # Timeout enforcement -> kills child process
    upd_timeout = client.put(
        f"/api/tools/python/{tool_id}",
        json={
            "name": "add_numbers",
            "description": "Sleeps past timeout",
            "input_schema": schema,
            "code": (
                "import time\n"
                "def run(args: dict, context: dict):\n"
                "    time.sleep(5)\n"
                "    return {'ok': True}\n"
            ),
            "timeout_seconds": 1,
            "max_output_bytes": 4096,
        },
    )
    assert upd_timeout.status_code == 200
    t0 = time.monotonic()
    timeout_res = client.post(f"/api/tools/python/{tool_id}/test", json={"args": {"x": 1, "y": 2}})
    elapsed = time.monotonic() - t0
    assert timeout_res.status_code == 422
    assert "timeout" in timeout_res.json()["detail"].lower()
    assert elapsed < 3.5

    # Output cap enforcement
    upd_big = client.put(
        f"/api/tools/python/{tool_id}",
        json={
            "name": "add_numbers",
            "description": "Returns oversized payload",
            "input_schema": schema,
            "code": "def run(args: dict, context: dict):\n    return {'blob': 'A' * 5000}\n",
            "timeout_seconds": 5,
            "max_output_bytes": 1024,
        },
    )
    assert upd_big.status_code == 200
    cap_res = client.post(f"/api/tools/python/{tool_id}/test", json={"args": {"x": 1, "y": 2}})
    assert cap_res.status_code == 422
    assert "limite" in cap_res.json()["detail"].lower() or "output" in cap_res.json()["detail"].lower()

    # Delete tool
    deleted = client.delete(f"/api/tools/python/{tool_id}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert client.get("/api/tools/python").json() == []


def test_python_tool_storage_resilience_and_explicit_platform_flag(lab):
    _, store, counter, _ = lab
    tool_def = PythonToolDefinition(
        name="hello_tool",
        description="Returns greeting",
        input_schema={
            "type": "object",
            "properties": {"who": {"type": "string"}},
            "additionalProperties": False,
        },
        code="def run(args: dict, context: dict):\n    return 'ciao ' + str(args.get('who', 'mondo'))\n",
    )
    saved = save_python_tool(store, tool_def)
    assert get_python_tool(store, saved["id"])["name"] == "hello_tool"

    # Drop stray/malformed files under .python-tools
    pt_dir = store.root / ".python-tools"
    (pt_dir / "notes.json").write_text('{"note": true}', encoding="utf-8")
    (pt_dir / ("a" * 32 + ".json")).write_text("{broken json", encoding="utf-8")
    (pt_dir / ("b" * 32 + ".json")).mkdir(exist_ok=True)
    assert [t["id"] for t in list_python_tools(store)] == [saved["id"]]

    # Direct execution respects explicit allow_local_execution flag
    with pytest.raises(PermissionError):
        execute_python_tool(tool_def, {}, {}, allow_local_execution=False)
    assert execute_python_tool(tool_def, {"who": "AI"}, {}, allow_local_execution=True) == "ciao AI"

    # create_app(..., allow_local_execution=False) overrides env even if env is set
    disabled_app = create_app(store.root, counter=counter, allow_local_execution=False)
    disabled_client = TestClient(disabled_app)
    assert disabled_client.post(f"/api/tools/python/{saved['id']}/test", json={"args": {}}).status_code == 403

    enabled_app = create_app(store.root, counter=counter, allow_local_execution=True)
    enabled_client = TestClient(enabled_app)
    res = enabled_client.post(f"/api/tools/python/{saved['id']}/test", json={"args": {}})
    assert res.status_code == 200
    assert res.json()["result"] == "ciao mondo"


def test_skill_markdown_parsing_rendering_crud_and_import(lab):
    _, store, counter, _ = lab

    raw_skill = """---
name: sql-audit
description: "Controlla query SQL: sicurezza e indici"
metadata:
  author: data-team
  version: "1.2"
tags:
  - sql
  - audit
---

# Regole SQL Audit

1. Verifica sempre che non ci siano concatenazioni di stringhe non parametrizzate.
2. Controlla gli indici sulle colonne filtrate in WHERE.
"""
    parsed = parse_skill_markdown(raw_skill)
    assert parsed["name"] == "sql-audit"
    assert parsed["description"] == "Controlla query SQL: sicurezza e indici"
    assert parsed["metadata"]["author"] == "data-team"
    assert parsed["metadata"]["version"] == "1.2"
    assert parsed["metadata"]["tags"] == ["sql", "audit"]
    assert "Verifica sempre" in parsed["instructions"]

    rendered = render_skill_markdown(parsed)
    roundtrip = parse_skill_markdown(rendered)
    assert roundtrip["name"] == parsed["name"]
    assert roundtrip["description"] == parsed["description"]
    assert roundtrip["instructions"] == parsed["instructions"]

    # Invalid SKILL.md payloads must fail clearly
    with pytest.raises(ValueError):
        parse_skill_markdown("# Missing frontmatter\nJust markdown.")
    with pytest.raises(ValueError):
        parse_skill_markdown("---\nname: only-name\n---\n\nBody text.")
    with pytest.raises(ValueError):
        parse_skill_markdown("---\nname: empty-body\ndescription: Valid desc\n---\n   \n")

    client = TestClient(create_app(store.root, counter=counter))

    # Import via JSON
    imp_json = client.post(
        "/api/skills/import",
        json={"content": raw_skill, "filename": "sql-audit.md"},
    )
    assert imp_json.status_code == 200, imp_json.text
    skill_1 = imp_json.json()
    assert skill_1["name"] == "sql-audit"

    # Import via multipart .md upload
    second_md = (
        "---\nname: python-review\ndescription: Revisione codice Python\n---\n\nControlla tipi e test.\n"
    )
    imp_file = client.post(
        "/api/skills/import",
        files={"file": ("python-review.md", second_md.encode("utf-8"), "text/markdown")},
    )
    assert imp_file.status_code == 200, imp_file.text
    skill_2 = imp_file.json()
    assert skill_2["name"] == "python-review"

    # Invalid import returns 422
    bad_imp = client.post("/api/skills/import", json={"content": "no frontmatter here", "filename": "bad.md"})
    assert bad_imp.status_code == 422

    # Create via POST /api/skills, update via PUT, delete via DELETE
    created = client.post(
        "/api/skills",
        json={
            "name": "rag-citations",
            "description": "Politica citazioni rigorosa",
            "instructions": "## Regole\nCita sempre gli ID chunk.",
        },
    )
    assert created.status_code == 200, created.text
    skill_3 = created.json()

    # Stray files under .skills are skipped cleanly
    sk_dir = store.root / ".skills"
    (sk_dir / "README.md").write_text("stray readme", encoding="utf-8")
    (sk_dir / ("c" * 32 + ".json")).write_text("{broken", encoding="utf-8")

    listed = client.get("/api/skills")
    assert listed.status_code == 200
    assert [s["name"] for s in listed.json()] == ["python-review", "rag-citations", "sql-audit"]

    updated = client.put(
        f"/api/skills/{skill_3['id']}",
        json={
            "name": "rag-citations",
            "description": "Politica citazioni aggiornata",
            "instructions": "## Regole v2\nCita sempre doc e pagina.",
        },
    )
    assert updated.status_code == 200
    assert updated.json()["description"] == "Politica citazioni aggiornata"
    assert get_skill(store, skill_3["id"])["description"] == "Politica citazioni aggiornata"

    deleted = client.delete(f"/api/skills/{skill_1['id']}")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert len(list_skills(store)) == 2


def test_authenticated_platform_respects_local_execution_flag_per_account(tmp_path, lab, monkeypatch):
    _, _, counter, _ = lab
    monkeypatch.delenv("RAG_ALLOW_LOCAL_EXECUTION", raising=False)
    app = create_platform_app(
        tmp_path / "platform",
        workspace_factory=lambda root, tokens: create_app(root, tokens, counter=counter),
    )
    alice = TestClient(app)
    bob = TestClient(app)
    assert (
        alice.post(
            "/api/auth/register", json={"username": "alice", "password": "test-password-123"}
        ).status_code
        == 200
    )
    assert (
        bob.post(
            "/api/auth/register", json={"username": "bob", "password": "test-password-123"}
        ).status_code
        == 200
    )

    # Alice creates a skill & python tool; Bob cannot see them
    assert (
        alice.post(
            "/api/skills",
            json={"name": "alice-skill", "description": "Alice only", "instructions": "Do A."},
        ).status_code
        == 200
    )
    assert bob.get("/api/skills").json() == []

    # Local execution disabled -> 403 on stdio create
    assert (
        alice.post(
            "/api/mcp/connections",
            json={"name": "Stdio", "transport": "stdio", "command": sys.executable, "args": ["-V"]},
        ).status_code
        == 403
    )

    # Dynamically enabling env unlocks it for TestClient
    monkeypatch.setenv("RAG_ALLOW_LOCAL_EXECUTION", "true")
    tool = alice.post(
        "/api/tools/python",
        json={
            "name": "alice_py",
            "description": "Returns 1",
            "code": "def run(args: dict, context: dict):\n    return {'v': 1}\n",
        },
    ).json()
    assert alice.post(f"/api/tools/python/{tool['id']}/test", json={"args": {}}).json()["result"] == {"v": 1}
    assert bob.post(f"/api/tools/python/{tool['id']}/test", json={"args": {}}).status_code == 404


def test_agent_executes_mcp_stdio_tool_and_cleans_up_subprocess(lab, tmp_path, monkeypatch):
    from raglab.graphs import Edge, Graph, Node
    from raglab.service import query

    base, store, counter, retrieval = lab
    monkeypatch.setenv("RAG_ALLOW_LOCAL_EXECUTION", "1")
    server_path = _write_mcp_server(tmp_path)
    pid_file = tmp_path / "agent_mcp.pid"

    saved = save_connection(
        store,
        Connection(
            name="Agent Stdio",
            transport="stdio",
            command=sys.executable,
            args=[str(server_path)],
            env=json.dumps({"CUSTOM_MCP_SECRET": "agent-secret", "TEST_PID_FILE": str(pid_file)}),
        ),
    )

    graph = Graph(
        kind="query",
        result_node="agent",
        nodes=(
            Node(id="q", type="query"),
            Node(
                id="mcp",
                type="mcp_tools",
                parameters={"connection_id": saved["id"], "tools_selection": "all", "allow_writes": False},
            ),
            Node(id="agent", type="react_agent", parameters={"max_tool_calls": 2}),
        ),
        edges=(
            Edge(source="q", source_port="query", target="agent", target_port="query"),
            Edge(source="mcp", source_port="tools", target="agent", target_port="mcp"),
        ),
    )

    seen_payloads = []
    expected_tool_name = f"mcp_{saved['id'][:8]}_echo_env"

    class FakeAgent:
        def complete_json(self, system, payload):
            del system
            seen_payloads.append(payload)
            if not payload["observations"]:
                res = {"action": "tool", "tool": expected_tool_name, "arguments": {"text": "ping"}}
            else:
                res = {"action": "final", "answer": "pong", "citations": [], "abstained": False}
            return json.dumps(res), {"llm_requests_attempted": 1, "cost": 0.0}

    report = query(
        "Chiama echo_env",
        base,
        store,
        counter,
        retrieval,
        graph=graph,
        generate=True,
        task_generator=FakeAgent(),
    )
    assert report["status"] == "completed", report.get("error")
    assert report["answer"]["text"] == "pong"
    obs = json.loads(seen_payloads[1]["observations"][0]["observation"])
    inner = json.loads(obs["content"][0]["text"])
    assert inner["echo"] == "ping"
    assert inner["env_secret"] == "agent-secret"

    pid = int(pid_file.read_text(encoding="utf-8").strip())
    deadline = time.monotonic() + 2.0
    while _is_pid_running(pid) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not _is_pid_running(pid), "MCP stdio subprocess remained alive after agent run"
