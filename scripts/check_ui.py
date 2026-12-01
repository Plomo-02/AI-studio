"""QA browser su una run esistente. --judge autorizza UNA valutazione LLM aggiuntiva."""

import argparse
import json
import os
from pathlib import Path

from playwright.sync_api import sync_playwright


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--judge", action="store_true")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(".cache/playwright").resolve())
    output = Path(".cache/qa")
    output.mkdir(parents=True, exist_ok=True)
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 1000})
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(args.url, wait_until="networkidle")
        page.get_by_role("button", name="Apri risultati e test", exact=True).click()
        page.locator(f'[data-run-id="{args.run_id}"]').click()
        page.get_by_role("tab", name="Metriche").click()
        if args.judge and page.get_by_role("button", name="Valuta qualità · 1 chiamata").count():
            with page.expect_response(lambda r: r.url.endswith("/judge"), timeout=120000) as response:
                page.get_by_role("button", name="Valuta qualità · 1 chiamata").click()
            judged = response.value.json()
            print(
                json.dumps(
                    {
                        "judge_status": judged.get("status"),
                        "error": judged.get("error"),
                        "cost_usd": judged.get("cost"),
                        "grades": judged.get("grades"),
                    },
                    ensure_ascii=True,
                )
            )
            assert judged["status"] == "completed", judged.get("error")
        page.wait_for_timeout(300)
        page.screenshot(path=str(output / "desktop-metrics.png"), full_page=True)
        page.get_by_role("button", name="Espandi chunk 1", exact=True).click()
        page.get_by_role("button", name="Riduci chunk 1", exact=True).wait_for()
        page.get_by_role("button", name="Apri fonte chunk 1", exact=True).click()
        page.get_by_role("dialog").wait_for(state="visible")
        assert page.locator("dialog mark").inner_text().strip()
        page.keyboard.press("Escape")
        page.get_by_role("dialog").wait_for(state="hidden")
        page.get_by_role("tab", name="Trace").click()
        page.get_by_text("Recupero BM25", exact=True).wait_for()
        page.get_by_role("tab", name="Risposta", exact=True).click()
        page.screenshot(path=str(output / "desktop-final.png"), full_page=True)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.set_viewport_size({"width": 390, "height": 844})
        page.screenshot(path=str(output / "mobile-answer.png"), full_page=True)
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        page.get_by_role("button", name="Apri documenti e ingestion", exact=True).click()
        page.get_by_placeholder("Cerca un documento…").fill("background")
        assert page.locator(".document-grid button").count() == 1
        page.locator(".document-grid button").click()
        assert page.get_by_label("Filtro documento").input_value().endswith("background-tasks.md")
        assert not errors, errors
        print(
            json.dumps(
                {"browser_errors": errors, "desktop_mobile": "passed", "sources_trace_corpus": "passed"}
            )
        )
        browser.close()


if __name__ == "__main__":
    main()
