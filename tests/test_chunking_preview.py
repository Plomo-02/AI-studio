import pytest
from fastapi.testclient import TestClient
from test_chunking_strategies import TopicEmbedder

from raglab.api import create_app
from raglab.chunking import chunk_document
from raglab.models import ChunkConfig
from raglab.parsing import parse_bytes

STRATEGIES = [
    "tokens",
    "characters",
    "sentences",
    "paragraphs",
    "recursive",
    "structure",
    "code",
    "semantic",
    "parent_child",
    "sentence_window",
]


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_preview_matches_applied_chunks_and_keeps_active_index_until_apply(lab, strategy):
    base, store, counter, _ = lab
    client = TestClient(create_app(store.root, counter=counter, embedder=TopicEmbedder()))
    config = ChunkConfig(strategy=strategy, max_tokens=32, overlap=4, parent_tokens=96, semantic_min_tokens=8)
    document = base.documents[0]
    body = {"config": config.model_dump(), "source_index_id": base.id, "document_name": document.name}
    response = client.post("/api/chunking/preview", json=body)
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["config"] == config.model_dump()
    assert preview["source_index_id"] == base.id
    assert preview["document_name"] == document.name
    assert store.load_index().id == base.id
    expected = chunk_document(document, config, counter, store=store, embedder=TopicEmbedder())
    assert [c["text"] for c in preview["chunks"]] == [c.text for c in expected]
    for chunk in preview["chunks"]:
        assert chunk["text"] == document.text[chunk["source"]["start"] : chunk["source"]["end"]]
    response = client.post("/api/chunking/apply", json=body)
    assert response.status_code == 200, response.text
    applied = store.load_index()
    assert applied.id == response.json()["index_id"]
    assert len(applied.documents) == len(base.documents)
    chunks = [c for c in applied.chunks if c.source.document_id == document.id]
    assert [{k: v for k, v in c.items() if k != "context_text"} for c in preview["chunks"]] == [
        c.model_dump(mode="json") for c in chunks
    ]
    if strategy == "parent_child":
        assert preview["parents"]
    else:
        assert not preview["parents"]
    assert client.post(f"/api/indexes/{base.id}/activate").status_code == 200
    assert store.load_index().id == base.id


def test_short_sections_can_have_identical_structure_chunks_and_parent_children(counter):
    doc = parse_bytes("short.md", b"# First\nShort evidence.\n\n## Second\nOther evidence.\n")
    config = ChunkConfig(strategy="structure", max_tokens=32, overlap=4, parent_tokens=96)
    flat = chunk_document(doc, config, counter)
    nested = chunk_document(doc, config.model_copy(update={"strategy": "parent_child"}), counter)
    assert [c.text for c in flat] == [c.text for c in nested]
    assert all(c.parent_id is None and c.context_source is None for c in flat)
    assert all(c.parent_id and c.context_source == c.source for c in nested)


def test_long_parent_retains_all_children_and_source_text(counter):
    doc = parse_bytes("long.md", ("# Evidence\n\n" + "Useful evidence with names and values. " * 25).encode())
    chunks = chunk_document(
        doc, ChunkConfig(strategy="parent_child", max_tokens=16, overlap=2, parent_tokens=96), counter
    )
    assert len(chunks) > len({c.parent_id for c in chunks})
    assert any(c.context_source != c.source for c in chunks)
    for child in chunks:
        assert child.context_source.start <= child.source.start < child.source.end <= child.context_source.end
        assert child.text == doc.text[child.source.start : child.source.end]
