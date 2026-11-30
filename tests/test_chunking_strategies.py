import json

import numpy as np
import pytest
from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.chunking import chunk_document
from raglab.chunking_service import chunk_job, preview_payload
from raglab.embeddings import EmbeddingConfig
from raglab.models import ChunkConfig, Hit
from raglab.parsing import parse_file
from raglab.service import build_context, load_counter

STRATEGIES = [
    "tokens",
    "characters",
    "sentences",
    "paragraphs",
    "recursive",
    "structure",
    "code",
    "parent_child",
    "sentence_window",
]


def document(tmp_path):
    path = tmp_path / "chunking.md"
    path.write_text(
        "# First\n\n"
        + "Short sentences keep their original Unicode café 中文 🧭. " * 9
        + "\n\n- List item one\n- List item two\n\n| Col | Value |\n| --- | --- |\n| A | B |\n"
        + "\n## Code\n\n```python\ndef first():\n    return 'one'\n\ndef second():\n    return 'two'\n```\n"
        + "\n## Last\n\n"
        + "Another paragraph has useful retrieval context and words. " * 9,
        encoding="utf-8",
    )
    return parse_file(path, path.name)


@pytest.mark.parametrize("strategy", STRATEGIES)
def test_strategies_preserve_unicode_intervals_coverage_and_embedding_budget(
    tmp_path, real_tokenizer_dir, strategy
):
    counter = load_counter(real_tokenizer_dir)
    doc = document(tmp_path)
    config = ChunkConfig(strategy=strategy, max_tokens=32, overlap=5, character_size=72, parent_tokens=96)
    chunks = chunk_document(doc, config, counter)
    assert chunks and len({c.id for c in chunks}) == len(chunks)
    covered = set()
    for chunk in chunks:
        assert chunk.text == doc.text[chunk.source.start : chunk.source.end]
        assert chunk.token_count == counter.count(chunk.text) <= 32
        assert chunk.embedding_input_tokens <= 512
        covered.update(range(chunk.source.start, chunk.source.end))
        if chunk.context_source:
            assert (
                chunk.context_source.start
                <= chunk.source.start
                < chunk.source.end
                <= chunk.context_source.end
            )
            assert counter.count(doc.text[chunk.context_source.start : chunk.context_source.end]) <= 96
    assert all(i in covered for i, char in enumerate(doc.text) if not char.isspace())


def test_structure_never_crosses_headers_and_code_uses_ast(tmp_path, counter):
    doc = document(tmp_path)
    config = ChunkConfig(strategy="structure", max_tokens=480)
    chunks = chunk_document(doc, config, counter)
    assert len(chunks) == 3
    assert {c.section for c in chunks} == {u.section for u in doc.units}
    code = chunk_document(doc, config.model_copy(update={"strategy": "code"}), counter)
    first = next(c for c in code if "def first" in c.text)
    second = next(c for c in code if "def second" in c.text)
    assert first.id != second.id
    assert "def second" not in first.text


@pytest.mark.parametrize("strategy", [*STRATEGIES, "semantic"])
def test_all_strategies_and_expanded_context_stay_inside_pdf_pages(lab, strategy):
    from test_documents import make_pdf

    from raglab.parsing import parse_bytes

    _, store, counter, _ = lab
    doc = parse_bytes("pages.pdf", make_pdf(["First page. Local evidence.", "Second page. Other evidence."]))
    config = ChunkConfig(strategy=strategy, max_tokens=32, overlap=0, semantic_min_tokens=8)
    chunks = chunk_document(doc, config, counter, store=store, embedder=TopicEmbedder())
    assert {c.page for c in chunks} == {1, 2}
    for chunk in chunks:
        unit = next(u for u in doc.units if u.page == chunk.page)
        source = chunk.context_source or chunk.source
        assert unit.start <= source.start < source.end <= unit.end


def test_ingest_and_rechunk_share_the_same_semantic_algorithm_and_identity(lab, tmp_path):
    from raglab.service import ingest

    base, store, counter = semantic_index(lab, tmp_path)
    embedder = TopicEmbedder()
    config = ChunkConfig(strategy="semantic", max_tokens=128, overlap=0, semantic_min_tokens=8)
    rechunked, _ = chunk_job(base, config, counter, store, embedder=embedder)
    ingested = ingest(tmp_path / "topics.md", store, counter, config, embedder=embedder)
    assert ingested.id == rechunked.id
    assert len(embedder.calls) == 1


def test_parent_context_deduplicates_and_budget_falls_back_to_child(lab):
    base, store, counter, _ = lab
    config = ChunkConfig(strategy="parent_child", max_tokens=8, overlap=2, parent_tokens=64)
    index, _ = chunk_job(base, config, counter, store)
    doc = index.documents[0]
    chunks = [c for c in index.chunks if c.source.document_id == doc.id]
    assert len(chunks) > 1
    hits = [Hit(chunk=c, score=1) for c in chunks]
    context = build_context(hits, index, counter, 500)
    assert len(context["citations"]) == 1
    assert context["citations"][0].source == chunks[0].context_source
    assert context["excluded"][0]["reason"] == "duplicate_range"
    child_cost = counter.count(f"[S1] {doc.name}\n{chunks[0].text}\n\n")
    fallback = build_context(hits[:1], index, counter, child_cost)
    assert fallback["citations"][0].source == chunks[0].source
    assert fallback["expansions"][0]["fallback_to_child"] is True


def test_metrics_distinguish_retrieved_child_from_expanded_parent_evidence(lab):
    from raglab.metrics import run_metrics
    from raglab.models import Question, SourceRange

    base, store, counter, _ = lab
    config = ChunkConfig(strategy="parent_child", max_tokens=8, overlap=2, parent_tokens=64)
    index, _ = chunk_job(base, config, counter, store)
    doc = index.documents[0]
    chunk = next(c for c in index.chunks if c.source.document_id == doc.id)
    evidence = SourceRange(
        document_id=doc.id, start=doc.text.index("response"), end=doc.text.index("response") + 8
    )
    question = Question(
        id="context",
        question="When?",
        language="en",
        category="direct",
        split="dev",
        answerable=True,
        expected_answer="After sending the response",
        evidence_sets=((evidence,),),
    )
    hit = Hit(chunk=chunk, score=1)
    context = build_context([hit], index, counter, 500)
    report = {
        "retrieved": [hit.model_dump(mode="json")],
        "context_citations": [c.model_dump(mode="json") for c in context["citations"]],
    }
    result = run_metrics(report, index, question)
    assert result["quality"]["evidence_recall_at_5"] == 0
    assert result["context_evidence_recall"] == 1


class TopicEmbedder:
    def __init__(self, *, batch_size=16):
        self.config = EmbeddingConfig(dimensions=2, batch_size=batch_size)
        self.calls = []

    def embed(self, texts):
        self.calls.append(texts)
        vectors = np.array([[0, 1] if "Python" in text else [1, 0] for text in texts], dtype=np.float32)
        return vectors, {"requests_attempted": 1, "cost": 0.000001, "usage": {"prompt_tokens": 20}}


def semantic_index(lab, tmp_path):
    from raglab.service import ingest

    _, store, counter, _ = lab
    path = tmp_path / "topics.md"
    path.write_text(
        "Cats and dogs are common pets in many homes. "
        "Animals need water and regular care from their owners. "
        "Python functions return values and accept arguments in code. "
        "Python classes group methods and data into reusable objects.",
        encoding="utf-8",
    )
    return ingest(path, store, counter, ChunkConfig()), store, counter


def test_semantic_uses_real_vector_distances_cache_and_records_provenance(lab, tmp_path):
    base, store, counter = semantic_index(lab, tmp_path)
    embedder = TopicEmbedder()
    config = ChunkConfig(strategy="semantic", max_tokens=128, overlap=0, semantic_min_tokens=8)
    index, audit = chunk_job(base, config, counter, store, embedder=embedder)
    assert len(index.chunks) == 2
    assert "Python" not in index.chunks[0].text
    assert "Python" in index.chunks[1].text
    assert len(embedder.calls) == 1
    assert audit["cost_reported_usd"] == 0.000001
    assert [b["distance"] for b in audit["evidence"][0]["boundaries"]] == [0, 1, 0]
    again, cached = chunk_job(base, config, counter, store, embedder=embedder)
    assert again.id == index.id
    assert len(embedder.calls) == 1 and cached["cost_reported_usd"] == 0
    assert store.read_bytes(index.chunking_artifact)
    changed, _ = chunk_job(
        base, config.model_copy(update={"semantic_threshold": 1.5}), counter, store, embedder=embedder
    )
    assert len(changed.chunks) == 1 and changed.id != index.id
    assert len(embedder.calls) == 1


def test_semantic_preflight_blocks_whole_job_before_first_paid_call(lab, tmp_path):
    base, store, counter = semantic_index(lab, tmp_path)
    embedder = TopicEmbedder(batch_size=1)
    config = ChunkConfig(strategy="semantic", max_tokens=128, overlap=0, semantic_min_tokens=8)
    with pytest.raises(ValueError, match="limite"):
        chunk_job(
            base, config, counter, store, embedder=embedder, budget={"max_calls": 1, "max_tokens": 500000}
        )
    assert not embedder.calls
    jobs = list((store.root / "chunking-preparations").glob("*.json"))
    reports = [json.loads(path.read_text()) for path in jobs]
    failed = next(report for report in reports if report["status"] == "failed")
    assert failed["calls"] == [] and failed["plan"]["within_budget"] is False


def test_sentence_window_uses_neighboring_sentences_not_whole_document(lab, tmp_path):
    base, store, counter = semantic_index(lab, tmp_path)
    config = ChunkConfig(strategy="sentence_window", max_tokens=32, overlap=0, window_sentences=1)
    index, audit = chunk_job(base, config, counter, store, preview=True, document_name=base.documents[0].name)
    preview = preview_payload(index, audit)
    assert len(index.chunks) == 4
    assert "Animals" in preview["chunks"][0]["context_text"]
    assert "Python" not in preview["chunks"][0]["context_text"]
    assert "Python" not in index.chunks[1].text and "Python" in preview["chunks"][1]["context_text"]


def test_api_preview_versions_benchmark_and_old_run_citations_remain_usable(web_lab):
    base, store, counter, questions, _ = web_lab
    client = TestClient(create_app(store.root, counter=counter, questions_path=questions))
    old = client.post("/api/query", json={"question": "HTTPException", "generate": False}).json()
    config = ChunkConfig(strategy="parent_child", max_tokens=8, overlap=2, parent_tokens=64)
    body = {
        "config": config.model_dump(),
        "source_index_id": base.id,
        "document_name": base.documents[0].name,
    }
    assert len(client.get("/api/chunking/catalog").json()) == 10
    plan = client.post("/api/chunking/plan", json=body).json()
    assert plan["corpus"]["calls"] == 0
    preview = client.post("/api/chunking/preview", json=body)
    assert preview.status_code == 200 and preview.json()["chunks"][0]["context_text"]
    assert client.get("/api/status").json()["index"]["id"] == base.id
    applied = client.post("/api/chunking/apply", json=body)
    assert applied.status_code == 200
    new_id = applied.json()["index_id"]
    assert new_id != base.id
    assert client.get("/api/status").json()["index"]["id"] == new_id
    assert len(client.get("/api/questions").json()) == 1
    assert client.get(f"/api/runs/{old['run_id']}/source/S1").status_code == 200
    assert client.get(f"/api/runs/{old['run_id']}").json()["index_id"] == base.id
    assert client.post(f"/api/indexes/{base.id}/activate", json={}).status_code == 200
    restored = client.post("/api/chunking/apply", json={**body, "config": base.chunk_config.model_dump()})
    assert restored.status_code == 200 and restored.json()["index_id"] == base.id
    assert len(client.get("/api/indexes").json()["versions"]) == 2
