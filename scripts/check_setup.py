"""QA su server isolato 8001. --remote abilita parsing e embedding OpenRouter reali."""

import argparse
import json
import os
import re
import sys
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path("tests").resolve()))
from test_pdf_pipeline import example_pdf  # noqa: E402


def main():
    options = argparse.ArgumentParser()
    options.add_argument("--remote", action="store_true")
    args = options.parse_args()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(".cache/playwright").resolve())
    output = Path(".cache/qa")
    output.mkdir(parents=True, exist_ok=True)
    errors, audit = [], {}
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1600, "height": 1100})
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("http://127.0.0.1:8001", wait_until="networkidle")
        try:
            status = context.request.get("http://127.0.0.1:8001/api/auth/status").json()
            page.get_by_label("Nome utente", exact=True).fill("qa_frontend")
            page.get_by_label("Password", exact=True).fill("qa-password-local-only-123")
            if not status["has_users"]:
                page.get_by_label("Associa laboratorio esistente", exact=True).check()
                page.get_by_role("button", name="Crea account", exact=True).click()
            else:
                page.get_by_role("button", name="Accedi", exact=True).click()
            page.get_by_role("button", name="Apri impostazioni", exact=True).click()
            expect(page.get_by_label("Modello generativo predefinito", exact=True)).to_be_visible()
            with page.expect_response(lambda r: r.url.endswith("/api/account/settings")) as pending:
                page.get_by_role("button", name="Salva configurazione", exact=True).click()
            assert pending.value.status == 200, pending.value.text()
            assert "api_key" not in pending.value.json()
            page.get_by_role("button", name="Apri documenti e ingestion", exact=True).click()
            page.get_by_label("Carica documenti", exact=True).set_input_files(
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
                page.get_by_role("button", name="Calcola piano · nessuna inferenza", exact=True)
            ).to_be_visible(timeout=15000)
            page.get_by_label("OCR delle pagine", exact=True).select_option("off")
            page.get_by_label("Strategia immagini", exact=True).select_option("skip")
            page.get_by_label("Rilevamento tabelle", exact=True).select_option("lines")
            for mode in ["markdown", "key_value", "json", "html", "dual", "plain", "header_rows"]:
                page.get_by_label("Strategia tabelle", exact=True).select_option(mode)

            def plan_and_parse():
                with page.expect_response(lambda r: r.url.endswith("/plan"), timeout=60000) as pending:
                    page.get_by_role("button", name="Calcola piano · nessuna inferenza", exact=True).click()
                assert pending.value.status == 200, pending.value.text()
                planned = pending.value.json()
                with page.expect_response(lambda r: r.url.endswith("/parse"), timeout=240000) as result:
                    page.get_by_role("button", name=re.compile("^Esegui parsing")).click()
                assert result.value.status == 200, result.value.text()
                expect(page.get_by_label("Documento in anteprima", exact=True)).to_be_visible(timeout=15000)
                return planned

            free_plan = plan_and_parse()
            assert free_plan["max_api_calls"] == 0 and free_plan["files"][0]["tables"] == 1
            page.get_by_label("Elemento estratto", exact=True).select_option(index=1)
            expect(page.locator(".setup-preview > pre")).to_contain_text("Prodotto: Alpha")
            expect(page.locator(".setup-preview")).to_contain_text("nessun elemento indicizzabile")
            page.get_by_label("Chunking dei documenti caricati", exact=True).select_option("recursive")
            with page.expect_response(lambda r: r.url.endswith("/index")) as pending:
                page.get_by_role("button", name=re.compile("^Crea e attiva indice")).click()
            assert pending.value.status == 200, pending.value.text()
            audit["local_index"] = pending.value.json()
            page.get_by_role("button", name="Apri documenti e ingestion", exact=True).click()
            expect(page.locator(".document-grid")).to_contain_text("PDF")
            page.get_by_role("button", name="Apri risultati e test", exact=True).click()
            page.get_by_role("button", name="Solo retrieval", exact=True).click()
            page.locator("#question").fill("ORIONE2048")
            with page.expect_response(lambda r: r.url.endswith("/api/query")) as pending:
                page.get_by_role("button", name=re.compile("^Esegui domanda")).click()
            assert pending.value.status == 200, pending.value.text()
            assert "ORIONE2048" in pending.value.json()["retrieved"][0]["chunk"]["text"]
            page.get_by_role("button", name="Apri impostazioni", exact=True).click()
            expect(page.get_by_label("Modello generativo predefinito", exact=True)).to_be_visible()
            if args.remote:
                page.get_by_role("button", name="Usa la chiave locale già configurata", exact=True).click()
                expect(page.get_by_label("Chiave API OpenRouter", exact=True)).to_have_attribute(
                    "placeholder", re.compile("Chiave configurata"), timeout=15000
                )
                page.get_by_label("Importazioni documenti", exact=True).select_option(index=1)
                expect(page.get_by_label("Parser PDF", exact=True)).to_be_visible()
                page.get_by_label("OCR delle pagine", exact=True).select_option("auto")
                page.get_by_label("Strategia immagini", exact=True).select_option("description")
                page.get_by_label("Modello parsing e immagini", exact=True).fill(
                    "google/gemini-2.5-flash-lite"
                )
                paid_plan = plan_and_parse()
                assert paid_plan["max_api_calls"] == 2
                job_id = page.get_by_label("Importazioni documenti", exact=True).input_value()
                job = context.request.get(f"http://127.0.0.1:8001/api/imports/{job_id}").json()
                assert any(
                    u["metadata"].get("evidence_type") == "model_description"
                    for d in job["documents"]
                    for u in d["units"]
                )
                assert any(
                    p["method"] == "ocr" for d in job["documents"] for p in d["parse_report"].get("pages", [])
                )
                audit["parsing"] = job["pipeline"]
                account = context.request.get("http://127.0.0.1:8001/api/account").json()
                account["settings"]["embedding"].update(
                    model="google/gemini-embedding-2",
                    dimensions=3072,
                    provider="",
                    query_template="{}",
                    multimodal_mode="joint",
                    cache_revision="gemini2-qa-v1",
                    price_per_million_snapshot=None,
                    price_date="non configurato",
                )
                response = context.request.post(
                    "http://127.0.0.1:8001/api/account/settings", data={"settings": account["settings"]}
                )
                assert response.status == 200, response.text()
                response = context.request.post(
                    f"http://127.0.0.1:8001/api/imports/{job_id}/index",
                    data={"chunking": {"strategy": "tokens"}},
                )
                assert response.status == 200, response.text()
                response = context.request.post(
                    "http://127.0.0.1:8001/api/semantic-index", data={}, timeout=180000
                )
                assert response.status == 200, response.text()
                response = context.request.post(
                    "http://127.0.0.1:8001/api/query",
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
                page.get_by_role("button", name="Apri impostazioni", exact=True).click()
                expect(page.get_by_label("Modello embedding", exact=True)).to_have_value(
                    "google/gemini-embedding-2"
                )
            page.get_by_role("button", name="Apri Flowgraph", exact=True).click()
            page.get_by_label("Template Flowgraph", exact=True).select_option("conversational")
            expect(page.locator('[data-node-kind="rewrite"]')).to_be_visible()
            page.get_by_label("Domanda del Flowgraph", exact=True).fill("Bozza privata del mio account")
            page.wait_for_function(
                "Object.keys(localStorage).some(k => k.startsWith('ragstudio.query-graph.v1.account.') "
                "&& localStorage.getItem(k).includes('Bozza privata del mio account'))"
            )
            page.reload(wait_until="networkidle")
            page.get_by_role("button", name="Apri Flowgraph", exact=True).click()
            expect(page.get_by_label("Domanda del Flowgraph", exact=True)).to_have_value(
                "Bozza privata del mio account"
            )
            page.get_by_role("button", name="Apri impostazioni", exact=True).click()
            page.screenshot(path=str(output / "setup-desktop.png"), full_page=True)
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.screenshot(path=str(output / "setup-mobile.png"), full_page=True)
            page.get_by_role("button", name="Esci", exact=True).click()
            expect(page.get_by_label("Nome utente", exact=True)).to_be_visible()
            assert context.request.get("http://127.0.0.1:8001/api/status").status == 401
            assert not errors, errors
        finally:
            (output / ("setup-remote-audit.json" if args.remote else "setup-audit.json")).write_text(
                json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            page.screenshot(path=str(output / "setup-last-state.png"), full_page=True)
            browser.close()
    print(json.dumps({"browser_errors": errors, "remote": args.remote, "audit": audit}))


if __name__ == "__main__":
    main()
