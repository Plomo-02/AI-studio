"""QA editor e nodi reali. --remote abilita UNA pipeline avanzata OpenRouter."""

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
        page.get_by_role("button", name="Apri Flowgraph", exact=True).click()
        expect(page.locator(".studio-node")).to_have_count(5)
        expect(page.get_by_label("Metodo di retrieval")).to_have_value("bm25")
        page.get_by_label("Top-k retrieval").fill("12")
        page.get_by_label("Score minimo", exact=True).fill("1000000")
        page.get_by_label("Genera risposta del Flowgraph").uncheck()
        page.get_by_label("Domanda Flowgraph di esempio").select_option("dev-07")
        with page.expect_response(lambda r: r.url.endswith("/api/query"), timeout=60000) as pending:
            page.get_by_role("button", name="Esegui Flowgraph", exact=True).click()
        first = pending.value.json()
        assert pending.value.status == 200 and first["status"] == "retrieval_only", first
        assert not first["retrieved"] and first["pipeline"]["requests_attempted"] == 0
        page.get_by_label("Score minimo", exact=True).fill("")
        page.get_by_label("Top-k retrieval").fill("20")
        page.get_by_label("Massimo chunk per documento", exact=True).fill("2")
        page.locator(".studio-palette").get_by_role("button", name=re.compile("^MMR")).click()
        expect(page.locator(".studio-node")).to_have_count(6)
        page.get_by_label("Top-k MMR").fill("3")
        page.get_by_label("Peso rilevanza MMR").fill("0.5")
        with page.expect_response(lambda r: r.url.endswith("/api/query"), timeout=60000) as pending:
            page.get_by_role("button", name="Esegui Flowgraph", exact=True).click()
        result = pending.value.json()
        assert result["status"] == "retrieval_only", result.get("error")
        assert len(result["retrieved"]) == 3
        assert result["retrieval"]["score_type"] == "mmr"
        assert result["pipeline"]["requests_attempted"] == 0
        expect(page.locator(".studio-run-result")).to_be_visible()
        page.locator(".studio-run-steps").get_by_role("button", name=re.compile("^MMR")).click()
        page.get_by_text("Input e output della run", exact=True).click()
        expect(page.locator(".studio-artifacts pre")).to_contain_text("mmr")
        page.get_by_label("Nome pipeline").fill("BM25 + MMR")
        with page.expect_response(lambda r: r.url.endswith("/api/graphs") and r.request.method == "POST"):
            page.get_by_role("button", name="Salva versione", exact=True).click()
        with page.expect_download() as pending_download:
            page.get_by_role("button", name="Esporta Flowgraph JSON", exact=True).click()
        pending_download.value.save_as(output / "graph-roundtrip.json")
        exported = json.loads((output / "graph-roundtrip.json").read_text(encoding="utf-8"))
        assert any(n["type"] == "mmr" and n["parameters"]["top_k"] == 3 for n in exported["nodes"])
        page.locator('input[type="file"]').set_input_files(output / "graph-roundtrip.json")
        page.get_by_role("tab", name="Validazione").click()
        expect(page.get_by_text("Collegamenti validi", exact=True)).to_be_visible()
        page.get_by_role("tab", name="Esegui & Risultato").click()
        page.screenshot(path=str(output / "graph-editor-desktop.png"), full_page=True)
        runs.append(result)

        if args.remote:
            page.get_by_label("Template Flowgraph").select_option("advanced")
            expect(page.locator(".studio-node")).to_have_count(9)
            page.get_by_label("Genera risposta del Flowgraph").check()
            page.get_by_label("Massimo richieste API Flowgraph").fill("12")
            with page.expect_response(lambda r: r.url.endswith("/api/query"), timeout=300000) as pending:
                page.get_by_role("button", name="Esegui Flowgraph", exact=True).click()
            advanced = pending.value.json()
            assert pending.value.status == 200 and advanced["status"] == "completed", advanced.get("error")
            assert advanced["answer"] and advanced["retrieved"]
            assert all("embedding_text" in q for q in advanced["retrieval"]["search_queries"])
            assert {"multi_query", "hyde", "rerank", "mmr"} <= {e["node_type"] for e in advanced["trace"]}
            assert advanced["pipeline"]["requests_attempted"] <= 7
            page.locator('.react-flow__node[data-id="rerank"]').click()
            page.get_by_role("button", name="Scambia MMR e reranking", exact=True).click()
            page.wait_for_timeout(700)
            assert "MMR → Reranking" in page.locator(".studio-validation").inner_text()
            page.get_by_role("button", name="Scambia MMR e reranking", exact=True).click()
            page.get_by_label("Nome pipeline").fill("Ricerca avanzata · Multi-query e HyDE")
            with page.expect_response(lambda r: r.url.endswith("/api/graphs") and r.request.method == "POST"):
                page.get_by_role("button", name="Salva versione", exact=True).click()
            page.screenshot(path=str(output / "graph-advanced-desktop.png"), full_page=True)
            runs.append(advanced)
        page.get_by_role("button", name="Apri risposta, chunk e metriche", exact=True).click()
        expect(page.locator(".chunk-list .chunk-card").first).to_be_visible()
        page.get_by_role("tab", name="Metriche", exact=True).click()
        expect(page.locator(".pipeline-cost-details")).to_contain_text("richieste API")
        page.get_by_role("button", name="Apri fonte chunk 1", exact=True).click()
        expect(page.get_by_role("dialog")).to_be_visible()
        assert page.locator("dialog mark").inner_text().strip()
        page.keyboard.press("Escape")
        page.set_viewport_size({"width": 390, "height": 844})
        page.get_by_role("button", name="Apri Flowgraph", exact=True).click()
        expect(page.locator(".studio-node")).to_have_count(9 if args.remote else 6)
        page.wait_for_timeout(700)
        page.screenshot(path=str(output / "graph-editor-mobile.png"), full_page=True)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), page.evaluate(
            "document.documentElement.scrollWidth"
        )
        page.reload(wait_until="networkidle")
        page.get_by_role("button", name="Apri Flowgraph", exact=True).click()
        expect(page.locator(".studio-node")).to_have_count(9 if args.remote else 6)
        assert page.get_by_label("Genera risposta del Flowgraph").is_checked() == args.remote
        assert not errors, errors
        browser.close()
    (output / "graph-runs.json").write_text(json.dumps(runs, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {
                "editor_persistence_sources_mobile": "passed",
                "browser_errors": errors,
                "runs": [
                    {
                        "id": r["run_id"],
                        "status": r["status"],
                        "api_calls": r["pipeline"]["requests_attempted"],
                        "cost_usd": r["metrics"]["query_cost_usd"],
                    }
                    for r in runs
                ],
            }
        )
    )


if __name__ == "__main__":
    main()
