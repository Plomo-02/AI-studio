"""Browser QA isolated from user data, with explicitly simulated counselor responses.

No OpenRouter requests. Requires the locked dev dependencies and local Chromium.
"""

import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
from conftest import counter as counter_fixture  # noqa: E402
from conftest import lab as lab_fixture  # noqa: E402
from test_advisor import wait_job  # noqa: E402
from test_advisor_specifications import CompilableModel  # noqa: E402

from raglab.advisor.models import AdvisorRequest  # noqa: E402
from raglab.api import create_app  # noqa: E402


def main():
    os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(Path(".cache/playwright").resolve())
    output = Path(".cache/qa-advisor-contracts")
    output.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="advisor-browser-") as directory:
        root = Path(directory)
        counter = counter_fixture.__wrapped__(root)
        index, store, _, _ = lab_fixture.__wrapped__(root, counter)
        model = CompilableModel("baseline")
        app = create_app(store.root, counter=counter, task_generator=model)
        from fastapi.testclient import TestClient

        client = TestClient(app)
        ids = {}
        for template in ("baseline", "graphrag"):
            model.template = template
            request = AdvisorRequest(
                name="QA " + template,
                goal="Rispondere con evidenze verificabili e parametri espliciti",
                mode="design",
                index_id=index.id,
                discussion_rounds=0,
            )
            identifier = client.post("/api/advisor/jobs", json=request.model_dump(mode="json")).json()["id"]
            wait_job(client, identifier, target="completed")
            ids[template] = identifier
        initial_calls = len(model.calls)
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
            thread = threading.Thread(target=lambda: server.run(sockets=[listener]), daemon=True)
            thread.start()
            try:
                for _ in range(100):
                    if server.started:
                        break
                    time.sleep(0.02)
                assert server.started
                errors = []
                with sync_playwright() as playwright:
                    browser = playwright.chromium.launch(channel="chrome", headless=True)
                    page = browser.new_page(viewport={"width": 1500, "height": 1050})
                    page.on("pageerror", lambda error: errors.append(str(error)))
                    page.goto(f"http://127.0.0.1:{port}", wait_until="domcontentloaded")
                    page.get_by_role("button", name="Apri impostazioni", exact=True).click()
                    page.get_by_role("tab", name="Sperimentali & Beta", exact=True).click()
                    page.get_by_label("Abilita Consulente (Beta / In pausa)", exact=True).check()
                    page.get_by_role("button", name="Apri consulente di progetto", exact=True).click()
                    for template in ("graphrag", "baseline"):
                        page.get_by_label("Consulenze salvate").select_option(ids[template])
                        button = page.get_by_role(
                            "button", name="Compila e verifica senza eseguire", exact=True
                        )
                        expect(button).to_be_enabled()
                        with page.expect_response(lambda r: r.url.endswith("/compile")) as response:
                            button.click()
                        assert response.value.status == 200, response.value.text()
                        region = page.get_by_role("region", name="Compilazione deterministica")
                        expect(region).to_contain_text("Conservazione parametri: verificata")
                        open_canvas = region.get_by_role("button", name="Apri nel canvas", exact=True)
                        if template == "graphrag":
                            expect(region).to_contain_text("Risorse: mancanti")
                            expect(open_canvas).to_be_disabled()
                        else:
                            expect(region).to_contain_text("Risorse: pronte")
                            expect(open_canvas).to_be_enabled()
                        region.screenshot(path=str(output / f"{template}-compilation.png"))
                    page.set_viewport_size({"width": 390, "height": 844})
                    expect(button).to_be_visible()
                    page.screenshot(path=str(output / "mobile.png"), full_page=True)
                    page.set_viewport_size({"width": 1500, "height": 1050})
                    open_canvas.click()
                    page.get_by_role("tab", name="Validazione").click()
                    expect(page.get_by_text("Collegamenti validi", exact=True)).to_be_visible()
                    assert page.locator(".studio-node").count() == 5
                    assert len(model.calls) == initial_calls
                    assert store.load_index().id == index.id
                    assert not store.list_knowledge_graphs()
                    assert not errors, errors
                    browser.close()
                proof = {
                    "browser": "Google Chrome headless",
                    "desktop_mobile": "passed",
                    "errors": errors,
                    "baseline_compilation_and_canvas": "passed",
                    "graphrag_pending_resources": "passed",
                    "counselor_responses": "simulated",
                    "new_model_calls_during_compilation": 0,
                    "openrouter_calls": 0,
                    "user_workspace_modified": False,
                }
                (output / "result.json").write_text(json.dumps(proof, indent=2) + "\n")
                print(json.dumps(proof))
            finally:
                server.should_exit = True
                thread.join(timeout=5)


if __name__ == "__main__":
    main()
