"""QA GraphRAG desktop/mobile. --remote: estrazione 1 chunk, sintesi, vettori e risposta reali."""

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
    errors, results, builds = [], [], []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1050}, accept_downloads=True)
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("http://127.0.0.1:8000", wait_until="networkidle")
        page.get_by_role("button", name="Apri conoscenza GraphRAG", exact=True).click()
        expect(page.get_by_label("Documenti del grafo")).to_be_visible()
        create = page.get_by_role("button", name="Crea grafo", exact=True)

        def build():
            expect(create).to_be_enabled(timeout=15000)
            with page.expect_response(
                lambda r: re.search(r"/api/knowledge/jobs/[a-f0-9]+/run$", r.url), timeout=240000
            ) as pending:
                create.click()
            response = pending.value
            data = response.json()
            assert response.status == 200 and data.get("graph"), data
            builds.append(data)
            expect(page.get_by_label("Versione GraphRAG")).to_have_value(data["graph"]["id"], timeout=15000)
            expect(page.locator(".knowledge-stats")).to_be_visible(timeout=15000)
            return data

        def search():
            assert page.locator(".knowledge-search").evaluate("f => f.checkValidity()"), (
                "Modulo GraphRAG non valido"
            )
            with page.expect_response(lambda r: r.url.endswith("/api/query"), timeout=180000) as pending:
                page.get_by_role("button", name="Esegui GraphRAG", exact=True).click()
            response = pending.value
            data = response.json()
            assert response.status == 200 and data["status"] in {"completed", "retrieval_only"}, data
            assert data["retrieved"] and data["retrieval"]["graph"]["visited_node_ids"]
            results.append(data)
            return data

        try:
            page.locator(".knowledge-methods").get_by_role(
                "button", name=re.compile("^Struttura documento")
            ).click()
            structural = build()
            assert structural["job"]["ledger"]["requests_attempted"] == 0
            page.locator(".knowledge-methods").get_by_role(
                "button", name=re.compile("^Co-occorrenze")
            ).click()
            cooc = build()
            assert cooc["graph"]["entity_nodes"] > 0 and cooc["job"]["ledger"]["requests_attempted"] == 0
            page.get_by_label("Domanda GraphRAG", exact=True).fill("BackgroundTasks add_task FastAPI")
            for traversal in ("bfs", "dfs", "weighted", "pagerank"):
                page.get_by_label("Algoritmo di traversata", exact=True).select_option(traversal)
                result = search()
                assert result["pipeline"]["requests_attempted"] == 0
                assert result["retrieval"]["graph"]["algorithm"] == traversal
            for mode in ("community", "hybrid"):
                page.get_by_label("Ricerca GraphRAG", exact=True).select_option(mode)
                result = search()
                assert result["retrieval"]["graph"]["communities"]
            page.get_by_label("Ricerca GraphRAG", exact=True).select_option("paths")
            page.get_by_label("Cerca estremi", exact=True).fill("BackgroundTasks")
            expect(page.get_by_label("Origine percorso").locator("option")).not_to_have_count(1)
            source = page.get_by_label("Origine percorso").locator("option").nth(1).get_attribute("value")
            page.get_by_label("Origine percorso").select_option(source)
            page.get_by_label("Cerca estremi", exact=True).fill("add_task")
            expect(page.get_by_label("Destinazione percorso").locator("option")).to_contain_text(
                ["Dai nodi di ingresso", "add_task"]
            )
            target = (
                page.get_by_label("Destinazione percorso").locator("option").nth(1).get_attribute("value")
            )
            page.get_by_label("Destinazione percorso").select_option(target)
            page.get_by_label("Massimo hop", exact=True).fill("4")
            result = search()
            assert result["retrieval"]["graph"]["paths"]
            page.locator(".react-flow__node-knowledge").first.click()
            expect(page.locator(".knowledge-evidence").first).to_be_visible()
            page.locator(".knowledge-evidence").get_by_role("button").first.click()
            expect(page.get_by_role("dialog")).to_be_visible()
            assert page.locator("dialog mark").inner_text().strip()
            page.keyboard.press("Escape")
            with page.expect_download() as pending:
                page.get_by_role("link", name="Esporta grafo di conoscenza", exact=True).click()
            pending.value.save_as(output / "knowledge-export.json")
            assert (
                json.loads((output / "knowledge-export.json").read_text(encoding="utf-8"))["id"]
                == cooc["graph"]["id"]
            )
            page.get_by_label("Ricerca GraphRAG", exact=True).select_option("local")
            page.get_by_text("Filtri e pesi avanzati", exact=True).click()
            relations = page.get_by_label("Tipi di relazione ammessi", exact=True)
            relations.fill("")
            relations.press_sequentially("CONTAINS, MENTIONS")
            expect(relations).to_have_value("CONTAINS, MENTIONS")
            relations.fill("")
            page.get_by_text("Filtri e pesi avanzati", exact=True).click()
            page.screenshot(path=str(output / "knowledge-desktop.png"), full_page=True)
            page.get_by_role("button", name="Usa nel canvas", exact=True).click()
            expect(page.locator('[data-node-kind="graph_retrieve"]')).to_be_visible()
            expect(page.get_by_label("Ricerca GraphRAG", exact=True)).to_have_value("local")
            page.get_by_label("Genera risposta del Flowgraph").uncheck()
            expect(page.get_by_role("button", name="Esegui Flowgraph", exact=True)).to_be_enabled(
                timeout=15000
            )
            with page.expect_response(lambda r: r.url.endswith("/api/query"), timeout=60000) as pending:
                page.get_by_role("button", name="Esegui Flowgraph", exact=True).click()
            assert pending.value.json()["status"] == "retrieval_only", pending.value.json()
            page.locator(".studio-palette").get_by_role("button", name=re.compile("^MMR")).click()
            expect(page.get_by_label("Top-k MMR")).to_be_visible()
            expect(page.get_by_role("button", name="Esegui Flowgraph", exact=True)).to_be_enabled(
                timeout=15000
            )
            with page.expect_response(lambda r: r.url.endswith("/api/query"), timeout=60000) as pending:
                page.get_by_role("button", name="Esegui Flowgraph", exact=True).click()
            assert pending.value.json()["retrieval"]["score_type"] == "mmr", pending.value.json()
            page.get_by_role("button", name="Apri conoscenza GraphRAG", exact=True).click()
            expect(page.locator(".knowledge-query-result")).to_contain_text("nodi visitati")

            if args.remote:
                page.locator(".knowledge-methods").get_by_role(
                    "button", name=re.compile("^Estrazione LLM con schema")
                ).click()
                page.get_by_label("Limite chunk da elaborare", exact=True).fill("1")
                page.get_by_label("Sintesi delle comunità", exact=True).select_option("llm")
                page.get_by_label("Massimo sintesi LLM", exact=True).fill("1")
                page.get_by_label("Budget chiamate costruzione", exact=True).fill("4")
                remote = build()
                assert remote["graph"]["entity_nodes"] > 0
                assert remote["job"]["ledger"]["requests_attempted"] <= 2
                first_cost = remote["job"]["ledger"]["cost_reported_usd"]
                cached = build()
                assert cached["job"]["ledger"]["requests_attempted"] == 0
                assert cached["graph"]["id"] == remote["graph"]["id"]
                with page.expect_response(lambda r: r.url.endswith("/vectors/plan")) as planned:
                    page.get_by_role("button", name="Calcola piano embedding", exact=True).click()
                if not planned.value.json()["ready"]:
                    expect(
                        page.get_by_role("button", name="Prepara embedding grafo", exact=True)
                    ).to_be_visible(timeout=15000)
                    with page.expect_response(
                        lambda r: r.url.endswith("/vectors"), timeout=180000
                    ) as pending:
                        page.get_by_role("button", name="Prepara embedding grafo", exact=True).click()
                    assert pending.value.status == 200, pending.value.text()
                expect(page.get_by_role("button", name="Esegui GraphRAG", exact=True)).to_be_enabled(
                    timeout=15000
                )
                page.get_by_label("Ricerca dei nodi di ingresso", exact=True).select_option("dense")
                page.get_by_label("Domanda GraphRAG", exact=True).fill(
                    "Quando vengono eseguite le attività in background dopo una risposta?"
                )
                page.get_by_label("Genera risposta GraphRAG", exact=True).check()
                result = search()
                assert result["status"] == "completed" and result["answer"]["citations"], result
                page.screenshot(path=str(output / "knowledge-remote-desktop.png"), full_page=True)
                print(
                    json.dumps(
                        {
                            "extraction_and_summary_cost": first_cost,
                            "query_cost": result["pipeline"]["cost_reported_usd"],
                            "remote_graph": remote["graph"],
                        },
                        ensure_ascii=False,
                    )
                )
            page.get_by_role(
                "button", name="Apri risposta, chunk e metriche", exact=True
            ).click() if page.locator(".knowledge-query-result").count() else None
            if page.locator(".chunks-panel").count():
                expect(page.locator(".chunk-card").first).to_be_visible()
            page.set_viewport_size({"width": 390, "height": 844})
            page.get_by_role("button", name="Apri conoscenza GraphRAG", exact=True).click()
            expect(page.locator(".knowledge-stats")).to_be_visible(timeout=15000)
            page.screenshot(path=str(output / "knowledge-mobile.png"), full_page=True)
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Overflow mobile"
            assert not errors, errors
        finally:
            page.screenshot(path=str(output / "knowledge-last-state.png"), full_page=True)
            (output / "knowledge-check.json").write_text(
                json.dumps(
                    {"browser_errors": errors, "builds": builds, "runs": results},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            browser.close()
    print(
        json.dumps(
            {"browser_errors": errors, "builds": len(builds), "queries": len(results), "remote": args.remote}
        )
    )


if __name__ == "__main__":
    main()
