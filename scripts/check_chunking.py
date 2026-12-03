"""QA browser: preview/versioni/query locali; --semantic abilita una preview OpenRouter."""

import argparse
import json
import os
import re
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--semantic", action="store_true")
    args = parser.parse_args()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(".cache/playwright").resolve())
    output = Path(".cache/qa")
    output.mkdir(parents=True, exist_ok=True)
    errors, results = [], []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1050})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("http://127.0.0.1:8000", wait_until="networkidle")
        base = page.request.get("http://127.0.0.1:8000/api/status").json()["index"]["id"]
        try:
            page.get_by_role("button", name="Apri documenti e ingestion", exact=True).click()
            expect(page.get_by_role("radio")).to_have_count(10)
            strategies = [
                "Finestre a token",
                "Finestre a caratteri",
                "Frasi",
                "Paragrafi",
                "Ricorsivo",
                "Structure-aware",
                "Code-aware",
                "Sentence window",
                "Parent–child",
            ]
            if args.semantic:
                strategies.append("Semantico")
            for strategy in strategies:
                page.get_by_role("radio", name=re.compile("^" + re.escape(strategy))).click()
                button = page.get_by_role(
                    "button",
                    name="Anteprima · usa Provider AI" if strategy == "Semantico" else "Genera anteprima",
                    exact=True,
                )
                expect(button).to_be_enabled(timeout=30000)
                with page.expect_response(
                    lambda r: r.url.endswith("/api/chunking/preview"), timeout=120000
                ) as pending:
                    button.click()
                response = pending.value
                preview = response.json()
                assert response.status == 200, preview
                assert preview["chunks_count"] > 0
                if strategy == "Parent–child":
                    expect(page.get_by_text("Parent inviato al modello", exact=True)).to_be_visible()
                    assert any(
                        c["context_text"] and len(c["context_text"]) > len(c["text"])
                        for c in preview["chunks"]
                    )
                    page.screenshot(path=str(output / "parent-child-preview.png"), full_page=True)
                results.append(
                    {
                        "strategy": preview["config"]["strategy"],
                        "chunks": preview["chunks_count"],
                        "calls": preview["calls"],
                        "cost_reported_usd": preview["cost_reported_usd"],
                    }
                )
                if strategy == "Semantico":
                    assert preview["semantic_evidence"]
                    page.get_by_text("Distanze semantiche e confini calcolati", exact=True).click()
                    page.screenshot(path=str(output / "semantic-chunking-preview.png"), full_page=True)
            page.get_by_role("radio", name=re.compile("^Parent–child")).click()
            with page.expect_response(
                lambda r: r.url.endswith("/api/chunking/apply"), timeout=120000
            ) as pending:
                page.get_by_role("button", name="Crea e attiva versione", exact=True).click()
            applied = pending.value.json()
            assert pending.value.status == 200, applied
            expect(page.get_by_label("Versione indice")).to_have_value(applied["index_id"], timeout=30000)
            page.get_by_role("button", name="Apri risultati e test", exact=True).click()
            page.get_by_role("button", name="Solo retrieval", exact=True).click()
            page.get_by_label("Domande di esempio").select_option("dev-07")
            with page.expect_response(lambda r: r.url.endswith("/api/query"), timeout=60000) as pending:
                page.get_by_role("button", name="Esegui domanda", exact=False).click()
            run = pending.value.json()
            assert run["status"] == "retrieval_only", run
            assert run["index_id"] == applied["index_id"]
            assert run["context_expansions"], run
            expect(page.locator(".chunk-list .chunk-card").first).to_be_visible()
            page.locator(".chunk-list .chunk-card").first.get_by_role(
                "button", name=re.compile("Apri contesto")
            ).click()
            expect(page.get_by_role("dialog")).to_be_visible()
            assert page.locator("dialog mark").inner_text().strip()
            page.keyboard.press("Escape")
            page.screenshot(path=str(output / "parent-child-retrieval.png"), full_page=True)
            page.get_by_role("button", name="Apri documenti e ingestion", exact=True).click()
            expect(page.get_by_label("Versione indice")).to_have_value(applied["index_id"])
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.screenshot(path=str(output / "chunking-mobile.png"), full_page=True)
            page.get_by_label("Versione indice").select_option(base)
            expect(page.get_by_label("Versione indice")).to_have_value(base, timeout=30000)
            page.reload(wait_until="networkidle")
            assert page.request.get("http://127.0.0.1:8000/api/status").json()["index"]["id"] == base
            assert not errors, errors
        finally:
            page.request.post(f"http://127.0.0.1:8000/api/indexes/{base}/activate", data={})
            browser.close()
    (output / "chunking-results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(
        json.dumps({"previews": results, "versions_query_sources_mobile": "passed", "browser_errors": errors})
    )


if __name__ == "__main__":
    main()
