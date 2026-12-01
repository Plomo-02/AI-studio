"""QA chat e memoria. --remote abilita rewrite, risposta, recupero denso e sintesi via OpenRouter."""

import argparse
import json
import os
import re
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--remote", action="store_true")
    args = parser.parse_args()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(".cache/playwright").resolve())
    output = Path(".cache/qa")
    output.mkdir(parents=True, exist_ok=True)
    runs, errors = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1100})
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto("http://127.0.0.1:8000", wait_until="networkidle")
        page.get_by_role("button", name="Nuova chat", exact=True).click()
        expect(page.get_by_label("Nome conversazione", exact=True)).to_be_visible()
        session_id = page.get_by_label("Conversazione attiva", exact=True).input_value()
        page.get_by_label("Nome conversazione", exact=True).fill("Rewrite e memoria · prova")
        page.get_by_label("Ultimi turni completi", exact=True).fill("2")
        with page.expect_response(lambda r: r.url.endswith("/settings")) as pending:
            page.get_by_role("button", name="Salva memoria", exact=True).click()
        assert pending.value.status == 200, pending.value.text()
        page.get_by_role("button", name="Solo retrieval", exact=True).click()

        def ask(question):
            page.locator("#question").fill(question)
            assert page.locator(".query-panel").evaluate("f => f.checkValidity()")
            with page.expect_response(lambda r: r.url.endswith("/api/query"), timeout=180000) as pending:
                page.get_by_role("button", name=re.compile("^Esegui domanda")).click()
            result = pending.value.json()
            runs.append(result)
            assert pending.value.status == 200 and result["status"] in {"completed", "retrieval_only"}, result
            expect(page.get_by_role("button", name=re.compile("^Esegui domanda"))).to_be_enabled(
                timeout=15000
            )
            return result

        def memory_strategy(strategy):
            if not page.get_by_label("Architettura memoria", exact=True).is_visible():
                page.get_by_role("button", name="Memoria", exact=True).click()
            page.get_by_label("Architettura memoria", exact=True).select_option(strategy)

        def save():
            with page.expect_response(lambda r: r.url.endswith("/settings")) as pending:
                page.get_by_role("button", name="Salva memoria", exact=True).click()
            assert pending.value.status == 200, pending.value.text()

        try:
            first = ask("How do I raise HTTPException in FastAPI?")
            assert first["rewrite"]["status"] == "skipped_no_history"
            assert first["pipeline"]["requests_attempted"] == 0
            if args.remote:
                second = ask("E quali parametri accetta?")
                assert second["rewrite"]["status"] == "rewritten", second["rewrite"]
                assert "HTTPException" in second["rewrite"]["query"]
                assert second["question"] == "E quali parametri accetta?"
                assert second["pipeline"]["requests_attempted"] == 1
                page.get_by_role("button", name="RAG completo", exact=True).click()
                third = ask("E il parametro detail a cosa serve?")
                assert third["status"] == "completed" and third["answer"]["citations"], third
                assert "HTTPException" in third["rewrite"]["query"]
                page.get_by_role("button", name="Apri fonte chunk 1", exact=True).click()
                expect(page.get_by_role("dialog")).to_be_visible()
                assert page.locator("dialog mark").inner_text().strip()
                page.keyboard.press("Escape")
                page.get_by_role("button", name="Solo retrieval", exact=True).click()
                memory_strategy("hybrid")
                page.get_by_label("Ricerca memoria", exact=True).select_option("dense")
                save()
                dense = ask("Quali valori posso passare a quel parametro?")
                assert dense["memory"]["entries"] and dense["memory"]["embedding"]
                memory_strategy("summary_window")
                page.get_by_label("Ultimi turni completi", exact=True).fill("1")
                page.get_by_label("Nuovi turni prima della sintesi", exact=True).fill("1")
                save()
                summary = ask("E come lo uso dentro una route?")
                assert summary["memory"]["summary"]
                assert any(c["kind"] == "memory_summary" for c in summary["pipeline"]["calls"])
                page.screenshot(path=str(output / "memory-remote-desktop.png"), full_page=True)

            for strategy in (
                "none",
                "buffer",
                "window",
                "token_window",
                "summary",
                "summary_window",
                "retrieval",
                "hybrid",
            ):
                memory_strategy(strategy)
                expect(page.get_by_label("Architettura memoria", exact=True)).to_have_value(strategy)
            memory_strategy("window")
            save()
            page.get_by_role("button", name="Apri Flowgraph", exact=True).click()
            page.get_by_label("Template Flowgraph", exact=True).select_option("conversational")
            expect(page.locator('[data-node-kind="rewrite"]')).to_be_visible()
            page.locator('[data-node-kind="rewrite"]').click()
            expect(page.get_by_label("Quando riscrivere", exact=True)).to_have_value("contextual")
            page.get_by_role("tab", name="Validazione").click()
            expect(page.get_by_text("Collegamenti validi", exact=True)).to_be_visible(timeout=15000)
            page.locator(".studio-palette").get_by_role("button", name=re.compile("^Multi-query")).click()
            expect(page.get_by_text("Collegamenti validi", exact=True)).to_be_visible(timeout=15000)
            assert (
                "Query Rewrite → Multi-query → Retrieval" in page.locator(".studio-validation").inner_text()
            )
            page.get_by_label("Nome pipeline", exact=True).fill("Conversazionale · Rewrite e memoria")
            with page.expect_response(lambda r: r.url.endswith("/api/graphs") and r.request.method == "POST"):
                page.get_by_role("button", name="Salva versione", exact=True).click()
            page.screenshot(path=str(output / "memory-canvas-desktop.png"), full_page=True)
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert page.get_by_label("Conversazione attiva", exact=True).bounding_box()["width"] >= 200
            page.screenshot(path=str(output / "memory-canvas-mobile.png"), full_page=True)
            page.reload(wait_until="networkidle")
            expect(page.get_by_label("Conversazione attiva", exact=True)).to_have_value(
                session_id, timeout=15000
            )
            page.get_by_role("button", name="Apri Flowgraph", exact=True).click()
            expect(page.locator('[data-node-kind="rewrite"]')).to_be_visible()
            assert not errors, errors
        finally:
            page.screenshot(path=str(output / "memory-last-state.png"), full_page=True)
            (output / ("memory-remote-runs.json" if args.remote else "memory-runs.json")).write_text(
                json.dumps(runs, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            browser.close()
    print(
        json.dumps(
            {
                "browser_errors": errors,
                "remote": args.remote,
                "runs": [
                    {
                        "id": r["run_id"],
                        "rewrite": r["rewrite"]["status"],
                        "query": r["rewrite"]["query"],
                        "calls": r["pipeline"]["requests_attempted"],
                        "cost": r["pipeline"]["cost_reported_usd"],
                    }
                    for r in runs
                ],
            }
        )
    )


if __name__ == "__main__":
    main()
