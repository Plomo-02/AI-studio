"""Smoke test reale: tre retrieval, al massimo un embedding query e una generazione."""

import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright


def main():
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(".cache/playwright").resolve())
    results = []
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1050})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto("http://127.0.0.1:8000", wait_until="networkidle")
        page.get_by_role("button", name="Apri risultati e test", exact=True).click()
        page.get_by_label("Domande di esempio").select_option("dev-17")
        page.get_by_role("button", name="Solo retrieval", exact=True).click()
        for mode, label in (
            ("bm25", "Lessicale BM25"),
            ("dense", "Semantica densa"),
            ("hybrid", "Ibrida RRF"),
        ):
            page.get_by_role("radio", name=label, exact=False).click()
            if mode == "hybrid":
                page.get_by_role("button", name="RAG completo", exact=True).click()
            with page.expect_response(lambda r: r.url.endswith("/api/query"), timeout=120000) as pending:
                page.get_by_role("button", name="Esegui domanda", exact=False).click()
            response = pending.value
            result = response.json()
            assert response.status == 200, result
            assert result["retrieval"]["mode"] == mode, result.get("error")
            assert result["status"] == ("completed" if mode == "hybrid" else "retrieval_only"), result.get(
                "error"
            )
            assert result["retrieved"]
            results.append(result)
            page.wait_for_timeout(100)
        assert results[1]["retrieval"]["embedding"]["cache_hit"] is False
        assert results[2]["retrieval"]["embedding"]["cache_hit"] is True
        page.get_by_role("tab", name="Metriche").click()
        page.screenshot(path=".cache/qa/hybrid-metrics.png", full_page=True)
        page.get_by_role("button", name="Parametri", exact=False).click()
        assert page.get_by_label("Candidati per ricerca").input_value() == "20"
        assert page.get_by_label("Costante RRF").input_value() == "60"
        page.get_by_role("tab", name="Risposta", exact=True).click()
        page.screenshot(path=".cache/qa/hybrid-answer.png", full_page=True)
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=".cache/qa/hybrid-mobile.png", full_page=True)
        assert not errors, errors
        browser.close()
    Path(".cache/qa/search-modes.json").write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            [
                {
                    "mode": r["retrieval"]["mode"],
                    "run_id": r["run_id"],
                    "status": r["status"],
                    "recall_at_5": r["metrics"]["quality"]["evidence_recall_at_5"],
                    "query_cost_usd": r["metrics"]["query_cost_usd"],
                    "embedding_cache_hit": r["metrics"]["embedding_cache_hit"],
                }
                for r in results
            ]
        )
    )


if __name__ == "__main__":
    main()
