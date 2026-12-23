"""QA PDF/Markdown, parent–child e rielaborazione, sul server isolato o --url. Nessuna inferenza."""

import argparse
import io
import json
import os
import re
import socket
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from PIL import Image
from playwright.sync_api import expect, sync_playwright
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject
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


def fixtures():
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page = writer.add_blank_page(612, 792)
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
    )
    stream = DecodedStreamObject()
    stream.set_data(
        "\n".join(
            f"BT /F1 10 Tf 40 {740 - i * 16} Td "
            f"(Evidence line {i}: relevant names and values explain the project.) Tj ET"
            for i in range(36)
        ).encode()
    )
    page[NameObject("/Contents")] = writer._add_object(stream)
    pdf, png = io.BytesIO(), io.BytesIO()
    writer.write(pdf)
    Image.new("RGB", (240, 160), "#719a82").save(png, format="PNG")
    md = (
        "# Riferimenti\n\n" + "Un passaggio con riferimenti e valori, città café e numeri. "
        "Una seconda frase precisa il contesto. "
        * 35
        + "\n\n## Prezzi\n\n| Prodotto | Prezzo |\n| --- | --- |\n| Alpha | 10 |\n| Beta | 20 |\n"
        "\n## Figura\n\n![Schema](immagini/schema.png)\n"
    ).encode()
    return [
        {"name": "parita.md", "mimeType": "text/markdown", "buffer": md},
        {"name": "parita.pdf", "mimeType": "application/pdf", "buffer": pdf.getvalue()},
        {"name": "schema.png", "mimeType": "image/png", "buffer": png.getvalue()},
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", help="Base URL di un server AI Studio già avviato")
    args = parser.parse_args()

    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(".cache/playwright").resolve())
    output = Path(".cache/qa")
    output.mkdir(parents=True, exist_ok=True)
    audit, errors = {}, []
    started = None if args.url else _start_temp_server()
    base_url = (args.url or started[0]).rstrip("/")
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", headless=True)
            page = browser.new_page(viewport={"width": 1600, "height": 1100})
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(base_url, wait_until="networkidle")
            try:
                page.get_by_role("button", name="Open documents and ingestion", exact=True).click()
                page.get_by_role("button", name="Show all steps", exact=True).click()
                page.get_by_label("Fast auto-indexing", exact=True).uncheck()
                page.get_by_label("Upload documents", exact=True).set_input_files(fixtures())
                expect(page.get_by_label("PDF Parser", exact=True)).to_be_visible()
                parse_card = page.locator(
                    "section.setup-card", has_text="Document extraction & structure"
                )
                parse_card.get_by_text(
                    "Tables: detection, headers & format", exact=True
                ).click()
                parse_card.get_by_text("Images, charts & diagrams", exact=True).click()
                page.get_by_label("Page OCR", exact=True).select_option("off")
                page.get_by_label("Image strategy", exact=True).select_option("caption")
                page.get_by_label("Table detection", exact=True).select_option("lines")

                def parse():
                    with page.expect_response(lambda r: r.url.endswith("/plan")) as pending:
                        page.get_by_role(
                            "button", name="Compute plan · no inference", exact=True
                        ).click()
                    assert pending.value.status == 200, pending.value.text()
                    planned = pending.value.json()
                    assert planned["max_api_calls"] == 0
                    with page.expect_response(
                        lambda r: "/parse" in r.url and r.request.method == "POST", timeout=240000
                    ) as pending:
                        page.get_by_role("button", name=re.compile("^Run parsing")).click()
                    assert pending.value.status in (200, 202), pending.value.text()
                    expect(page.get_by_label("Preview document", exact=True)).to_be_visible(
                        timeout=30000
                    )
                    return planned

                planned = parse()
                assert next(f for f in planned["files"] if f["name"] == "parita.md")["tables"] == 1
                page.get_by_label("Uploaded document chunking", exact=True).select_option("parent_child")
                page.get_by_label("Max chunk tokens", exact=True).fill("32")
                page.get_by_label("Chunk overlap", exact=True).fill("4")
                page.get_by_label("Max parent tokens", exact=True).fill("96")
                with page.expect_response(
                    lambda r: "/index" in r.url and r.request.method == "POST", timeout=120000
                ) as pending:
                    page.get_by_role("button", name=re.compile("^Build & activate index")).click()
                assert pending.value.status in (200, 202), pending.value.text()
                expect(page.get_by_text(re.compile("^(?:Active index:|Indice attivo:)"))).to_be_visible(
                    timeout=30000
                )
                page.get_by_role("button", name="Open documents and ingestion", exact=True).click()
                for name in ["parita.md", "parita.pdf"]:
                    page.locator("section.chunk-actions").get_by_label(
                        "Preview document", exact=True
                    ).select_option(name)
                    button = page.get_by_role("button", name="Generate preview", exact=True)
                    expect(button).to_be_enabled(timeout=15000)
                    with page.expect_response(lambda r: r.url.endswith("/chunking/preview")) as pending:
                        button.click()
                    assert pending.value.status == 200, pending.value.text()
                    result = pending.value.json()
                    parent = next(p for p in result["parents"] if len(p["child_ids"]) > 1)
                    number = result["parents"].index(parent) + 1
                    page.get_by_role("button", name=f"Child 2 of parent {number}", exact=True).click()
                    child = next(c for c in result["chunks"] if c["id"] == parent["child_ids"][1])
                    expect(page.get_by_label("Selected chunk text", exact=True)).to_have_text(
                        child["text"]
                    )
                    expect(
                        page.get_by_label("Extended chunk context", exact=True).locator("mark")
                    ).to_have_text(child["text"])
                    assert page.locator(".parent-preview-group").count() == len(result["parents"])
                    assert page.locator(".chunk-preview-list button").count() == result["chunks_count"]
                    page.locator(".chunk-preview").screenshot(
                        path=str(output / f"parent-child-{name}.png")
                    )
                    audit[name] = {
                        "parents": len(result["parents"]),
                        "children": result["chunks_count"],
                        "calls": result["calls"],
                    }
                page.set_viewport_size({"width": 390, "height": 844})
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                page.locator(".chunk-preview").screenshot(path=str(output / "parent-child-mobile.png"))
                page.set_viewport_size({"width": 1600, "height": 1100})
                page.get_by_role("button", name="Open documents and ingestion", exact=True).click()
                with page.expect_response(lambda r: r.url.endswith("/api/documents/reparse")) as pending:
                    page.get_by_role("button", name="Edit parsing parita.md", exact=True).click()
                assert pending.value.status == 200
                expect(page.get_by_label("Page OCR", exact=True)).to_have_count(0)
                expect(page.get_by_label("PDF Parser", exact=True)).to_have_count(0)
                if not page.get_by_label("Reconstruct Markdown tables", exact=True).is_visible():
                    parse_card.get_by_text(
                        "Tables: detection, headers & format", exact=True
                    ).click()
                expect(page.get_by_label("Reconstruct Markdown tables", exact=True)).to_be_visible()
                page.get_by_label("Table strategy", exact=True).select_option("json")
                parse()
                page.get_by_label("Uploaded document chunking", exact=True).select_option("semantic")
                expect(page.get_by_label("Embedding neighbor buffer", exact=True)).to_be_visible()
                page.get_by_label("Uploaded document chunking", exact=True).select_option(
                    "sentence_window"
                )
                expect(page.get_by_label("Max window tokens", exact=True)).to_be_visible()
                page.screenshot(path=str(output / "markdown-parser-settings.png"), full_page=True)
                assert not errors, errors
            finally:
                page.screenshot(path=str(output / "parity-last-state.png"), full_page=True)
                browser.close()
    finally:
        if started is not None:
            _, server, listener, thread, tmp_dir = started
            server.should_exit = True
            thread.join(timeout=3)
            listener.close()
            tmp_dir.cleanup()
    print(json.dumps({"audit": audit, "browser_errors": errors}, ensure_ascii=False))


if __name__ == "__main__":
    main()
