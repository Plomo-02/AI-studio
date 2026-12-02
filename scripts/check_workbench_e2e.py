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

import uvicorn
from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from conftest import counter as counter_fixture  # noqa: E402
from conftest import lab as lab_fixture  # noqa: E402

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
            expect(page.get_by_label("Avvio rapido workspace")).to_be_visible(timeout=15000)

            # Conoscenza empty state (must NOT fall through to Playground)
            page.get_by_role("button", name="Apri conoscenza GraphRAG", exact=True).click()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/knowledge")
            expect(page.get_by_label("Conoscenza GraphRAG vuota")).to_be_visible()
            expect(page.get_by_text("Nessun indice disponibile per GraphRAG", exact=True)).to_be_visible()

            # Consulente hidden by default, toggleable via Impostazioni Beta switch
            expect(page.get_by_role("button", name="Apri consulente di progetto", exact=True)).to_have_count(
                0
            )
            page.get_by_role("button", name="Apri impostazioni", exact=True).click()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/settings")
            page.get_by_role("tab", name="Account & Beta", exact=True).click()
            beta_toggle = page.get_by_label("Abilita Consulente (Beta / In pausa)", exact=True)
            beta_toggle.check()
            expect(page.get_by_role("button", name="Apri consulente di progetto", exact=True)).to_be_visible()
            beta_toggle.uncheck()
            expect(page.get_by_role("button", name="Apri consulente di progetto", exact=True)).to_have_count(
                0
            )

            # Flowgraph draft mode: clickable multi-error validation + Technical Export (copy & blocked print)
            page.get_by_role("button", name="Apri Flowgraph", exact=True).click()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/flowgraph")
            page.locator(".studio-palette").get_by_role(
                "button", name="Aggiungi Retrieval", exact=True
            ).click()
            page.get_by_role("button", name="Dati e composizione 6", exact=True).click()
            page.locator(".studio-palette").get_by_role(
                "button", name="Aggiungi Risposta", exact=True
            ).click()
            expect(page.locator(".studio-node")).to_have_count(2)

            page.get_by_role("tab", name="Validazione").click()
            validation_items = page.locator(".studio-validation-item.clickable")
            expect(validation_items.first).to_be_visible(timeout=15000)
            assert validation_items.count() >= 1
            validation_items.first.click()
            expect(page.locator("aside.studio-inspector")).to_be_visible()

            # Templates load in draft mode even without any index in workspace
            page.get_by_label("Template Flowgraph", exact=True).select_option("baseline")
            expect(page.locator(".studio-node")).to_have_count(5, timeout=15000)
            expect(page.get_by_text("Bozza valida", exact=True)).to_be_visible(timeout=15000)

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
            expect(page.get_by_text("Bozza valida", exact=True)).to_be_visible(timeout=15000)

            # Draft Technical Export: no index required, Copy Markdown & blocked print safe
            page.get_by_role("button", name="Scheda tecnica", exact=True).click()
            dialog = page.locator("dialog.technical-dialog")
            expect(dialog).to_be_visible(timeout=15000)
            expect(dialog.locator("pre")).to_contain_text("# ")
            dialog.get_by_role("button", name="Copia Markdown", exact=True).click()
            expect(dialog.get_by_role("button", name="Copiato", exact=True)).to_be_visible()

            page.evaluate("window.open = () => null")
            dialog.get_by_role("button", name="Stampa / Salva PDF", exact=True).click()
            expect(dialog.get_by_role("alert")).to_contain_text("bloccato")
            dialog.get_by_role("button", name="Chiudi scheda tecnica", exact=True).click()
            expect(dialog).to_be_hidden()

            page.screenshot(path=str(output / "e2e-empty-draft.png"), full_page=True)
            assert not page_errors, f"Page errors (empty): {page_errors}"
            assert not console_errors, f"Console errors (empty): {console_errors}"
            assert not http_errors, f"Unexpected HTTP errors (empty): {http_errors}"
            context.close()
        finally:
            stop_server(server, listener, thread)


def run_indexed_workbench_checks(browser, output: Path):
    with tempfile.TemporaryDirectory(prefix="e2e-workbench-") as directory:
        root = Path(directory)
        counter = counter_fixture.__wrapped__(root)
        index, store, _, _ = lab_fixture.__wrapped__(root, counter)
        app = create_app(store.root, counter=counter)
        server, port, listener, thread = start_server(app)
        original_retrieve = retrieval_mod.retrieve

        def slow_retrieve_on_marker(*args, **kwargs):
            query_text = kwargs.get("query") if "query" in kwargs else (args[2] if len(args) > 2 else "")
            if isinstance(query_text, str) and "SLOW_RECONNECT_TEST" in query_text:
                time.sleep(2.5)
            return original_retrieve(*args, **kwargs)

        retrieval_mod.retrieve = slow_retrieve_on_marker
        try:
            context = browser.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
            page = context.new_page()
            page_errors, console_errors, http_errors = attach_error_listeners(page)

            page.goto(f"http://127.0.0.1:{port}", wait_until="networkidle")
            expect(page.locator(".studio-node")).to_have_count(5, timeout=15000)

            # 1. URL hash sync + browser back/forward + Avatar menu + Stepper Documents & SearchablePicker
            page.get_by_role("button", name="Apri documenti e ingestion", exact=True).click()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/documents")
            page.get_by_role("tab", name="3 Chunking & Contesto").click()
            page.get_by_label("Cerca strategia di chunking", exact=True).fill("parent")
            expect(page.get_by_role("radio", name=re.compile("Parent–child"))).to_be_visible()
            page.get_by_label("Cerca strategia di chunking", exact=True).fill("")
            page.get_by_role("button", name="Apri impostazioni", exact=True).click()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/settings")
            expect(page.get_by_role("tab", name="Provider AI & Modelli", exact=True)).to_be_visible()
            expect(page.get_by_role("tab", name="Strumenti & Skill", exact=True)).to_be_visible()
            expect(page.get_by_role("tab", name="Account & Beta", exact=True)).to_be_visible()
            page.go_back()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/documents")
            page.get_by_role("button", name="Menu account", exact=True).click()
            expect(page.get_by_role("dialog", name="Profilo utente")).to_be_visible()
            page.get_by_role("button", name="Apri Flowgraph", exact=True).click()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/flowgraph")

            # 2. Flowgraph shortcuts must NOT fire when another view is active
            page.locator('[data-node-kind="retrieve"]').click()
            expect(page.locator("aside.studio-inspector")).to_be_visible()
            page.get_by_role("button", name="Apri impostazioni", exact=True).click()
            page.locator("body").press("Backspace")
            page.locator("body").press("Delete")
            page.get_by_role("button", name="Apri Flowgraph", exact=True).click()
            expect(page.locator(".studio-node")).to_have_count(5)

            # 3. Drag-and-drop onto canvas WITHOUT fitView zoom reset + auto-splicing on pass-through node
            page.get_by_role("button", name="Zoom In", exact=True).click()
            page.get_by_role("button", name="Zoom In", exact=True).click()
            transform_before = page.locator(".react-flow__viewport").evaluate("el => el.style.transform")

            page.get_by_role("button", name="Selezione dei risultati 2", exact=True).click()
            mmr_btn = page.locator(".studio-palette").get_by_role("button", name="Aggiungi MMR", exact=True)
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

            # Remove the dragged mmr node and load Ibrida + MMR template to test connected auto-splice
            page.locator('[data-node-kind="mmr"]').click()
            page.get_by_role("button", name="Rimuovi nodo", exact=True).click()
            expect(page.locator(".studio-node")).to_have_count(5)

            page.get_by_label("Template Flowgraph", exact=True).select_option("diverse")
            expect(page.locator('[data-node-kind="mmr"]')).to_be_visible()
            initial_count = page.locator(".studio-node").count()
            page.locator('[data-node-kind="mmr"]').click()
            page.get_by_role("button", name="Rimuovi nodo", exact=True).click()
            expect(page.locator(".studio-node")).to_have_count(initial_count - 1)
            expect(page.locator('[data-node-kind="mmr"]')).to_have_count(0)
            page.get_by_role("tab", name="Validazione").click()
            expect(page.get_by_text("Collegamenti validi", exact=True)).to_be_visible(timeout=15000)

            # 4. Live execution auto-reconnect across reload (anti-409) & cancel -> cancelled
            page.get_by_label("Template Flowgraph", exact=True).select_option("baseline")
            expect(page.locator(".studio-node")).to_have_count(5)
            page.get_by_role("tab", name="Esegui & Risultato").click()
            page.get_by_label("Genera risposta del Flowgraph", exact=True).uncheck()
            page.get_by_label("Domanda del Flowgraph", exact=True).fill("SLOW_RECONNECT_TEST")
            page.get_by_role("button", name="Esegui Flowgraph", exact=True).click()
            cancel_btn = page.get_by_role("button", name="Interrompi", exact=True)
            expect(cancel_btn).to_be_visible(timeout=10000)
            page.reload(wait_until="domcontentloaded")
            expect(page.locator(".studio-node")).to_have_count(5, timeout=15000)
            expect(page.get_by_text("Riconnesso all’esecuzione attiva.", exact=True)).to_be_visible(
                timeout=10000
            )
            expect(cancel_btn).to_be_visible(timeout=5000)
            cancel_btn.click()
            expect(page.get_by_text("cancelled", exact=False)).to_be_visible(timeout=15000)
            page.get_by_role("tab", name="Esegui & Risultato").click()
            expect(page.get_by_role("button", name="Esegui Flowgraph", exact=True)).to_be_enabled(
                timeout=15000
            )
            assert page.locator(".studio-alert.error").count() == 0

            # 5. Execute two real local BM25 runs with different top_k for Enriched History + Confronto A/B
            page.get_by_label("Template Flowgraph", exact=True).select_option("baseline")
            expect(page.locator(".studio-node")).to_have_count(5)
            page.get_by_label("Genera risposta del Flowgraph", exact=True).uncheck()
            page.get_by_label("Domanda del Flowgraph", exact=True).fill("How do BackgroundTasks work?")

            page.locator('[data-node-kind="retrieve"]').click()
            page.get_by_label("Top-k retrieval", exact=True).fill("3")
            with page.expect_response(
                lambda r: r.url.endswith("/api/executions") and r.request.method == "POST"
            ) as p1:
                page.get_by_role("button", name="Esegui Flowgraph", exact=True).click()
            assert p1.value.status == 200
            expect(page.locator(".studio-run-result")).to_be_visible(timeout=15000)
            expect(page.get_by_role("button", name="Esegui Flowgraph", exact=True)).to_be_enabled(
                timeout=15000
            )

            page.get_by_label("Top-k retrieval", exact=True).fill("6")
            expect(page.get_by_role("button", name="Esegui Flowgraph", exact=True)).to_be_enabled(
                timeout=15000
            )
            with page.expect_response(
                lambda r: r.url.endswith("/api/executions") and r.request.method == "POST"
            ) as p2:
                page.get_by_role("button", name="Esegui Flowgraph", exact=True).click()
            assert p2.value.status == 200
            expect(page.get_by_role("button", name="Esegui Flowgraph", exact=True)).to_be_enabled(
                timeout=15000
            )
            expect(page.get_by_text("Bozza modificata rispetto alla run", exact=True)).to_have_count(0)

            # Check persistent run overlay badge when editing parameter after run
            page.get_by_label("Top-k retrieval", exact=True).fill("8")
            expect(page.get_by_text("Bozza modificata rispetto alla run", exact=True).first).to_be_visible(
                timeout=10000
            )

            # 6. Flowgraph version CRUD (save -> rename -> delete)
            page.get_by_label("Nome pipeline", exact=True).fill("Pipeline E2E v1")
            with page.expect_response(lambda r: r.url.endswith("/api/graphs") and r.request.method == "POST"):
                page.get_by_role("button", name="Salva versione", exact=True).click()
            page.get_by_role("button", name="Rinomina versione Flowgraph", exact=True).click()
            page.get_by_label("Nuovo nome versione Flowgraph", exact=True).fill("Pipeline E2E Rinominata")
            page.get_by_role("button", name="Salva nome", exact=True).click()
            expect(page.get_by_label("Carica versione Flowgraph", exact=True)).to_contain_text(
                "Pipeline E2E Rinominata"
            )
            page.get_by_role("button", name="Elimina versione Flowgraph", exact=True).click()
            page.get_by_role("group", name="Conferma eliminazione versione Flowgraph").get_by_role(
                "button", name="Conferma", exact=True
            ).click()
            expect(page.get_by_label("Carica versione Flowgraph", exact=True)).to_have_value("")

            # 7. Topbar Conversation create & delete
            page.get_by_role("button", name="Nuova chat", exact=True).click()
            expect(page.get_by_label("Nome conversazione", exact=True)).to_be_visible()
            conv_id = page.get_by_label("Conversazione attiva", exact=True).input_value()
            assert conv_id
            page.get_by_role("button", name=re.compile(r"^Elimina conversazione")).click()
            page.get_by_role("button", name="Conferma eliminazione", exact=True).click()
            expect(page.get_by_label("Conversazione attiva", exact=True)).to_have_value("")

            # 8. Enriched Run History + Confronto A/B + Run Delete in Risultati
            page.get_by_role("button", name="Apri risultati e test", exact=True).click()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/playground")
            history_items = page.locator(".workspace-history-item")
            expect(history_items.nth(1)).to_be_visible(timeout=15000)
            history_items.nth(0).get_by_title("Seleziona come Run A").click()
            history_items.nth(1).get_by_title("Seleziona come Run B").click()
            page.get_by_role("button", name="Confronta A/B", exact=True).click()
            expect(page.locator(".ab-node-diff-card").first).to_be_visible(timeout=10000)
            expect(page.locator(".ab-node-diff-card").first).to_contain_text("top_k")
            page.screenshot(path=str(output / "e2e-ab-compare.png"), full_page=True)

            # Delete one run via UI
            before_runs = history_items.count()
            history_items.first.get_by_title("Elimina run").click()
            history_items.first.get_by_role("button", name="Conferma", exact=True).click()
            expect(history_items).to_have_count(before_runs - 1)

            # 9. Golden Dataset CRUD via UI
            page.get_by_role("button", name="Apri golden dataset", exact=True).click()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/golden")
            page.get_by_text("Crea o importa un dataset di domande", exact=True).click()
            page.get_by_label("Nome dataset", exact=True).fill("Dataset Originale")
            page.get_by_label("Contenuto dataset", exact=True).fill(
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
            page.get_by_role("button", name="Importa dataset", exact=True).click()
            expect(page.get_by_label("Golden dataset salvati", exact=True)).not_to_have_value(
                "", timeout=15000
            )
            page.get_by_role("button", name="Rinomina", exact=True).click()
            page.get_by_label("Nuovo nome golden dataset", exact=True).fill("Dataset E2E")
            page.get_by_role("button", name="Salva nome", exact=True).click()
            expect(page.get_by_label("Golden dataset salvati", exact=True)).to_contain_text("Dataset E2E")
            page.get_by_role("button", name="Elimina dataset Dataset E2E", exact=True).click()
            page.get_by_role("button", name="Conferma eliminazione", exact=True).click()

            # 10. MCP & Jev/Laya connections create & delete in Impostazioni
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
            page.get_by_role("button", name="Apri impostazioni", exact=True).click()
            expect(page).to_have_url(f"http://127.0.0.1:{port}/#/settings")
            page.get_by_role("tab", name="Strumenti & Skill", exact=True).click()
            page.get_by_role("button", name="Nuova connessione", exact=True).click()
            page.get_by_label("Nome connessione decision model", exact=True).fill("Laya E2E")
            page.get_by_label("Chiave API decision model impostazioni", exact=True).fill("laya-key")
            page.get_by_role("button", name="Salva connessione", exact=True).click()
            expect(page.get_by_text("Laya E2E", exact=True)).to_be_visible()
            page.get_by_role("button", name="Elimina connessione Laya E2E", exact=True).click()
            page.get_by_role("button", name="Conferma", exact=True).click()
            expect(page.get_by_text("Laya E2E", exact=True)).to_have_count(0)

            page.get_by_label("Connessione MCP", exact=True).select_option(created_mcp.json()["id"])
            page.get_by_role("button", name="Elimina connessione MCP E2E", exact=True).click()
            page.get_by_role("button", name="Conferma eliminazione", exact=True).click()
            expect(page.get_by_label("Connessione MCP", exact=True)).to_have_value("")

            # 11. Mobile responsiveness (390x844)
            page.set_viewport_size({"width": 390, "height": 844})
            page.get_by_role("button", name="Apri Flowgraph", exact=True).click()
            page.wait_for_timeout(300)
            assert_no_horizontal_overflow(page)
            page.screenshot(path=str(output / "e2e-flowgraph-mobile.png"), full_page=True)
            page.get_by_role("button", name="Apri risultati e test", exact=True).click()
            page.wait_for_timeout(200)
            assert_no_horizontal_overflow(page)

            assert not page_errors, f"Page errors (workbench): {page_errors}"
            assert not console_errors, f"Console errors (workbench): {console_errors}"
            assert not http_errors, f"Unexpected HTTP errors (workbench): {http_errors}"
            context.close()
        finally:
            retrieval_mod.retrieve = original_retrieve
            stop_server(server, listener, thread)


def main():
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(".cache/playwright").resolve())
    output = Path(".cache/qa-workbench-e2e")
    output.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        try:
            run_empty_workspace_checks(browser, output)
            run_indexed_workbench_checks(browser, output)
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
