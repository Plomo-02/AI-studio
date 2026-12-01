"""QA PDF/Markdown, parent–child e rielaborazione, sul server isolato 8001. Nessuna inferenza."""

import io
import json
import os
import re
from pathlib import Path

from PIL import Image
from playwright.sync_api import expect, sync_playwright
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject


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
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(".cache/playwright").resolve())
    output = Path(".cache/qa")
    output.mkdir(parents=True, exist_ok=True)
    audit, errors = {}, []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1100})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto("http://127.0.0.1:8001", wait_until="networkidle")
        try:
            page.get_by_label("Nome utente", exact=True).fill("qa_frontend")
            page.get_by_label("Password", exact=True).fill("qa-password-local-only-123")
            page.get_by_role("button", name="Accedi", exact=True).click()
            page.get_by_role("button", name="Apri documenti e ingestion", exact=True).click()
            page.get_by_label("Carica documenti", exact=True).set_input_files(fixtures())
            expect(page.get_by_label("Parser PDF", exact=True)).to_be_visible()
            page.get_by_label("OCR delle pagine", exact=True).select_option("off")
            page.get_by_label("Strategia immagini", exact=True).select_option("caption")
            page.get_by_label("Rilevamento tabelle", exact=True).select_option("lines")

            def parse():
                with page.expect_response(lambda r: r.url.endswith("/plan")) as pending:
                    page.get_by_role("button", name="Calcola piano · nessuna inferenza", exact=True).click()
                assert pending.value.status == 200, pending.value.text()
                planned = pending.value.json()
                assert planned["max_api_calls"] == 0
                with page.expect_response(lambda r: r.url.endswith("/parse")) as pending:
                    page.get_by_role("button", name=re.compile("^Esegui parsing")).click()
                assert pending.value.status == 200, pending.value.text()
                expect(page.get_by_label("Documento in anteprima", exact=True)).to_be_visible()
                return planned

            planned = parse()
            assert next(f for f in planned["files"] if f["name"] == "parita.md")["tables"] == 1
            page.get_by_label("Chunking dei documenti caricati", exact=True).select_option("parent_child")
            page.get_by_label("Token massimi chunk caricati", exact=True).fill("32")
            page.get_by_label("Overlap chunk caricati", exact=True).fill("4")
            page.get_by_label("Token massimi parent caricati", exact=True).fill("96")
            with page.expect_response(lambda r: r.url.endswith("/index")) as pending:
                page.get_by_role("button", name=re.compile("^Crea e attiva indice")).click()
            assert pending.value.status == 200, pending.value.text()
            page.get_by_role("button", name="Apri documenti e ingestion", exact=True).click()
            for name in ["parita.md", "parita.pdf"]:
                page.get_by_label("Documento anteprima", exact=True).select_option(name)
                button = page.get_by_role("button", name="Genera anteprima", exact=True)
                expect(button).to_be_enabled(timeout=15000)
                with page.expect_response(lambda r: r.url.endswith("/chunking/preview")) as pending:
                    button.click()
                assert pending.value.status == 200, pending.value.text()
                result = pending.value.json()
                parent = next(p for p in result["parents"] if len(p["child_ids"]) > 1)
                number = result["parents"].index(parent) + 1
                page.get_by_role("button", name=f"Child 2 del parent {number}", exact=True).click()
                child = next(c for c in result["chunks"] if c["id"] == parent["child_ids"][1])
                expect(page.get_by_label("Testo del chunk selezionato", exact=True)).to_have_text(
                    child["text"]
                )
                expect(
                    page.get_by_label("Contesto esteso del chunk", exact=True).locator("mark")
                ).to_have_text(child["text"])
                assert page.locator(".parent-preview-group").count() == len(result["parents"])
                assert page.locator(".chunk-preview-list button").count() == result["chunks_count"]
                page.locator(".chunk-preview").screenshot(path=str(output / f"parent-child-{name}.png"))
                audit[name] = {
                    "parents": len(result["parents"]),
                    "children": result["chunks_count"],
                    "calls": result["calls"],
                }
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.locator(".chunk-preview").screenshot(path=str(output / "parent-child-mobile.png"))
            page.set_viewport_size({"width": 1600, "height": 1100})
            page.get_by_role("button", name="Apri documenti e ingestion", exact=True).click()
            page.get_by_role("button", name="Modifica parsing parita.md", exact=True).click()
            expect(page.get_by_label("Ricostruisci tabelle Markdown", exact=True)).to_be_visible()
            assert page.get_by_label("OCR delle pagine", exact=True).count() == 0
            assert page.get_by_label("Parser PDF", exact=True).count() == 0
            page.get_by_label("Strategia tabelle", exact=True).select_option("json")
            parse()
            page.get_by_label("Chunking dei documenti caricati", exact=True).select_option("semantic")
            expect(page.get_by_label("Gruppi vicini per embedding caricati", exact=True)).to_be_visible()
            page.get_by_label("Chunking dei documenti caricati", exact=True).select_option("sentence_window")
            expect(page.get_by_label("Token massimi finestra caricati", exact=True)).to_be_visible()
            page.screenshot(path=str(output / "markdown-parser-settings.png"), full_page=True)
            assert not errors, errors
        finally:
            page.screenshot(path=str(output / "parity-last-state.png"), full_page=True)
            browser.close()
    print(json.dumps({"audit": audit, "browser_errors": errors}, ensure_ascii=False))


if __name__ == "__main__":
    main()
