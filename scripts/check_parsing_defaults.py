"""Verifica predefiniti personali, persistenza e override dal browser isolato. Nessuna inferenza."""

import io
import json
import os
from pathlib import Path

from PIL import Image
from playwright.sync_api import expect, sync_playwright


def main():
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(".cache/playwright").resolve())
    output = Path(".cache/qa")
    output.mkdir(parents=True, exist_ok=True)
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1600, "height": 1100})
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        original = None
        try:
            page.goto("http://127.0.0.1:8001", wait_until="networkidle")
            page.get_by_label("Nome utente", exact=True).fill("qa_frontend")
            page.get_by_label("Password", exact=True).fill("qa-password-local-only-123")
            page.get_by_role("button", name="Accedi", exact=True).click()
            page.get_by_role("button", name="Apri documenti e ingestion", exact=True).click()
            original = context.request.get("http://127.0.0.1:8001/api/account/parsing-defaults").json()
            expect(page.get_by_label("Importazioni documenti", exact=True)).to_have_value("")
            page.get_by_text("Modifica predefiniti: OCR, tabelle, immagini e parser", exact=True).click()
            page.get_by_label("Predefinito · Strategia tabelle", exact=True).select_option("json")
            page.get_by_label("Predefinito · Strategia immagini", exact=True).select_option("caption")
            page.get_by_label("Predefinito · OCR delle pagine", exact=True).select_option("off")
            page.get_by_label("Massimo chiamate parsing predefinito", exact=True).fill("0")
            with page.expect_response(
                lambda r: r.url.endswith("/api/account/parsing-defaults") and r.request.method == "POST"
            ) as pending:
                page.get_by_role("button", name="Salva predefiniti di parsing", exact=True).click()
            assert pending.value.status == 200, pending.value.text()
            page.reload(wait_until="networkidle")
            page.get_by_role("button", name="Apri documenti e ingestion", exact=True).click()
            page.get_by_text("Modifica predefiniti: OCR, tabelle, immagini e parser", exact=True).click()
            expect(page.get_by_label("Predefinito · Strategia tabelle", exact=True)).to_have_value("json")
            image = io.BytesIO()
            Image.new("RGB", (80, 80), "green").save(image, format="PNG")
            with page.expect_response(lambda r: r.url.endswith("/api/documents/upload")) as pending:
                page.get_by_label("Carica documenti", exact=True).set_input_files(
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
            expect(page.get_by_label("Strategia tabelle", exact=True)).to_have_value("json")
            expect(page.get_by_label("Massimo chiamate parsing", exact=True)).to_have_value("0")
            page.get_by_label("Strategia tabelle", exact=True).select_option("html")
            page.get_by_role(
                "button", name="Usa predefiniti salvati per questa importazione", exact=True
            ).click()
            expect(page.get_by_label("Strategia tabelle", exact=True)).to_have_value("json")
            page.get_by_label("Strategia tabelle", exact=True).select_option("html")
            with page.expect_response(lambda r: r.url.endswith("/plan")) as pending:
                page.get_by_role("button", name="Calcola piano · nessuna inferenza", exact=True).click()
            assert pending.value.json()["max_api_calls"] == 0
            with page.expect_response(lambda r: r.url.endswith("/parse")) as pending:
                page.get_by_role(
                    "button", name="Esegui parsing · fino a 0 chiamate Provider AI", exact=True
                ).click()
            assert pending.value.status == 200, pending.value.text()
            assert (
                context.request.get("http://127.0.0.1:8001/api/account/parsing-defaults").json()["config"][
                    "table_strategy"
                ]
                == "json"
            )
            page.get_by_label("Predefinito · Strategia tabelle", exact=True).select_option("key_value")
            with page.expect_response(
                lambda r: r.url.endswith("/api/account/parsing-defaults") and r.request.method == "POST"
            ) as pending:
                page.get_by_role("button", name="Salva predefiniti di parsing", exact=True).click()
            assert pending.value.status == 200
            expect(page.get_by_label("Strategia tabelle", exact=True)).to_have_value("html")
            old = context.request.get(f"http://127.0.0.1:8001/api/imports/{first['id']}").json()
            assert (
                old["parsing_config"]["table_strategy"] == "html"
                and old["pipeline"]["requests_attempted"] == 0
            )
            with page.expect_response(lambda r: r.url.endswith("/api/documents/upload")) as pending:
                page.get_by_label("Carica documenti", exact=True).set_input_files(
                    {"name": "next.md", "mimeType": "text/markdown", "buffer": b"# Next document\nContent"}
                )
            assert pending.value.json()["parsing_config"]["table_strategy"] == "key_value"
            expect(page.get_by_label("Strategia tabelle", exact=True)).to_have_value("key_value")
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
                context.request.post("http://127.0.0.1:8001/api/account/parsing-defaults", data=original)
            page.screenshot(path=str(output / "parsing-defaults-last-state.png"), full_page=True)
            browser.close()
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
