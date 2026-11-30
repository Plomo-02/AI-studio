from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.chunking_service import chunk_job
from raglab.datasets import DatasetRequest, Item, inspect_dataset, save
from raglab.models import ChunkConfig
from raglab.service import ingest


def golden(lab):
    index, store, _, _ = lab
    return save(
        store,
        DatasetRequest(
            name="Il mio golden",
            index_id=index.id,
            questions=[
                Item(
                    id="dev-1",
                    question="Come si restituisce un errore?",
                    expected_answer="Con HTTPException.",
                    sources=[
                        {
                            "document_name": "errors.md",
                            "quote": "Raise HTTPException to return an HTTP error.",
                        }
                    ],
                ),
                Item(id="test-1", question="Qual è la password?", answerable=False, split="test"),
            ],
        ),
    )


def test_golden_inspection_shows_actual_quotes_and_readiness(lab):
    index, store, _, _ = lab
    value = golden(lab)
    result = inspect_dataset(store, value["id"], index.id)
    assert result["same_corpus"] and result["evidence_valid"]
    assert result["missing_answers"] == result["missing_evidence"] == 0
    source = result["evidence_previews"]["dev-1"][0][0]
    assert source["name"] == "errors.md"
    assert source["text"] == "Raise HTTPException to return an HTTP error."
    assert result["summary"]["test_count"] == 1
    assert result["dataset"]["questions"][1]["answerable"] is False


def test_golden_annotations_survive_a_new_chunking_version(lab):
    index, store, counter, _ = lab
    value = golden(lab)
    changed, _ = chunk_job(index, ChunkConfig(max_tokens=8, overlap=2), counter, store)
    assert changed.id != index.id
    result = inspect_dataset(store, value["id"], changed.id)
    assert result["same_corpus"] and result["evidence_valid"]
    assert result["evidence_previews"]["dev-1"][0][0]["text"].startswith("Raise HTTPException")


def test_golden_marks_missing_fields_without_inventing_references(lab):
    index, store, _, _ = lab
    value = save(
        store,
        DatasetRequest(
            name="Da completare",
            index_id=index.id,
            questions=[Item(id="q", question="Domanda senza annotazioni")],
        ),
    )
    result = inspect_dataset(store, value["id"], index.id)
    assert result["missing_answers"] == result["missing_evidence"] == 1
    assert not result["evidence_previews"]["q"]
    assert result["dataset"]["questions"][0]["expected_answer"] == ""


def test_golden_detects_corpus_changes_and_is_account_scoped(lab, tmp_path):
    _, store, counter, _ = lab
    value = golden(lab)
    corpus = tmp_path / "other-corpus"
    corpus.mkdir()
    (corpus / "other.md").write_text("# Other\nDifferent documents.", encoding="utf-8")
    changed = ingest(corpus, store, counter, ChunkConfig(max_tokens=16, overlap=4))
    client = TestClient(create_app(store.root, counter=counter))
    response = client.get(f"/api/datasets/{value['id']}/inspect", params={"index_id": changed.id})
    assert response.status_code == 200
    result = response.json()
    assert not result["same_corpus"] and not result["evidence_valid"]
    assert result["compatibility_error"]
    assert result["evidence_previews"]["dev-1"][0][0]["name"] == "errors.md"
    other = TestClient(create_app(tmp_path / "other-account", counter=counter))
    assert other.get(f"/api/datasets/{value['id']}/inspect").status_code == 404
