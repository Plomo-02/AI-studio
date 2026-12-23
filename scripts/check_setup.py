"""QA su workspace singolo. --remote abilita parsing e embedding OpenRouter reali."""

import argparse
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
from tokenizers import Tokenizer, models, pre_tokenizers

sys.path.insert(0, str(Path("tests").resolve()))
from test_pdf_pipeline import example_pdf  # noqa: E402

from raglab.api import create_app  # noqa: E402
from raglab.chunking import TokenCounter  # noqa: E402


def _start_temp_server():
    tmp_dir = tempfile.TemporaryDirectory()
    tmp_path = Path(tmp_dir.name)
    tokenizer = Tokenizer(models.WordLevel({"[UNK]": 0}, unk_token="[UNK]"))
    tokenizer.pre_tokenizer = pre_tokenizers.Whitespace()
    tok_path = tmp_path / "test-tokenizer.json"
    tokenizer.save(str(tok_path))
    app = create_app(tmp_path / "ws", counter=TokenCounter(tok_path))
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
    return f"http://127.0.0.1:{port}", server, listener, thread, tmp_dir


def main():
    options = argparse.ArgumentParser()
    options.add_argument("--remote", action="store_true")
    options.add_argument("--url", help="Base URL di un server AI Studio già avviato")
    args = options.parse_args()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(".cache/playwright").resolve())
    output = Path(".cache/qa")
    output.mkdir(parents=True, exist_ok=True)
    errors, audit = [], {}
    started = None if args.url else _start_temp_server()
    base_url = (args.url or started[0]).rstrip("/")
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            context = browser.new_context(viewport={"width": 1600, "height": 1100})
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(base_url, wait_until="networkidle")
            try:
                page.get_by_role("button", name="Open settings", exact=True).click()
                expect(page.get_by_label("AI profile name", exact=True)).to_be_visible()
                expect(page.get_by_role("button", name="Save default roles", exact=True)).to_be_visible()
                with page.expect_response(
                    lambda r: r.url.endswith("/api/providers/roles") and r.request.method == "PUT"
                ) as pending:
                    page.get_by_role("button", name="Save default roles", exact=True).click()
                assert pending.value.status == 200, pending.value.text()

                page.get_by_role("button", name="Open documents and ingestion", exact=True).click()
                page.get_by_role("button", name="Show all steps", exact=True).click()
                page.get_by_label("Fast auto-indexing", exact=True).uncheck()
                page.get_by_label("Upload documents", exact=True).set_input_files(
                    [
                        {
                            "name": "tabella-figure-scansione.pdf",
                            "mimeType": "application/pdf",
                            "buffer": example_pdf(),
                        },
                        {
                            "name": "personale.md",
                            "mimeType": "text/markdown",
                            "buffer": b"# Progetto personale\nIl nome del progetto e' ORIONE2048.",
                        },
                    ]
                )
                expect(
                    page.get_by_role("button", name="Compute plan · no inference", exact=True)
                ).to_be_visible(timeout=15000)
                parse_card = page.locator(
                    "section.setup-card", has_text="Document extraction & structure"
                )
                parse_card.get_by_text(
                    "Tables: detection, headers & format", exact=True
                ).click()
                parse_card.get_by_text("Images, charts & diagrams", exact=True).click()
                page.get_by_label("Page OCR", exact=True).select_option("off")
                page.get_by_label("Image strategy", exact=True).select_option("skip")
                page.get_by_label("Table detection", exact=True).select_option("lines")
                for mode in ["markdown", "key_value", "json", "html", "dual", "plain", "header_rows"]:
                    page.get_by_label("Table strategy", exact=True).select_option(mode)

                def plan_and_parse():
                    with page.expect_response(lambda r: r.url.endswith("/plan"), timeout=60000) as pending:
                        page.get_by_role(
                            "button", name="Compute plan · no inference", exact=True
                        ).click()
                    assert pending.value.status == 200, pending.value.text()
                    planned = pending.value.json()
                    with page.expect_response(
                        lambda r: "/parse" in r.url and r.request.method == "POST", timeout=240000
                    ) as result:
                        page.get_by_role("button", name=re.compile("^Run parsing")).click()
                    assert result.value.status in (200, 202), result.value.text()
                    expect(page.get_by_label("Preview document", exact=True)).to_be_visible(
                        timeout=30000
                    )
                    return planned

                free_plan = plan_and_parse()
                assert free_plan["max_api_calls"] == 0 and free_plan["files"][0]["tables"] == 1
                page.get_by_label("Extracted element", exact=True).select_option(index=1)
                expect(page.locator(".setup-preview > pre")).to_contain_text("Prodotto: Alpha")
                expect(page.locator(".setup-preview")).to_contain_text("nessun elemento indicizzabile")
                page.get_by_label("Uploaded document chunking", exact=True).select_option("recursive")
                with page.expect_response(
                    lambda r: "/index" in r.url and r.request.method == "POST", timeout=120000
                ) as pending:
                    page.get_by_role("button", name=re.compile("^Build & activate index")).click()
                assert pending.value.status in (200, 202), pending.value.text()
                expect(page.get_by_text(re.compile("^(?:Active index:|Indice attivo:)"))).to_be_visible(
                    timeout=30000
                )
                audit["local_index"] = context.request.get(f"{base_url}/api/status").json()["index"]
                page.get_by_role("button", name="Open documents and ingestion", exact=True).click()
                expect(page.locator(".document-grid")).to_contain_text("PDF")
                page.get_by_role("button", name="Open results and playground", exact=True).click()
                page.get_by_role("button", name="Retrieval only", exact=True).click()
                page.locator("#question").fill("ORIONE2048")
                with page.expect_response(lambda r: r.url.endswith("/api/query")) as pending:
                    page.get_by_role("button", name=re.compile("^Run query")).click()
                assert pending.value.status == 200, pending.value.text()
                assert "ORIONE2048" in pending.value.json()["retrieved"][0]["chunk"]["text"]
                page.get_by_role("button", name="Open settings", exact=True).click()
                expect(page.get_by_label("AI profile name", exact=True)).to_be_visible()
                if args.remote:
                    openrouter_key = os.getenv("OPENROUTER_API_KEY", "").strip()
                    assert openrouter_key, "OPENROUTER_API_KEY richiesta con --remote"
                    key_res = context.request.patch(
                        f"{base_url}/api/providers/openrouter",
                        data={"api_key": openrouter_key},
                    )
                    assert key_res.status == 200, key_res.text()
                    roles_res = context.request.put(
                        f"{base_url}/api/providers/roles",
                        data={
                            "vision_provider_id": "openrouter",
                            "vision_model": "google/gemini-2.5-flash-lite",
                            "embedding_provider_id": "openrouter",
                            "embedding_model": "google/gemini-embedding-2",
                        },
                    )
                    assert roles_res.status == 200, roles_res.text()
                    settings_res = context.request.put(
                        f"{base_url}/api/providers/settings",
                        data={
                            "embedding_dimensions": 3072,
                            "embedding_multimodal_mode": "joint",
                            "embedding_query_template": "{}",
                        },
                    )
                    assert settings_res.status == 200, settings_res.text()
                    page.get_by_role("button", name="Open documents and ingestion", exact=True).click()
                    page.get_by_label("Document imports", exact=True).select_option(index=1)
                    expect(page.get_by_label("PDF Parser", exact=True)).to_be_visible()
                    page.get_by_label("Page OCR", exact=True).select_option("auto")
                    page.get_by_label("Image strategy", exact=True).select_option("description")
                    page.get_by_label("Parsing & vision model", exact=True).fill(
                        "google/gemini-2.5-flash-lite"
                    )
                    paid_plan = plan_and_parse()
                    assert paid_plan["max_api_calls"] == 2
                    job_id = page.get_by_label("Document imports", exact=True).input_value()
                    job = context.request.get(f"{base_url}/api/imports/{job_id}").json()
                    assert any(
                        u["metadata"].get("evidence_type") == "model_description"
                        for d in job["documents"]
                        for u in d["units"]
                    )
                    assert any(
                        p["method"] == "ocr"
                        for d in job["documents"]
                        for p in d["parse_report"].get("pages", [])
                    )
                    audit["parsing"] = job["pipeline"]
                    response = context.request.post(
                        f"{base_url}/api/imports/{job_id}/index",
                        data={"chunking": {"strategy": "tokens"}},
                    )
                    assert response.status == 200, response.text()
                    response = context.request.post(
                        f"{base_url}/api/semantic-index", data={}, timeout=180000
                    )
                    assert response.status == 200, response.text()
                    response = context.request.post(
                        f"{base_url}/api/query",
                        data={
                            "question": "Quali prodotti e prezzi sono elencati nella tabella?",
                            "mode": "dense",
                            "generate": False,
                        },
                        timeout=180000,
                    )
                    assert response.status == 200, response.text()
                    result = response.json()
                    assert result["status"] == "retrieval_only" and result["retrieved"], result
                    audit["multimodal_query"] = {
                        "run_id": result["run_id"],
                        "pipeline": result["pipeline"],
                        "retrieved": len(result["retrieved"]),
                    }
                    page.reload(wait_until="networkidle")
                    page.get_by_role("button", name="Open settings", exact=True).click()
                    expect(page.get_by_label("Default model Embedding", exact=True)).to_have_value(
                        "google/gemini-embedding-2"
                    )
                page.get_by_role("button", name="Open Flowgraph", exact=True).click()
                page.get_by_role("button", name="Pipeline", exact=True).click()
                page.get_by_label("Flowgraph templates", exact=True).select_option("conversational")
                expect(page.locator('[data-node-kind="rewrite"]')).to_be_visible()
                page.get_by_label("Quick Flowgraph question", exact=True).fill("Bozza locale del workspace")
                page.wait_for_function(
                    "Object.keys(localStorage).some(k => k.startsWith('ragstudio.query-graph.v1') "
                    "&& localStorage.getItem(k).includes('Bozza locale del workspace'))"
                )
                page.reload(wait_until="networkidle")
                page.get_by_role("button", name="Open Flowgraph", exact=True).click()
                expect(page.get_by_label("Quick Flowgraph question", exact=True)).to_have_value(
                    "Bozza locale del workspace"
                )
                page.get_by_role("button", name="Open settings", exact=True).click()
                page.screenshot(path=str(output / "setup-desktop.png"), full_page=True)
                page.set_viewport_size({"width": 390, "height": 844})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.screenshot(path=str(output / "setup-mobile.png"), full_page=True)
                assert not errors, errors
            finally:
                (output / ("setup-remote-audit.json" if args.remote else "setup-audit.json")).write_text(
                    json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8"
                )
                page.screenshot(path=str(output / "setup-last-state.png"), full_page=True)
                browser.close()
    finally:
        if started is not None:
            _, server, listener, thread, tmp_dir = started
            server.should_exit = True
            thread.join(timeout=3)
            listener.close()
            tmp_dir.cleanup()
    print(json.dumps({"browser_errors": errors, "remote": args.remote, "audit": audit}))


if __name__ == "__main__":
    main()
