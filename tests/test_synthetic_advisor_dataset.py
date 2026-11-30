import hashlib
import json
from collections import Counter
from pathlib import Path

from raglab.datasets import Item, validate_items
from raglab.models import ChunkConfig
from raglab.service import ingest
from raglab.storage import Store
from scripts.experiments.build_advisor_dataset import build
from scripts.experiments.evaluate_advisor import control_checks, expected_facts, measure


def test_synthetic_dataset_is_reproducible_and_every_source_is_unambiguous(tmp_path, counter):
    generated = tmp_path / "generated"
    build(generated)
    original = Path("data/synthetic-advisor-v1")
    manifest = json.loads((generated / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["documents"] == 16 and manifest["questions"] == 64
    assert manifest["dev"] == manifest["test"] == 32
    for name, expected in manifest["sha256"].items():
        assert hashlib.sha256((generated / name).read_bytes()).hexdigest() == expected
        assert (generated / name).read_bytes() == (original / name).read_bytes()
    store = Store(tmp_path / "workspace")
    index = ingest(generated / "corpus", store, counter, ChunkConfig(max_tokens=64, overlap=8))
    rows = json.loads((generated / "golden.json").read_text(encoding="utf-8"))["questions"]
    validated = validate_items([Item.model_validate(row) for row in rows], index)
    assert sum(bool(q.evidence_sets) for q in validated) == 60
    assert len({q.question for q in validated}) == 64
    assert Counter(q.split for q in validated if not q.answerable) == {"dev": 2, "test": 2}
    assert sum(q.category == "multi_hop" for q in validated) == 8
    assert all(len(q.evidence_sets[0]) == 2 for q in validated if q.category == "multi_hop")
    oracle = json.loads((generated / "oracle.json").read_text(encoding="utf-8"))
    assert all(expected_facts(q.expected_answer, oracle[q.id]["required_groups"]) for q in validated)
    from fastapi.testclient import TestClient

    from raglab.api import create_app
    from raglab.graphs import default_graphs
    from raglab.models import RetrievalConfig

    graph = default_graphs(index.chunk_config, RetrievalConfig())[1].model_dump(mode="json")
    client = TestClient(create_app(store.root, counter=counter))
    measured = measure(client, index, store, graph, [validated[0].model_dump(mode="json")], oracle)
    assert measured["summary"]["completed"] == 1 and measured["summary"]["duration_ms"] > 0
    assert "context" in store.load_run(measured["rows"][0]["run_id"])


def test_reference_word_checks_reject_wrong_numbers_and_require_both_hops():
    assert expected_facts("Il valore è 17 secondi", [["17"]])
    assert not expected_facts("Il valore è 117 secondi", [["17"]])
    assert expected_facts("Dipende da Boreal, team Lince.", [["Boreal"], ["Lince"]])
    assert not expected_facts("Dipende da Boreal, team Orione.", [["Boreal"], ["Lince"]])


def test_queued_cancel_never_spends_model_calls_and_accounts_remain_private(lab, monkeypatch):
    from fastapi.testclient import TestClient

    from raglab.api import create_app

    monkeypatch.setenv("OPENROUTER_API_KEY", "test-only-unused-key")
    index, store, counter, _ = lab
    app = create_app(store.root, counter=counter)
    assert all(control_checks(TestClient(app), app, index, store).values())


def test_offline_evaluation_needs_no_credentials_and_never_invokes_a_model(tmp_path, counter, monkeypatch):
    from scripts.experiments import evaluate_advisor

    for name in ("OPENROUTER_API_KEY", "RAG_LLM_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(evaluate_advisor, "load_counter", lambda path: counter)

    def forbidden(*args, **kwargs):
        raise AssertionError("Il controllo offline non deve accedere a OpenRouter")

    monkeypatch.setattr(evaluate_advisor.OpenRouterGenerator, "complete_json", forbidden)
    output = tmp_path / "results"
    monkeypatch.setattr(
        "sys.argv",
        ["evaluate_advisor.py", "--workspace", str(tmp_path / "workspace"), "--output", str(output)],
    )
    evaluate_advisor.main()
    assert all(json.loads((output / "controls.json").read_text()).values())
    validated = json.loads((output / "dataset-validation.json").read_text())
    assert validated["all_sources_valid"] and validated["questions"] == 64
    assert not (output / "provider-calls.json").exists()
