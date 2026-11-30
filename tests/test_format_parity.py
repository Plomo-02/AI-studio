import base64
import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from test_chunking_strategies import TopicEmbedder
from test_documents import make_pdf
from test_pdf_pipeline import Parser, example_pdf

from raglab.api import create_app
from raglab.chunking import chunk_document
from raglab.chunking_service import chunk_job, preview_payload
from raglab.document_parsing import parse_document, parsing_plan
from raglab.markdown_parsing import scan
from raglab.models import ChunkConfig
from raglab.pdf_models import ParseConfig
from raglab.pipeline import Ledger
from raglab.service import load_counter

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


def png():
    output = io.BytesIO()
    Image.new("RGB", (80, 60), "green").save(output, format="PNG")
    return output.getvalue()


@pytest.mark.parametrize("format", ["md", "pdf"])
@pytest.mark.parametrize("strategy", STRATEGIES)
def test_every_chunker_preserves_source_and_context_for_both_formats(
    lab, real_tokenizer_dir, format, strategy
):
    _, store, _, _ = lab
    counter = load_counter(real_tokenizer_dir)
    text = (
        "Reliable evidence includes names and numerical values. A second sentence explains the context. " * 30
    )
    raw = (
        ("# First\n\n" + text + "\n\n## Second\n\n" + text).encode()
        if format == "md"
        else make_pdf([text, text])
    )
    doc = parse_document(
        "reference." + format,
        raw,
        ParseConfig(ocr="off", image_strategy="skip", table_detection="none"),
        store,
        Ledger(store, "parity"),
    )
    config = ChunkConfig(
        strategy=strategy,
        max_tokens=32,
        overlap=4,
        parent_tokens=96,
        character_size=80,
        semantic_min_tokens=8,
        semantic_buffer=1,
    )
    chunks = chunk_document(doc, config, counter, store=store, embedder=TopicEmbedder())
    assert chunks
    coverage = set()
    for chunk in chunks:
        assert chunk.text == doc.text[chunk.source.start : chunk.source.end]
        assert chunk.token_count == counter.count(chunk.text) <= 32
        coverage.update(range(chunk.source.start, chunk.source.end))
        unit = next(u for u in doc.units if u.start <= chunk.source.start < u.end)
        context = chunk.context_source or chunk.source
        assert unit.start <= context.start <= chunk.source.start < chunk.source.end <= context.end <= unit.end
        if chunk.context_source:
            assert counter.count(doc.text[context.start : context.end]) <= 96
    assert all(i in coverage for i, char in enumerate(doc.text) if not char.isspace())


@pytest.mark.parametrize("format", ["md", "pdf"])
def test_preview_lists_each_parent_its_children_and_exact_reference(lab, format):
    base, store, counter, _ = lab
    text = "First sentence with useful references. Second sentence with Unicode café and numbers. " * 15
    raw = ("# Section\n\n" + text).encode() if format == "md" else make_pdf([text.replace("café", "cafe")])
    doc = parse_document(
        "parent." + format,
        raw,
        ParseConfig(ocr="off", image_strategy="skip", table_detection="none"),
        store,
        Ledger(store, "parent"),
    )
    source = base.model_copy(update={"documents": (doc,), "chunks": ()})
    index, audit = chunk_job(
        source,
        ChunkConfig(strategy="parent_child", max_tokens=16, overlap=2, parent_tokens=64),
        counter,
        store,
        document_name=doc.name,
        preview=True,
    )
    payload = preview_payload(index, audit, counter)
    assert len(payload["parents"]) > 1
    assert any(len(p["child_ids"]) > 1 for p in payload["parents"])
    assert sorted(c["id"] for c in payload["chunks"]) == sorted(
        c for p in payload["parents"] for c in p["child_ids"]
    )
    for parent in payload["parents"]:
        assert parent["token_count"] == counter.count(parent["text"]) <= 64
        for child in payload["chunks"]:
            if child["id"] not in parent["child_ids"]:
                continue
            assert child["parent_id"] == parent["id"]
            assert child["context_text"] == parent["text"]
            a, b = (
                child["source"]["start"] - parent["source"]["start"],
                child["source"]["end"] - parent["source"]["start"],
            )
            assert parent["text"][a:b] == child["text"]


@pytest.mark.parametrize("mode", ["markdown", "header_rows", "key_value", "json", "html", "dual", "plain"])
def test_same_table_options_apply_to_pdf_and_markdown(lab, mode):
    _, store, _, _ = lab
    config = ParseConfig(table_detection="lines", table_strategy=mode, ocr="off", image_strategy="skip")
    md = b"# Prices\n\n| Prodotto | Prezzo |\n| --- | --- |\n| Alpha | 10 |\n| Beta | 20 |\n"
    for name, raw in [("prices.md", md), ("prices.pdf", example_pdf())]:
        plan = parsing_plan(name, raw, config, store)
        assert plan["tables"] == 1 and plan["max_api_calls"] == 0
        doc = parse_document(name, raw, config, store, Ledger(store, name))
        tables = [u for u in doc.units if u.metadata.get("element_type") == "table"]
        assert tables and "Alpha" in "".join(doc.text[u.start : u.end] for u in tables)
        assert all(u.metadata["evidence_type"] == "reconstructed" for u in tables)


def test_markdown_fences_links_and_embedded_images_are_treated_explicitly(lab):
    _, store, counter, _ = lab
    raw = (
        b"# Figures\n\n```md\n| A | B |\n| --- | --- |\n| 1 | 2 |\n![example](missing.png)\n```\n\n"
        b"`![inline](missing.png)`\n\n![local](figures/green.png)\n\n![external](https://example.com/private.png)\n"
    )
    assert len(scan(raw.decode())) == 2
    attachments = {"green.png": store.put_bytes(png())}
    parser = Parser()
    plan = parsing_plan("figures.md", raw, ParseConfig(), store, attachments)
    assert plan["max_api_calls"] == 1 and plan["images"] == 1 and len(plan["warnings"]) == 1
    doc = parse_document(
        "figures.md", raw, ParseConfig(), store, Ledger(store, "figures"), parser, attachments=attachments
    )
    assert "```md\n| A | B |" in doc.text
    assert "![external](https://example.com/private.png)" in doc.text
    assert doc.parse_report["warnings"] and not doc.parse_report["complete"]
    for strategy in STRATEGIES:
        chunks = chunk_document(
            doc,
            ChunkConfig(strategy=strategy, max_tokens=16, overlap=2, semantic_min_tokens=8),
            counter,
            store=store,
            embedder=TopicEmbedder(),
        )
        assert any(
            c.metadata.get("image_artifact") and c.metadata.get("evidence_type") == "model_description"
            for c in chunks
        )
    encoded = base64.b64encode(png()).decode()
    embedded = parse_document(
        "embedded.md",
        f"![embedded](data:image/png;base64,{encoded})".encode(),
        ParseConfig(image_strategy="caption"),
        store,
        Ledger(store, "embedded"),
    )
    assert embedded.units[0].metadata["image_artifact"]
    assert "base64," not in embedded.text


def test_pdf_options_and_markdown_table_switch_are_independent(lab):
    _, store, _, _ = lab
    raw = b"| Name | Value |\n| --- | --- |\n| Alpha | 10 |\n"
    config = ParseConfig(mode="text", table_detection="none", ocr="all", image_strategy="skip")
    assert parsing_plan("table.md", raw, config, store)["tables"] == 1
    doc = parse_document("table.md", raw, config, store, Ledger(store, "separate"))
    assert "Name: Alpha" in doc.text
    disabled = parse_document(
        "table.md",
        raw,
        config.model_copy(update={"markdown_tables": False}),
        store,
        Ledger(store, "disabled"),
    )
    assert disabled.text == raw.decode()
    client = TestClient(create_app(store.root))
    from raglab.chunking_service import make_snapshot
    from raglab.graphs import default_graphs
    from raglab.models import RetrievalConfig

    counter = lab[2]
    chunk_config = ChunkConfig()
    snapshot = make_snapshot(
        [disabled],
        chunk_document(disabled, chunk_config, counter),
        chunk_config,
        counter,
        store,
        default_graphs(chunk_config, RetrievalConfig())[0],
        {},
    )
    response = client.post("/api/documents/reparse", json={"index_id": snapshot.id})
    assert response.status_code == 200 and response.json()["parsing_config"]["markdown_tables"] is False


def test_upload_markdown_attachments_and_reparse_existing_documents(lab, monkeypatch):
    import raglab.markdown_parsing as markdown

    base, store, counter, _ = lab
    model = Parser()
    monkeypatch.setattr(markdown, "OpenRouterParser", lambda config: model)
    client = TestClient(create_app(store.root, counter=counter))
    response = client.post(
        "/api/documents/upload",
        files=[
            ("files", ("figures.md", b"# Document\n\n![chart](img/chart.png)\n")),
            ("files", ("chart.png", png(), "image/png")),
        ],
    )
    assert response.status_code == 200, response.text
    identifier = response.json()["id"]
    assert client.post(f"/api/imports/{identifier}/plan", json={}).json()["max_api_calls"] == 1
    assert client.post(f"/api/imports/{identifier}/parse", json={}).status_code == 200
    assert (
        client.post(f"/api/imports/{identifier}/index", json={"collection_mode": "append"}).status_code == 200
    )
    active = store.load_index()
    assert len(active.documents) == len(base.documents) + 1
    reparse = client.post(
        "/api/documents/reparse", json={"index_id": active.id, "document_names": ["figures.md"]}
    )
    assert reparse.status_code == 200, reparse.text
    assert {f["name"] for f in reparse.json()["files"]} == {"figures.md", "chart.png"}
    repeated = client.post(f"/api/imports/{reparse.json()['id']}/parse", json={})
    assert repeated.status_code == 200 and len(model.calls) == 1
    assert client.post("/api/documents/upload", files={"files": ("orphan.png", png())}).status_code == 422
    assert client.post("/api/documents/reparse", json={"document_names": ["not-mine.md"]}).status_code == 422
