"""QA Agent Graph. --remote abilita due decisioni OpenRouter, senza risposta finale."""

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
    errors, runs = [], []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1100}, accept_downloads=True)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("http://127.0.0.1:8000", wait_until="networkidle")
        page.get_by_role("button", name="Apri conoscenza GraphRAG", exact=True).click()
        expect(page.locator(".knowledge-stats")).to_be_visible(timeout=15000)
        page.get_by_label("Agent Graph automatico", exact=True).check()
        expect(page.get_by_label("Hop massimi agente", exact=True)).to_be_visible()
        page.get_by_label("Hop massimi agente", exact=True).fill("2")
        for name in (
            "Seed consentiti: Densi",
            "Seed consentiti: Ibridi",
            "Ricerca chunk consentita: BM25",
            "Ricerca chunk consentita: Densa",
            "Ricerca chunk consentita: Ibrida",
        ):
            page.get_by_label(name, exact=True).uncheck()
        page.get_by_label("Genera risposta GraphRAG", exact=True).uncheck()

        def search():
            assert page.locator(".knowledge-search").evaluate("f => f.checkValidity()")
            with page.expect_response(lambda r: r.url.endswith("/api/query"), timeout=180000) as pending:
                page.get_by_role("button", name="Esegui GraphRAG", exact=True).click()
            result = pending.value.json()
            runs.append(result)
            assert pending.value.status == 200 and result["status"] == "retrieval_only", result
            assert result["agent_decision"]["status"] == "selected", result["agent_decision"]
            assert result["agent_decision"]["configuration"] == result["retrieval"]["configuration"]
            assert result["pipeline"]["requests_attempted"] == 1
            assert result["retrieved"]
            expect(page.locator(".agent-result")).to_contain_text("Scelta di Agent Graph")
            return result

        try:
            if args.remote:
                page.get_by_label("Domanda GraphRAG", exact=True).fill(
                    "How does BackgroundTasks.add_task schedule a task?"
                )
                search()
                page.get_by_label("Domanda GraphRAG", exact=True).fill(
                    "What are the main topics covered across these documents and their related concepts?"
                )
                search()
                page.screenshot(path=str(output / "agent-knowledge-desktop.png"), full_page=True)
            page.get_by_role("button", name="Usa nel canvas", exact=True).click()
            expect(page.locator('[data-node-kind="graph_agent"]')).to_be_visible()
            expect(page.locator(".studio-node")).to_have_count(6)
            page.locator('[data-node-kind="graph_agent"]').click()
            expect(page.get_by_label("Hop massimi agente", exact=True)).to_have_value("2")
            page.get_by_role("tab", name="Validazione").click()
            expect(page.get_by_text("Collegamenti validi", exact=True)).to_be_visible(timeout=15000)
            with page.expect_download() as pending:
                page.get_by_role("button", name="Esporta Flowgraph JSON", exact=True).click()
            pending.value.save_as(output / "agent-pipeline.json")
            graph = json.loads((output / "agent-pipeline.json").read_text(encoding="utf-8"))
            assert any(e["source_port"] == "plan" and e["target_port"] == "plan" for e in graph["edges"])
            page.locator(".studio-palette").get_by_role("button", name=re.compile("^Multi-query")).click()
            expect(page.locator(".studio-node")).to_have_count(7)
            page.get_by_role("tab", name="Validazione").click()
            expect(page.get_by_text("Collegamenti validi", exact=True)).to_be_visible(timeout=15000)
            assert "Multi-query → Agent Graph → GraphRAG" in page.locator(".studio-validation").inner_text()
            page.locator('[data-node-kind="multi_query"]').click()
            page.get_by_role("button", name="Rimuovi nodo", exact=True).click()
            page.locator('[data-node-kind="graph_agent"]').click()
            page.get_by_role("button", name="Rimuovi nodo", exact=True).click()
            expect(page.locator(".studio-node")).to_have_count(5)
            page.locator('[data-node-kind="graph_retrieve"]').click()
            page.get_by_role("button", name="Ripristina retrieval classico", exact=True).click()
            expect(page.locator('[data-node-kind="retrieve"]')).to_be_visible()
            page.locator(".studio-palette").get_by_role("button", name=re.compile("^Agent Graph")).click()
            expect(page.locator('[data-node-kind="graph_retrieve"]')).to_be_visible()
            expect(page.locator(".studio-node")).to_have_count(6)
            expect(page.get_by_label("Top-k massimo agente", exact=True)).to_be_visible()
            page.get_by_role("tab", name="Validazione").click()
            expect(page.get_by_text("Collegamenti validi", exact=True)).to_be_visible(timeout=15000)
            page.get_by_label("Nome pipeline", exact=True).fill("Agent Graph · selezione dinamica")
            with page.expect_response(lambda r: r.url.endswith("/api/graphs") and r.request.method == "POST"):
                page.get_by_role("button", name="Salva versione", exact=True).click()
            page.screenshot(path=str(output / "agent-canvas-desktop.png"), full_page=True)
            page.set_viewport_size({"width": 390, "height": 844})
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.screenshot(path=str(output / "agent-canvas-mobile.png"), full_page=True)
            page.reload(wait_until="networkidle")
            page.get_by_role("button", name="Apri Flowgraph", exact=True).click()
            expect(page.locator('[data-node-kind="graph_agent"]')).to_be_visible()
            assert not errors, errors
        finally:
            page.screenshot(path=str(output / "agent-last-state.png"), full_page=True)
            (output / "agent-runs.json").write_text(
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
                        "status": r["agent_decision"]["status"],
                        "search": r["retrieval"]["search_mode"],
                        "traversal": r["retrieval"]["traversal"],
                        "cost": r["pipeline"]["cost_reported_usd"],
                    }
                    for r in runs
                ],
            }
        )
    )


if __name__ == "__main__":
    main()
