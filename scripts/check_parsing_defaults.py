"""Verifica predefiniti del workspace, persistenza e override dal browser isolato. Nessuna inferenza."""

import argparse
import io
import json
import os
import socket
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from PIL import Image
from playwright.sync_api import expect, sync_playwright
from tokenizers import Tokenizer, models, pre_tokenizers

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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", help="Base URL di un server AI Studio già avviato")
    args = parser.parse_args()

    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(".cache/playwright").resolve())
    output = Path(".cache/qa")
    output.mkdir(parents=True, exist_ok=True)
    errors = []
    started = None if args.url else _start_temp_server()
    base_url = (args.url or started[0]).rstrip("/")
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            context = browser.new_context(viewport={"width": 1600, "height": 1100})
            page = context.new_page()
            page.on("pageerror", lambda error: errors.append(str(error)))
            original = None
            try:
                page.goto(base_url, wait_until="networkidle")
                page.get_by_role("button", name="Open documents and ingestion", exact=True).click()
                page.get_by_role("button", name="Show all steps", exact=True).click()
                page.get_by_label("Fast auto-indexing", exact=True).uncheck()
                original = context.request.get(f"{base_url}/api/parsing-defaults").json()
                expect(page.get_by_label("Document imports", exact=True)).to_have_value("")
                page.get_by_text("Workspace parsing defaults", exact=True).click()
                page.get_by_text("Edit defaults: OCR, tables, images, and parser", exact=True).click()
                defaults_panel = page.locator(".parsing-defaults-panel")
                defaults_panel.get_by_text(
                    "Tables: detection, headers & format", exact=True
                ).click()
                defaults_panel.get_by_text("Images, charts & diagrams", exact=True).click()
                page.get_by_label("Default · Table strategy", exact=True).select_option("json")
                page.get_by_label("Default · Image strategy", exact=True).select_option("caption")
                page.get_by_label("Default · Page OCR", exact=True).select_option("off")
                page.get_by_label("Default max parsing calls", exact=True).fill("0")
                with page.expect_response(
                    lambda r: r.url.endswith("/api/parsing-defaults") and r.request.method == "POST"
                ) as pending:
                    page.get_by_role("button", name="Save parsing defaults", exact=True).click()
                assert pending.value.status == 200, pending.value.text()
                page.reload(wait_until="networkidle")
                page.get_by_role("button", name="Open documents and ingestion", exact=True).click()
                page.get_by_role("button", name="Show all steps", exact=True).click()
                page.get_by_label("Fast auto-indexing", exact=True).uncheck()
                page.get_by_text("Workspace parsing defaults", exact=True).click()
                page.get_by_text("Edit defaults: OCR, tables, images, and parser", exact=True).click()
                defaults_panel = page.locator(".parsing-defaults-panel")
                defaults_panel.get_by_text(
                    "Tables: detection, headers & format", exact=True
                ).click()
                expect(page.get_by_label("Default · Table strategy", exact=True)).to_have_value("json")
                image = io.BytesIO()
                Image.new("RGB", (80, 80), "green").save(image, format="PNG")
                with page.expect_response(lambda r: r.url.endswith("/api/documents/upload")) as pending:
                    page.get_by_label("Upload documents", exact=True).set_input_files(
                        [
                            {
                                "name": "default.md",
                                "mimeType": "text/markdown",
                                "buffer": b"# Prices\n\n| Name | Price |\n| --- | --- |\n"
                                b"| Alpha | 10 |\n\n![figure](green.png)\n",
                            },
                            {"name": "green.png", "mimeType": "image/png", "buffer": image.getvalue()},
                        ]
                    )
                assert pending.value.status == 200
                first = pending.value.json()
                parse_card = page.locator(
                    "section.setup-card", has_text="Document extraction & structure"
                )
                parse_card.get_by_text(
                    "Tables: detection, headers & format", exact=True
                ).click()
                expect(page.get_by_label("Table strategy", exact=True)).to_have_value("json")
                expect(page.get_by_label("Max parsing calls", exact=True)).to_have_value("0")
                page.get_by_label("Table strategy", exact=True).select_option("html")
                page.get_by_role(
                    "button", name="Apply saved defaults to this import", exact=True
                ).click()
                expect(page.get_by_label("Table strategy", exact=True)).to_have_value("json")
                page.get_by_label("Table strategy", exact=True).select_option("html")
                with page.expect_response(lambda r: r.url.endswith("/plan")) as pending:
                    page.get_by_role("button", name="Compute plan · no inference", exact=True).click()
                assert pending.value.json()["max_api_calls"] == 0
                with page.expect_response(
                    lambda r: "/parse" in r.url and r.request.method == "POST", timeout=240000
                ) as pending:
                    page.get_by_role(
                        "button", name="Run parsing · up to 0 AI Provider calls", exact=True
                    ).click()
                assert pending.value.status in (200, 202), pending.value.text()
                expect(page.get_by_label("Preview document", exact=True)).to_be_visible(
                    timeout=30000
                )
                assert (
                    context.request.get(f"{base_url}/api/parsing-defaults").json()["config"]["table_strategy"]
                    == "json"
                )
                page.get_by_label("Default · Table strategy", exact=True).select_option("key_value")
                with page.expect_response(
                    lambda r: r.url.endswith("/api/parsing-defaults") and r.request.method == "POST"
                ) as pending:
                    page.get_by_role("button", name="Save parsing defaults", exact=True).click()
                assert pending.value.status == 200
                expect(page.get_by_label("Table strategy", exact=True)).to_have_value("html")
                old = context.request.get(f"{base_url}/api/imports/{first['id']}").json()
                assert (
                    old["parsing_config"]["table_strategy"] == "html"
                    and old["pipeline"]["requests_attempted"] == 0
                )
                with page.expect_response(lambda r: r.url.endswith("/api/documents/upload")) as pending:
                    page.get_by_label("Upload documents", exact=True).set_input_files(
                        {
                            "name": "next.md",
                            "mimeType": "text/markdown",
                            "buffer": b"# Next document\nContent",
                        }
                    )
                assert pending.value.json()["parsing_config"]["table_strategy"] == "key_value"
                expect(page.get_by_label("Table strategy", exact=True)).to_have_value("key_value")
                page.locator(".parsing-defaults-panel").screenshot(
                    path=str(output / "parsing-defaults-desktop.png")
                )
                page.set_viewport_size({"width": 390, "height": 844})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.locator(".parsing-defaults-panel").screenshot(
                    path=str(output / "parsing-defaults-mobile.png")
                )
                assert not errors, errors
            finally:
                if original:
                    context.request.post(f"{base_url}/api/parsing-defaults", data=original)
                page.screenshot(path=str(output / "parsing-defaults-last-state.png"), full_page=True)
                browser.close()
    finally:
        if started is not None:
            _, server, listener, thread, tmp_dir = started
            server.should_exit = True
            thread.join(timeout=3)
            listener.close()
            tmp_dir.cleanup()
    print(
        json.dumps(
            {
                "browser_errors": errors,
                "persistence": True,
                "snapshots": True,
                "overrides": True,
                "ai_calls": 0,
            }
        )
    )


if __name__ == "__main__":
    main()
