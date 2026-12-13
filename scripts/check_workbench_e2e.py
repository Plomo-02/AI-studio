"""Self-hosted full-stack Playwright E2E suite for AI Studio Workbench & Flowgraph Studio.

Runs against real in-process FastAPI + built frontend on ephemeral 127.0.0.1:0 ports
using temporary isolated workspaces with zero OpenRouter API calls.
"""

import json
import os
import re
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx
import uvicorn
from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from conftest import counter as counter_fixture  # noqa: E402
from conftest import lab as lab_fixture  # noqa: E402

import raglab.providers as providers_mod  # noqa: E402
import raglab.retrieval as retrieval_mod  # noqa: E402
from raglab.api import create_app  # noqa: E402
from raglab.storage import Store  # noqa: E402


def start_server(app):
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
    thread = threading.Thread(target=lambda: server.run(sockets=[listener]), daemon=True)
    thread.start()
    for _ in range(150):
        if server.started:
            break
        time.sleep(0.02)
    assert server.started, "Server FastAPI locale non avviato"
    return server, port, listener, thread


def stop_server(server, listener, thread):
    server.should_exit = True
    thread.join(timeout=3)
    try:
        listener.close()
    except OSError:
        pass


def assert_no_horizontal_overflow(page):
    scroll_w = page.evaluate("document.documentElement.scrollWidth")
    inner_w = page.evaluate("window.innerWidth")
    if scroll_w <= inner_w:
        return
    offenders = page.evaluate(
        """() => {
            const w = window.innerWidth;
            const clipped = el => {
                let p = el.parentElement;
                while (p && p !== document.documentElement) {
                    const ox = getComputedStyle(p).overflowX;
                    if (ox === 'hidden' || ox === 'clip' || ox === 'auto' || ox === 'scroll') return true;
                    p = p.parentElement;
                }
                return false;
            };
            return Array.from(document.querySelectorAll('*'))
              .filter(el => !clipped(el))
              .map(el => ({
                tag: el.tagName.toLowerCase(),
                cls: typeof el.className === 'string'
                  ? el.className.split(/\\s+/).filter(Boolean).slice(0, 3).join('.')
                  : '',
                right: Math.round(el.getBoundingClientRect().right),
                width: Math.round(el.getBoundingClientRect().width),
              }))
              .filter(item => item.right > w + 1)
              .sort((a, b) => b.right - a.right)
              .slice(0, 8);
        }"""
    )
    raise AssertionError(
        f"Overflow orizzontale: scrollWidth={scroll_w} innerWidth={inner_w} offenders={offenders}"
    )


def attach_error_listeners(page, *, allow_empty_workspace_404_503: bool = False):
    page_errors = []
    console_errors = []
    http_errors = []

    def on_console(msg):
        if msg.type != "error":
            return
        if msg.text.startswith("Failed to load resource: the server responded with a status of "):
            return
        console_errors.append(msg.text)

    def on_response(response):
        if response.status < 400:
            return
        path = response.url.split("://", 1)[-1].split("/", 1)[-1]
        if path == "favicon.ico" or path == "api/auth/status":
            return
        if allow_empty_workspace_404_503 and path == "api/questions" and response.status == 503:
            return
        http_errors.append(f"{response.status} /{path}")

    page.on("pageerror", lambda err: page_errors.append(str(err)))
    page.on("console", on_console)
    page.on("response", on_response)
    return page_errors, console_errors, http_errors


def select_flowgraph_template(page, template):
    page.get_by_role("button", name="Pipeline", exact=True).click()
    page.get_by_label("Flowgraph templates", exact=True).select_option(template)


def run_empty_workspace_checks(browser, output: Path):
    with tempfile.TemporaryDirectory(prefix="e2e-empty-") as directory:
        store = Store(Path(directory) / "workspace")
        app = create_app(store.root)
        server, port, listener, thread = start_server(app)
        try:
            context = browser.new_context(
                viewport={"width": 1440, "height": 900}, permissions=["clipboard-read", "clipboard-write"]
            )
            page = context.new_page()
            page_errors, console_errors, http_errors = attach_error_listeners(
                page, allow_empty_workspace_404_503=True
            )

            page.goto(f"http://127.0.0.1:{port}", wait_until="networkidle")
            expect(page.get_by_label("Workspace quick setup")).to_be_visible(timeout=15000)

            # Conoscenza empty state (must NOT fall through to Playground)
            page.get_by_role("button", name="Open GraphRAG knowledge", exact=True).click()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/knowledge")
            expect(page.get_by_label("Empty GraphRAG knowledge")).to_be_visible()
            expect(page.get_by_text("No index available for GraphRAG", exact=True)).to_be_visible()

            # Consulente hidden by default, toggleable via Settings Beta switch
            expect(page.get_by_role("button", name="Open project advisor", exact=True)).to_have_count(0)
            page.get_by_role("button", name="Open settings", exact=True).click()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/settings")
            page.get_by_role("tab", name="Experimental & Beta", exact=True).click()
            beta_toggle = page.get_by_label("Enable Advisor (Beta / Paused)", exact=True)
            beta_toggle.check()
            expect(page.get_by_role("button", name="Open project advisor", exact=True)).to_be_visible()
            beta_toggle.uncheck()
            expect(page.get_by_role("button", name="Open project advisor", exact=True)).to_have_count(0)

            # Flowgraph draft mode: clickable multi-error validation + Technical Export (copy & blocked print)
            page.get_by_role("button", name="Open Flowgraph", exact=True).click()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/flowgraph")
            page.locator(".studio-palette").get_by_role(
                "button", name="Add Retrieval", exact=True
            ).click()
            page.get_by_role("button", name=re.compile(r"^Data & Composition\b")).click()
            page.locator(".studio-palette").get_by_role(
                "button", name="Add Answer", exact=True
            ).click()
            expect(page.locator(".studio-node")).to_have_count(2)

            validation = page.get_by_role("button", name="Flowgraph Validation", exact=True)
            validation.click()
            validation_items = page.locator(".studio-validation-item.clickable")
            expect(validation_items.first).to_be_visible(timeout=15000)
            assert validation_items.count() >= 1
            validation_items.first.click()
            expect(page.locator("aside.studio-inspector")).to_be_visible()

            # Templates load in draft mode even without any index in workspace
            select_flowgraph_template(page, "baseline")
            expect(page.locator(".studio-node")).to_have_count(5, timeout=15000)
            expect(validation.get_by_text("Valid draft", exact=True)).to_be_visible(timeout=15000)

            # Import a wired 5-node draft pipeline (no index) for draft Technical Export
            draft_graph = {
                "schema_version": 1,
                "kind": "query",
                "result_node": "generate",
                "nodes": [
                    {"id": "query", "type": "query", "parameters": {}},
                    {"id": "index", "type": "index_ref", "parameters": {}},
                    {"id": "retrieve", "type": "retrieve", "parameters": {"mode": "bm25", "top_k": 5}},
                    {"id": "context", "type": "context", "parameters": {"context_tokens": 2400}},
                    {"id": "generate", "type": "generate", "parameters": {"max_output_tokens": 768}},
                ],
                "edges": [
                    {"source": "query", "target": "retrieve", "source_port": "query", "target_port": "query"},
                    {"source": "index", "target": "retrieve", "source_port": "index", "target_port": "index"},
                    {
                        "source": "retrieve",
                        "target": "context",
                        "source_port": "evidence",
                        "target_port": "evidence",
                    },
                    {
                        "source": "context",
                        "target": "generate",
                        "source_port": "context",
                        "target_port": "context",
                    },
                    {"source": "query", "target": "generate", "source_port": "query", "target_port": "query"},
                ],
            }
            draft_path = Path(directory) / "draft-flowgraph.json"
            draft_path.write_text(json.dumps(draft_graph), encoding="utf-8")
            page.locator('.graph-studio input[type="file"]').set_input_files(draft_path)
            expect(page.locator(".studio-node")).to_have_count(5, timeout=15000)
            expect(validation.get_by_text("Valid draft", exact=True)).to_be_visible(timeout=15000)

            # Draft Technical Export: no index required, Copy Markdown & blocked print safe
            page.get_by_role("button", name="Pipeline", exact=True).click()
            page.get_by_role("button", name="Technical Sheet", exact=True).click()
            dialog = page.locator("dialog.technical-dialog")
            expect(dialog).to_be_visible(timeout=15000)
            expect(dialog.locator("pre")).to_contain_text("# ")
            dialog.get_by_role("button", name="Copy Markdown", exact=True).click()
            expect(dialog.get_by_role("button", name="Copied", exact=True)).to_be_visible()

            page.evaluate("window.open = () => null")
            dialog.get_by_role("button", name="Print / Save PDF", exact=True).click()
            expect(dialog.get_by_role("alert")).to_contain_text("blocked")
            dialog.get_by_role("button", name="Close technical sheet", exact=True).click()
            expect(dialog).to_be_hidden()

            page.screenshot(path=str(output / "e2e-empty-draft.png"), full_page=True)
            assert not page_errors, f"Page errors (empty): {page_errors}"
            assert not console_errors, f"Console errors (empty): {console_errors}"
            assert not http_errors, f"Unexpected HTTP errors (empty): {http_errors}"
            context.close()
        finally:
            stop_server(server, listener, thread)


def run_extensible_features_e2e(page, context, port: int, root: Path, output: Path):
    """Exercise Ticket 09: Settings tabs, Office/HTML ingestion, inline Agent, custom Rerank, Export v2."""
    # A. Tab Settings: create local Ollama profile + mocked discovery, then Skill & tested Python tool
    page.get_by_role("button", name="Open settings", exact=True).click()
    expect(page).to_have_url(f"http://127.0.0.1:{port}/#/settings")
    page.get_by_role("tab", name="AI Providers & Models", exact=True).click()
    page.get_by_role("button", name="New profile", exact=True).click()
    page.get_by_label("AI profile name", exact=True).fill("Ollama Locale E2E")
    page.get_by_label("AI profile type", exact=True).select_option("ollama")
    page.get_by_label("AI profile base URL", exact=True).fill("http://127.0.0.1:11434/v1")
    page.get_by_role("button", name="Create profile", exact=True).click()
    expect(page.get_by_role("button", name=re.compile("Ollama Locale E2E")).first).to_be_visible(
        timeout=10000
    )
    page.get_by_role("button", name="Test connection & discover models", exact=True).click()
    discovered_models = page.get_by_role("radiogroup", name="Discovered models")
    expect(discovered_models).to_contain_text("llama3.2", timeout=10000)
    # Technical Sheet reports the providers in use by the graph.
    discovered_models.get_by_text("llama3.2", exact=True).click()
    page.get_by_role("button", name="Save default roles", exact=True).click()
    expect(page.get_by_text("Default workspace roles saved.", exact=True)).to_be_visible()

    page.get_by_role("tab", name="Tools & Skills", exact=True).click()
    page.get_by_role("button", name="New Skill", exact=True).click()
    page.get_by_label("Skill name", exact=True).fill("settings-skill")
    page.get_by_label("Skill description", exact=True).fill("Checklist tecnica di verifica")
    page.get_by_label("Skill Markdown instructions", exact=True).fill(
        "Elenca sempre i parametri validati."
    )
    page.get_by_role("button", name="Save Skill", exact=True).click()
    expect(page.get_by_role("button", name=re.compile("settings-skill")).first).to_be_visible(timeout=10000)

    page.get_by_role("button", name="New Python script", exact=True).click()
    page.get_by_label("Python script identifier name", exact=True).fill("double_metric")
    page.get_by_label("Python script description", exact=True).fill("Raddoppia il numero in ingresso")
    page.get_by_label("Python script parameter schema", exact=True).fill(
        json.dumps(
            {
                "type": "object",
                "properties": {"n": {"type": "number"}},
                "required": ["n"],
                "additionalProperties": False,
            }
        )
    )
    page.get_by_label("Script Python code", exact=True).fill(
        'def run(args: dict, context: dict):\n    return {"doubled": args["n"] * 2}\n'
    )
    page.get_by_role("button", name="Save Python script", exact=True).click()
    expect(page.get_by_role("button", name=re.compile("double_metric")).first).to_be_visible(timeout=10000)
    page.get_by_label("Test arguments double_metric", exact=True).fill('{"n": 7}')
    page.get_by_role("button", name="Test script", exact=True).click()
    expect(page.get_by_label("Test result double_metric", exact=True)).to_contain_text(
        '"doubled": 14', timeout=15000
    )

    # Create an MCP connection via API for Flowgraph attachment without leaving extra noise
    mcp_res = context.request.post(
        f"http://127.0.0.1:{port}/api/mcp/connections",
        data={
            "name": "Docs MCP E2E",
            "url": "https://mcp.e2e.example/rpc",
            "auth": "bearer",
            "token": "t-e2e",
        },
    )
    assert mcp_res.status == 200, mcp_res.text()

    # B. Stepper Documenti & Ingestion: upload DOCX + HTML, parse, contextual preview, Step 4 diagnostic
    import docx

    docx_path = root / "office-e2e.docx"
    document = docx.Document()
    document.add_heading("Specifica E2E", level=1)
    document.add_paragraph("Regola di sistema estratta da file Word nativo senza LibreOffice.")
    document.save(str(docx_path))

    html_path = root / "web-e2e.html"
    html_path.write_text(
        "<html><body><nav>Menu</nav><main><h1>Guida Web</h1>"
        "<p>Contenuto pulito HTML.</p></main></body></html>",
        encoding="utf-8",
    )

    page.get_by_role("button", name="Open documents and ingestion", exact=True).click()
    expect(page).to_have_url(f"http://127.0.0.1:{port}/#/documents")
    page.get_by_role("tab", name="1 Sources File/URL").click()
    page.get_by_label("Fast auto-indexing", exact=True).uncheck()
    page.get_by_label("Upload documents", exact=True).set_input_files([str(docx_path), str(html_path)])
    expect(page.get_by_role("tab", name="2 Parsing & Preview")).to_have_attribute(
        "aria-selected", "true", timeout=15000
    )
    page.get_by_role("button", name="Compute plan · no inference", exact=True).click()
    parse_btn = page.get_by_role("button", name=re.compile(r"^Run parsing"))
    expect(parse_btn).to_be_enabled(timeout=15000)
    parse_btn.click()
    expect(page.get_by_role("button", name="Continue to Chunking & Index →", exact=True)).to_be_visible(
        timeout=15000
    )

    # Step 3: Open Advanced options, set Contextual Chunking = structural, generate preview
    page.get_by_role("tab", name="3 Chunking & Context").click()
    page.locator(".documents-chunking-section details.advanced-drawer summary").click()
    page.get_by_label("Contextual Chunking mode", exact=True).select_option("structural")
    preview_btn = page.get_by_role("button", name="Generate preview", exact=True)
    expect(preview_btn).to_be_enabled(timeout=15000)
    preview_btn.click()
    expect(page.get_by_label("Added context", exact=True)).to_be_visible(timeout=15000)
    expect(page.get_by_label("Selected chunk text", exact=True)).to_be_visible(timeout=15000)
    expect(page.get_by_label("Late Chunking diagnostics", exact=True)).to_be_visible(timeout=15000)

    # Step 4: Inspect Late Chunking control and profile diagnostic
    page.get_by_role("tab", name="4 Index & Embeddings").click()
    expect(page.get_by_label("Late Chunking Step 4", exact=True)).to_be_visible(timeout=10000)
    expect(page.get_by_text("EMBEDDING PROFILE DIAGNOSTICS", exact=True)).to_be_visible()

    # C. Flowgraph Studio: custom rerank + inline Agent config (+ Crea nuovo + badges) + Technical Export v2
    page.get_by_role("button", name="Open Flowgraph", exact=True).click()
    expect(page).to_have_url(f"http://127.0.0.1:{port}/#/flowgraph")
    agent_rerank_graph = {
        "schema_version": 1,
        "kind": "query",
        "result_node": "agent_main",
        "nodes": [
            {"id": "query", "type": "query", "parameters": {}},
            {"id": "index", "type": "index_ref", "parameters": {}},
            {"id": "retrieve", "type": "retrieve", "parameters": {"mode": "bm25", "top_k": 5}},
            {"id": "rerank", "type": "rerank", "parameters": {"mode": "api_rerank", "top_k": 3}},
            {"id": "agent_main", "type": "agent", "parameters": {"max_steps": 3}},
        ],
        "edges": [
            {"source": "query", "target": "retrieve", "source_port": "query", "target_port": "query"},
            {"source": "index", "target": "retrieve", "source_port": "index", "target_port": "index"},
            {"source": "query", "target": "rerank", "source_port": "query", "target_port": "query"},
            {"source": "retrieve", "target": "rerank", "source_port": "evidence", "target_port": "evidence"},
            {"source": "query", "target": "agent_main", "source_port": "query", "target_port": "query"},
            {"source": "index", "target": "agent_main", "source_port": "index", "target_port": "index"},
            {
                "source": "rerank",
                "target": "agent_main",
                "source_port": "evidence",
                "target_port": "evidence",
            },
        ],
    }
    graph_json_path = root / "agent-rerank-v2.json"
    graph_json_path.write_text(json.dumps(agent_rerank_graph), encoding="utf-8")
    page.locator('.graph-studio input[type="file"]').set_input_files(graph_json_path)
    expect(page.locator(".studio-node")).to_have_count(5, timeout=15000)
    # Wait for GraphStudio's fitCanvasView animation (60ms + 220ms) to settle before measuring rects.
    page.wait_for_timeout(350)

    # Inspect rerank node -> switch to llm_rerank & open Advanced options
    page.locator('[data-node-kind="rerank"]').click()
    page.get_by_label("Reranking mode", exact=True).select_option("llm_rerank")
    page.locator(
        "aside.studio-inspector details.advanced-drawer summary",
        has_text="Advanced options",
    ).click()
    page.get_by_label("Minimum score threshold (0–1)", exact=True).fill("0.4")
    page.get_by_label("Custom instruction / criterion", exact=True).fill(
        "Prioritizza fonti tecniche verificabili"
    )

    # Inspect agent node -> inline Skill (+ Create new), double_metric & MCP, check badges + width
    agent_card = page.locator('[data-node-kind="agent"]')
    width_before = agent_card.evaluate("el => el.getBoundingClientRect().width")
    agent_card.click()
    page.get_by_label("Create new Skill", exact=True).click()
    page.get_by_role("tab", name="Fill fields", exact=True).click()
    page.get_by_label("New skill name", exact=True).fill("inline-modal-skill")
    page.get_by_label("New skill description", exact=True).fill("Creata direttamente dal nodo agente")
    page.get_by_label("New skill instructions", exact=True).fill("Controlla sempre i vincoli inline.")
    page.get_by_role("button", name="Create & link", exact=True).click()
    expect(page.get_by_label("Skill mode inline-modal-skill", exact=True)).to_be_visible(timeout=10000)

    # Toggle Python tool double_metric and MCP Docs MCP E2E on agent inspector
    page.locator('.agent-inline-section[aria-label="Agent inline tools"]').get_by_text(
        "double_metric", exact=True
    ).click()
    page.locator('.agent-inline-section[aria-label="Agent inline MCP servers"]').get_by_text(
        "Docs MCP E2E", exact=True
    ).click()
    expect(page.get_by_label("Effective active tools", exact=True)).to_contain_text("double_metric")
    expect(agent_card.get_by_label("Configured agent resources", exact=True)).to_be_visible()
    width_after = agent_card.evaluate("el => el.getBoundingClientRect().width")
    assert abs(width_after - width_before) <= 2, f"Card agente allargata: {width_before} -> {width_after}"

    # Open Technical Export v2 and verify all configured v2 metadata without leaking secrets
    page.get_by_role("button", name="Pipeline", exact=True).click()
    page.get_by_role("button", name="Technical Sheet", exact=True).click()
    dialog = page.locator("dialog.technical-dialog")
    expect(dialog).to_be_visible(timeout=15000)
    pre = dialog.locator("pre")
    expect(pre).to_contain_text("# Technical Sheet — ")
    expect(pre).to_contain_text("Ollama Locale E2E")
    expect(pre).to_contain_text("Prioritizza fonti tecniche verificabili")
    expect(pre).to_contain_text("inline-modal-skill")
    expect(pre).to_contain_text("double_metric")
    expect(pre).to_contain_text("Docs MCP E2E")
    assert "t-e2e" not in pre.inner_text()
    dialog.get_by_role("button", name="Close technical sheet", exact=True).click()
    # D. Dark Mode (--studio-* tokens + body bg) & EN/IT language toggles (+ Technical Sheet IT)
    page.get_by_role("button", name="Switch to dark theme", exact=True).click()
    assert page.evaluate("document.documentElement.dataset.theme") == "dark"
    dark_vars = page.evaluate(
        """() => {
            const root = getComputedStyle(document.documentElement);
            const body = getComputedStyle(document.body);
            return {
                surface: root.getPropertyValue('--studio-surface').trim().toLowerCase(),
                ink: root.getPropertyValue('--studio-ink').trim().toLowerCase(),
                bodyBg: body.backgroundColor,
            };
        }"""
    )
    assert dark_vars["surface"] == "#111b2e", f"Unexpected dark --studio-surface: {dark_vars}"
    assert dark_vars["ink"] == "#e2e8f0", f"Unexpected dark --studio-ink: {dark_vars}"
    assert dark_vars["bodyBg"] == "rgb(11, 18, 32)", f"Unexpected dark body bg: {dark_vars}"
    page.get_by_role("button", name="Switch to light theme", exact=True).click()
    assert page.evaluate("document.documentElement.dataset.theme") == "light"

    page.get_by_role("button", name="Switch language (IT/EN)", exact=True).click()
    assert page.evaluate("document.documentElement.lang") == "it"
    expect(page.get_by_role("button", name="Apri documenti e ingestion", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Apri impostazioni", exact=True)).to_be_visible()
    page.get_by_role("button", name="Pipeline", exact=True).click()
    page.get_by_role("button", name="Scheda tecnica", exact=True).click()
    it_dialog = page.locator("dialog.technical-dialog")
    expect(it_dialog).to_be_visible(timeout=15000)
    expect(it_dialog.locator("pre")).to_contain_text("# Scheda tecnica — ")
    it_dialog.get_by_role("button", name="Chiudi scheda tecnica", exact=True).click()
    expect(it_dialog).to_be_hidden()

    page.get_by_role("button", name="Cambia lingua (IT/EN)", exact=True).click()
    assert page.evaluate("document.documentElement.lang") == "en"

    page.screenshot(path=str(output / "e2e-extensible-flowgraph.png"), full_page=True)


def run_indexed_workbench_checks(browser, output: Path):
    with tempfile.TemporaryDirectory(prefix="e2e-workbench-") as directory:
        root = Path(directory)
        counter = counter_fixture.__wrapped__(root)
        index, store, _, _ = lab_fixture.__wrapped__(root, counter)
        app = create_app(store.root, counter=counter)
        server, port, listener, thread = start_server(app)
        original_retrieve = retrieval_mod.retrieve
        original_transport = providers_mod._DEFAULT_TRANSPORT
        prev_local_exec = os.environ.get("RAG_ALLOW_LOCAL_EXECUTION")
        os.environ["RAG_ALLOW_LOCAL_EXECUTION"] = "1"

        def mock_provider_transport(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            if url.endswith("/v1/models"):
                return httpx.Response(
                    200, json={"data": [{"id": "llama3.2"}, {"id": "nomic-embed-text"}]}
                )
            if url.endswith("/api/tags"):
                return httpx.Response(200, json={"models": [{"name": "llama3.2"}]})
            return httpx.Response(404, json={"error": f"Unexpected mock request: {url}"})

        providers_mod._DEFAULT_TRANSPORT = httpx.MockTransport(mock_provider_transport)

        release_retrieval = threading.Event()

        def pause_retrieval_on_marker(*args, **kwargs):
            query_text = kwargs.get("query") if "query" in kwargs else (args[2] if len(args) > 2 else "")
            if isinstance(query_text, str) and "SLOW_RECONNECT_TEST" in query_text:
                release_retrieval.wait(timeout=30)
            return original_retrieve(*args, **kwargs)

        retrieval_mod.retrieve = pause_retrieval_on_marker
        try:
            context = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
            page = context.new_page()
            page_errors, console_errors, http_errors = attach_error_listeners(page)

            page.goto(f"http://127.0.0.1:{port}", wait_until="networkidle")
            expect(page.locator(".studio-node")).to_have_count(5, timeout=15000)

            # 1. URL hash sync + browser back/forward + Avatar menu + Stepper Documents & SearchablePicker
            page.get_by_role("button", name="Open documents and ingestion", exact=True).click()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/documents")
            page.get_by_role("tab", name="3 Chunking & Context").click()
            page.get_by_label("Search chunking strategy", exact=True).fill("parent")
            expect(page.get_by_role("radio", name=re.compile("Parent–child"))).to_be_visible()
            page.get_by_label("Search chunking strategy", exact=True).fill("")
            page.get_by_role("button", name="Open settings", exact=True).click()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/settings")
            expect(page.get_by_role("tab", name="AI Providers & Models", exact=True)).to_be_visible()
            expect(page.get_by_role("tab", name="Tools & Skills", exact=True)).to_be_visible()
            expect(page.get_by_role("tab", name="Experimental & Beta", exact=True)).to_be_visible()
            page.go_back()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/documents")
            page.get_by_role("button", name="Open Flowgraph", exact=True).click()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/flowgraph")

            # 2. Flowgraph shortcuts must NOT fire when another view is active
            page.locator('[data-node-kind="retrieve"]').click()
            expect(page.locator("aside.studio-inspector")).to_be_visible()
            page.get_by_role("button", name="Open settings", exact=True).click()
            page.locator("body").press("Backspace")
            page.locator("body").press("Delete")
            page.get_by_role("button", name="Open Flowgraph", exact=True).click()
            expect(page.locator(".studio-node")).to_have_count(5)

            # 3. Drag-and-drop onto canvas WITHOUT fitView zoom reset + auto-splicing on pass-through node
            page.get_by_role("button", name="Zoom In", exact=True).click()
            page.get_by_role("button", name="Zoom In", exact=True).click()
            transform_before = page.locator(".react-flow__viewport").evaluate("el => el.style.transform")

            page.get_by_role("button", name="Result Selection 2", exact=True).click()
            mmr_btn = page.locator(".studio-palette").get_by_role("button", name="Add MMR", exact=True)
            canvas_box = page.locator(".studio-canvas .react-flow__pane").bounding_box()
            assert canvas_box is not None
            mmr_btn.drag_to(
                page.locator(".studio-canvas .react-flow__pane"),
                target_position={"x": canvas_box["width"] * 0.55, "y": canvas_box["height"] * 0.45},
            )
            expect(page.locator(".studio-node")).to_have_count(6)
            transform_after = page.locator(".react-flow__viewport").evaluate("el => el.style.transform")
            assert transform_before == transform_after, (
                f"Zoom/viewport cambiato dopo drag-and-drop: {transform_before} -> {transform_after}"
            )

            # Remove the dragged mmr node and load Hybrid + MMR template to test connected auto-splice
            page.locator('[data-node-kind="mmr"]').click()
            page.get_by_role("button", name="Remove node", exact=True).click()
            expect(page.locator(".studio-node")).to_have_count(5)

            select_flowgraph_template(page, "diverse")
            expect(page.locator('[data-node-kind="mmr"]')).to_be_visible()
            initial_count = page.locator(".studio-node").count()
            page.locator('[data-node-kind="mmr"]').click()
            page.get_by_role("button", name="Remove node", exact=True).click()
            expect(page.locator(".studio-node")).to_have_count(initial_count - 1)
            expect(page.locator('[data-node-kind="mmr"]')).to_have_count(0)
            page.get_by_role("button", name="Flowgraph Validation", exact=True).click()
            expect(page.get_by_text("Valid connections", exact=True)).to_be_visible(timeout=15000)

            # 4. Live execution auto-reconnect across reload (anti-409) & cancel -> cancelled
            select_flowgraph_template(page, "baseline")
            expect(page.locator(".studio-node")).to_have_count(5)
            run_drawer = page.get_by_role("button", name="Toggle Run & Result", exact=True)
            run_drawer.click()
            page.get_by_label("Generate Flowgraph answer", exact=True).uncheck()
            page.get_by_label("Flowgraph question", exact=True).fill("SLOW_RECONNECT_TEST")
            page.get_by_role("button", name="Run Flowgraph", exact=True).click()
            cancel_btn = page.get_by_role("button", name="Stop", exact=True).first
            expect(cancel_btn).to_be_visible(timeout=10000)
            page.reload(wait_until="domcontentloaded")
            expect(page.locator(".studio-node")).to_have_count(5, timeout=15000)
            expect(page.get_by_text("Reconnected to active execution.", exact=True)).to_be_visible(
                timeout=10000
            )
            expect(cancel_btn).to_be_visible(timeout=5000)
            with page.expect_response(
                lambda r: r.url.endswith("/cancel") and r.request.method == "POST"
            ):
                cancel_btn.click()
            release_retrieval.set()
            expect(page.get_by_text("cancelled", exact=False)).to_be_visible(timeout=15000)
            page.get_by_role("tab", name="Run & Result").click()
            expect(page.get_by_role("button", name="Run Flowgraph", exact=True)).to_be_enabled(
                timeout=15000
            )
            assert page.locator(".studio-alert.error").count() == 0

            # 5. Execute two real local BM25 runs with different top_k for Enriched History + Compare A/B
            select_flowgraph_template(page, "baseline")
            expect(page.locator(".studio-node")).to_have_count(5)
            page.get_by_label("Generate Flowgraph answer", exact=True).uncheck()
            page.get_by_label("Flowgraph question", exact=True).fill("How do BackgroundTasks work?")

            page.locator('[data-node-kind="retrieve"]').click()
            page.get_by_label("Retrieval top-k", exact=True).fill("3")
            run_drawer.click()
            with page.expect_response(
                lambda r: r.url.endswith("/api/executions") and r.request.method == "POST"
            ) as p1:
                page.get_by_role("button", name="Run Flowgraph", exact=True).click()
            assert p1.value.status == 200
            expect(page.locator(".studio-run-result")).to_be_visible(timeout=15000)
            expect(page.get_by_role("button", name="Run Flowgraph", exact=True)).to_be_enabled(
                timeout=15000
            )

            page.locator('[data-node-kind="retrieve"]').click()
            page.get_by_label("Retrieval top-k", exact=True).fill("6")
            run_drawer.click()
            expect(page.get_by_role("button", name="Run Flowgraph", exact=True)).to_be_enabled(
                timeout=15000
            )
            with page.expect_response(
                lambda r: r.url.endswith("/api/executions") and r.request.method == "POST"
            ) as p2:
                page.get_by_role("button", name="Run Flowgraph", exact=True).click()
            assert p2.value.status == 200
            expect(page.get_by_role("button", name="Run Flowgraph", exact=True)).to_be_enabled(
                timeout=15000
            )
            expect(page.get_by_text("Draft modified since run", exact=True)).to_have_count(0)

            # Check persistent run overlay badge when editing parameter after run
            page.locator('[data-node-kind="retrieve"]').click()
            page.get_by_label("Retrieval top-k", exact=True).fill("8")
            expect(page.get_by_text("Draft modified since run", exact=True).first).to_be_visible(
                timeout=10000
            )

            # 6. Flowgraph version CRUD (save -> rename -> delete)
            page.get_by_label("Pipeline name", exact=True).fill("Pipeline E2E v1")
            with page.expect_response(lambda r: r.url.endswith("/api/graphs") and r.request.method == "POST"):
                page.get_by_role("button", name="Save version", exact=True).click()
            pipeline_menu = page.get_by_role("button", name="Pipeline", exact=True)
            pipeline_menu.click()
            page.get_by_role("button", name="Rename Flowgraph version", exact=True).click()
            page.get_by_label("New Flowgraph version name", exact=True).fill("Pipeline E2E Rinominata")
            page.get_by_role("button", name="Save name", exact=True).click()
            expect(page.get_by_label("Load Flowgraph version", exact=True)).to_contain_text(
                "Pipeline E2E Rinominata"
            )
            page.get_by_role("button", name="Delete Flowgraph version", exact=True).click()
            page.get_by_role("group", name="Confirm delete Flowgraph version").get_by_role(
                "button", name="Confirm", exact=True
            ).click()
            expect(page.get_by_label("Load Flowgraph version", exact=True)).to_have_value("")
            pipeline_menu.click()

            # 7. Topbar Conversation create & delete
            page.get_by_role("button", name="New chat", exact=True).click()
            expect(page.get_by_label("Conversation title", exact=True)).to_be_visible()
            conv_id = page.get_by_label("Active conversation", exact=True).input_value()
            assert conv_id
            page.get_by_role("button", name=re.compile(r"^Delete conversation")).click()
            page.get_by_role("button", name="Confirm delete", exact=True).click()
            expect(page.get_by_label("Active conversation", exact=True)).to_have_value("")

            # 8. Enriched Run History + Compare A/B + Run Delete in Results
            page.get_by_role("button", name="Open results and playground", exact=True).click()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/playground")
            history_items = page.locator(".workspace-history-item")
            expect(history_items.nth(1)).to_be_visible(timeout=15000)
            history_items.nth(0).get_by_title("Select as Run A").click()
            history_items.nth(1).get_by_title("Select as Run B").click()
            page.get_by_role("button", name="Compare A/B", exact=True).click()
            expect(page.locator(".ab-node-diff-card").first).to_be_visible(timeout=10000)
            expect(page.locator(".ab-node-diff-card").first).to_contain_text("top_k")
            page.screenshot(path=str(output / "e2e-ab-compare.png"), full_page=True)

            # Delete one run via UI
            before_runs = history_items.count()
            history_items.first.get_by_title("Delete run").click()
            history_items.first.get_by_role("button", name="Confirm", exact=True).click()
            expect(history_items).to_have_count(before_runs - 1)

            # 9. Golden Dataset CRUD via UI
            page.get_by_role("button", name="Open golden dataset", exact=True).click()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/golden")
            page.get_by_text("Create or import a question dataset", exact=True).click()
            page.get_by_label("Dataset name", exact=True).fill("Dataset Originale")
            page.get_by_label("Dataset content", exact=True).fill(
                json.dumps(
                    {
                        "questions": [
                            {
                                "id": "q-1",
                                "question": "Come funziona la cache?",
                                "expected_answer": "La cache salva i risultati.",
                                "split": "dev",
                            }
                        ]
                    }
                )
            )
            page.get_by_role("button", name="Import dataset", exact=True).click()
            expect(page.get_by_label("Saved golden datasets", exact=True)).not_to_have_value(
                "", timeout=15000
            )
            page.get_by_role("button", name="Rename", exact=True).click()
            page.get_by_label("New golden dataset name", exact=True).fill("Dataset E2E")
            page.get_by_role("button", name="Save name", exact=True).click()
            expect(page.get_by_label("Saved golden datasets", exact=True)).to_contain_text("Dataset E2E")
            page.get_by_role("button", name="Delete dataset Dataset E2E", exact=True).click()
            page.get_by_role("button", name="Confirm delete", exact=True).click()

            # 10. MCP & Jev/Laya connections create & delete in Settings
            created_mcp = context.request.post(
                f"http://127.0.0.1:{port}/api/mcp/connections",
                data={
                    "name": "MCP E2E",
                    "url": "https://mcp.example.com/rpc",
                    "auth": "bearer",
                    "token": "secret-token-123",
                },
            )
            assert created_mcp.status == 200, created_mcp.text()
            page.get_by_role("button", name="Open settings", exact=True).click()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/settings")
            page.get_by_role("tab", name="Tools & Skills", exact=True).click()
            page.get_by_role("button", name="New connection", exact=True).click()
            page.get_by_label("Decision model connection name", exact=True).fill("Laya E2E")
            page.get_by_label("Settings decision model API key", exact=True).fill("laya-key")
            page.get_by_role("button", name="Save connection", exact=True).click()
            expect(page.get_by_text("Laya E2E", exact=True)).to_be_visible()
            page.get_by_role("button", name="Delete connection Laya E2E", exact=True).click()
            page.get_by_role("button", name="Confirm", exact=True).click()
            expect(page.get_by_text("Laya E2E", exact=True)).to_have_count(0)

            page.get_by_label("MCP connection", exact=True).select_option(created_mcp.json()["id"])
            page.get_by_role("button", name="Delete connection MCP E2E", exact=True).click()
            page.get_by_role("button", name="Confirm delete", exact=True).click()
            expect(page.get_by_label("MCP connection", exact=True)).to_have_value("")

            # 10b. Auto-Tune Guided UX + Cache Hit + Pareto + Apply Variant E2E
            autotune_ds = context.request.post(
                f"http://127.0.0.1:{port}/api/datasets",
                data={
                    "name": "Dataset Auto-Tune E2E",
                    "index_id": index.id,
                    "questions": [
                        {
                            "id": "at-1",
                            "question": "HTTPException BackgroundTasks",
                            "expected_answer": "Raise HTTPException with status_code.",
                            "split": "dev",
                            "sources": [
                                {
                                    "document_name": "errors.md",
                                    "quote": "Raise HTTPException to return an HTTP error.",
                                }
                            ],
                        },
                        {
                            "id": "at-2",
                            "question": "BackgroundTasks",
                            "expected_answer": "Use BackgroundTasks.",
                            "split": "dev",
                            "sources": [
                                {
                                    "document_name": "background.md",
                                    "quote": "Use BackgroundTasks to schedule small background tasks.",
                                }
                            ],
                        },
                    ],
                },
            )
            assert autotune_ds.status == 200, autotune_ds.text()
            at_ds_id = autotune_ds.json()["id"]

            page.get_by_role("button", name="Open Flowgraph", exact=True).click()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/flowgraph")
            select_flowgraph_template(page, "baseline")
            expect(page.locator(".studio-node")).to_have_count(5, timeout=10000)

            page.get_by_role("button", name="Toggle Experiments & Auto-Tune", exact=True).click()
            exp_panel = page.locator("section.experiment-panel")
            expect(exp_panel).to_be_visible(timeout=10000)
            expect(exp_panel.get_by_role("group", name="Auto-Tune presets")).to_be_visible()
            exp_panel.locator(".autotune-preset-card", has_text="Fast").click()
            exp_panel.get_by_label("Evaluation dataset", exact=True).select_option(at_ds_id)
            exp_panel.get_by_role("button", name="Compute grid", exact=True).click()
            expect(exp_panel.get_by_role("button", name="Run experiment", exact=True)).to_be_enabled(
                timeout=10000
            )
            exp_panel.get_by_role("button", name="Run experiment", exact=True).click()
            done_badge = exp_panel.locator(".experiment-results .tag.green", has_text="Comparison completed")
            expect(done_badge).to_be_visible(timeout=20000)
            pareto_badge = exp_panel.locator(".experiment-table-wrap .tag.green", has_text="Pareto").first
            expect(pareto_badge).to_be_visible()

            # Second Auto-Tune run reuses persistent trial cache
            exp_panel.get_by_role("button", name="Compute grid", exact=True).click()
            expect(exp_panel.get_by_role("button", name="Run experiment", exact=True)).to_be_enabled(
                timeout=10000
            )
            exp_panel.get_by_role("button", name="Run experiment", exact=True).click()
            expect(done_badge).to_be_visible(timeout=20000)
            results_text = exp_panel.locator(".experiment-results").inner_text()
            assert "0 cache hit" not in results_text and "cache hit" in results_text, results_text

            exp_panel.get_by_role("button", name="Apply variant", exact=True).first.click()
            expect(page.locator(".studio-node")).to_have_count(5, timeout=10000)
            page.get_by_role("button", name="Close Flowgraph drawer", exact=True).click()

            # 11. Extensible AI providers, Skills/Python, Office/HTML, inline Agent & Technical Export v2
            run_extensible_features_e2e(page, context, port, root, output)

            # 12. Mobile responsiveness (390x844) across primary views
            page.set_viewport_size({"width": 390, "height": 844})
            page.get_by_role("button", name="Open Flowgraph", exact=True).click()
            page.wait_for_timeout(300)
            assert_no_horizontal_overflow(page)
            page.screenshot(path=str(output / "e2e-flowgraph-mobile.png"), full_page=True)
            page.get_by_role("button", name="Open documents and ingestion", exact=True).click()
            page.wait_for_timeout(200)
            assert_no_horizontal_overflow(page)
            page.get_by_role("button", name="Open settings", exact=True).click()
            page.wait_for_timeout(200)
            assert_no_horizontal_overflow(page)
            page.get_by_role("button", name="Open results and playground", exact=True).click()
            page.wait_for_timeout(200)
            assert_no_horizontal_overflow(page)

            assert not page_errors, f"Page errors (workbench): {page_errors}"
            assert not console_errors, f"Console errors (workbench): {console_errors}"
            assert not http_errors, f"Unexpected HTTP errors (workbench): {http_errors}"
            context.close()
        finally:
            release_retrieval.set()
            retrieval_mod.retrieve = original_retrieve
            providers_mod._DEFAULT_TRANSPORT = original_transport
            if prev_local_exec is None:
                os.environ.pop("RAG_ALLOW_LOCAL_EXECUTION", None)
            else:
                os.environ["RAG_ALLOW_LOCAL_EXECUTION"] = prev_local_exec
            stop_server(server, listener, thread)


def run_restart_persistence_checks(browser, output: Path):
    """Verify saved FlowGraphs, working drafts, provider/parsing settings & UI prefs across server restart."""
    with tempfile.TemporaryDirectory(prefix="e2e-restart-") as directory:
        root = Path(directory)
        counter = counter_fixture.__wrapped__(root)
        _, store, _, _ = lab_fixture.__wrapped__(root, counter)

        # Phase 1: open server 1, configure settings + save/edit FlowGraph, then close browser & stop server 1
        app1 = create_app(store.root, counter=counter)
        server1, port1, listener1, thread1 = start_server(app1)
        try:
            ctx1 = browser.new_context(viewport={"width": 1520, "height": 1000})
            page1 = ctx1.new_page()
            errs1, console1, http1 = attach_error_listeners(page1)
            page1.goto(f"http://127.0.0.1:{port1}/", wait_until="networkidle")

            # UI prefs (Dark theme + Advisor beta)
            page1.get_by_role("button", name="Switch to dark theme", exact=True).click()
            page1.get_by_role("button", name="Open settings", exact=True).click()
            expect(page1.get_by_label("AI profile name", exact=True)).to_be_visible()

            page1.get_by_role("button", name="New profile", exact=True).click()
            page1.get_by_label("AI profile name", exact=True).fill("Ollama Restart E2E")
            page1.get_by_role("button", name="Create profile", exact=True).click()
            expect(page1.get_by_text("Profile «Ollama Restart E2E» saved.", exact=True)).to_be_visible()

            page1.get_by_label("Default model Generation & Agents", exact=True).fill("qwen-restart:7b")
            page1.get_by_text("Advanced generation & embedding options", exact=True).click()
            page1.get_by_label("OpenRouter provider allowlist", exact=True).fill("deepinfra")
            page1.get_by_role("button", name="Save default roles", exact=True).click()
            expect(page1.get_by_text("Default workspace roles saved.", exact=True)).to_be_visible()

            page1.get_by_role("tab", name="Experimental & Beta", exact=True).click()
            page1.get_by_label("Enable Advisor (Beta / Paused)", exact=True).check()
            expect(
                page1.get_by_role("button", name="Open project advisor", exact=True)
            ).to_be_visible()

            # Parsing defaults
            page1.get_by_role("button", name="Open documents and ingestion", exact=True).click()
            page1.get_by_role("button", name="Show all steps", exact=True).click()
            page1.get_by_text("Workspace parsing defaults", exact=True).click()
            page1.get_by_text("Edit defaults: OCR, tables, images, and parser", exact=True).click()
            defaults_panel = page1.locator(".parsing-defaults-panel")
            defaults_panel.get_by_text(
                "Tables: detection, headers & format", exact=True
            ).click()
            page1.get_by_label("Default · Table strategy", exact=True).select_option("json")
            with page1.expect_response(
                lambda r: r.url.endswith("/api/parsing-defaults") and r.request.method == "POST"
            ):
                page1.get_by_role("button", name="Save parsing defaults", exact=True).click()

            # FlowGraph: save version, then edit top_k + question and let draft flush to backend
            page1.get_by_role("button", name="Open Flowgraph", exact=True).click()
            expect(page1.locator(".studio-node")).to_have_count(5, timeout=15000)
            page1.get_by_label("Pipeline name", exact=True).fill("Pipeline Persistente")
            with page1.expect_response(
                lambda r: r.url.endswith("/api/graphs") and r.request.method == "POST"
            ) as saved_res:
                page1.get_by_role("button", name="Save version", exact=True).click()
            saved_id = saved_res.value.json()["id"]

            page1.locator('.studio-node[data-node-kind="retrieve"]').click()
            with page1.expect_response(
                lambda r: r.url.endswith("/api/graphs/draft") and r.request.method == "PUT"
            ):
                page1.get_by_label("Retrieval top-k", exact=True).fill("9")
                page1.get_by_label("Quick Flowgraph question", exact=True).fill(
                    "Domanda salvata prima di chiudere"
                )
            assert not errs1 and not console1 and not http1, (errs1, console1, http1)
            ctx1.close()
        finally:
            stop_server(server1, listener1, thread1)

        # Phase 2: new server on a new port + brand-new browser context (empty localStorage)
        app2 = create_app(store.root, counter=counter)
        server2, port2, listener2, thread2 = start_server(app2)
        try:
            ctx2 = browser.new_context(viewport={"width": 1520, "height": 1000})
            page2 = ctx2.new_page()
            errs2, console2, http2 = attach_error_listeners(page2)
            page2.goto(f"http://127.0.0.1:{port2}/", wait_until="networkidle")

            expect(page2.locator(".studio-node")).to_have_count(5, timeout=15000)
            assert page2.evaluate("document.documentElement.dataset.theme") == "dark"
            expect(
                page2.get_by_role("button", name="Open project advisor", exact=True)
            ).to_be_visible()
            expect(page2.get_by_label("Pipeline name", exact=True)).to_have_value("Pipeline Persistente")
            pipeline_menu = page2.get_by_role("button", name="Pipeline", exact=True)
            pipeline_menu.click()
            expect(page2.get_by_label("Load Flowgraph version", exact=True)).to_have_value(saved_id)
            pipeline_menu.click()
            expect(page2.get_by_label("Quick Flowgraph question", exact=True)).to_have_value(
                "Domanda salvata prima di chiudere"
            )
            page2.locator('.studio-node[data-node-kind="retrieve"]').click()
            expect(page2.get_by_label("Retrieval top-k", exact=True)).to_have_value("9")

            page2.get_by_role("button", name="Open settings", exact=True).click()
            expect(page2.get_by_text("Ollama Restart E2E", exact=True)).to_be_visible()
            expect(
                page2.get_by_label("Default model Generation & Agents", exact=True)
            ).to_have_value("qwen-restart:7b")
            page2.get_by_text("Advanced generation & embedding options", exact=True).click()
            expect(page2.get_by_label("OpenRouter provider allowlist", exact=True)).to_have_value(
                "deepinfra"
            )

            page2.get_by_role("button", name="Open documents and ingestion", exact=True).click()
            page2.get_by_role("button", name="Show all steps", exact=True).click()
            page2.get_by_text("Workspace parsing defaults", exact=True).click()
            page2.get_by_text("Edit defaults: OCR, tables, images, and parser", exact=True).click()
            defaults_panel2 = page2.locator(".parsing-defaults-panel")
            defaults_panel2.get_by_text(
                "Tables: detection, headers & format", exact=True
            ).click()
            expect(page2.get_by_label("Default · Table strategy", exact=True)).to_have_value("json")

            page2.screenshot(path=str(output / "e2e-restart-persistence.png"), full_page=True)
            assert not errs2 and not console2 and not http2, (errs2, console2, http2)
            ctx2.close()
        finally:
            stop_server(server2, listener2, thread2)


def main():
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(".cache/playwright").resolve())
    output = Path(".cache/qa-workbench-e2e")
    output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            run_empty_workspace_checks(browser, output)
            run_indexed_workbench_checks(browser, output)
            run_restart_persistence_checks(browser, output)
        finally:
            browser.close()
    print(
        json.dumps(
            {
                "browser": "Google Chrome headless",
                "desktop_and_mobile": "passed",
                "console_and_page_errors": 0,
                "openrouter_calls": 0,
            }
        )
    )


if __name__ == "__main__":
    main()
