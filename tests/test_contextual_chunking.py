import json

import pytest
from pydantic import ValidationError

from raglab.models import Chunk, ChunkConfig, SourceRange, digest


def test_chunk_preserves_text_and_exposes_effective_retrieval_text():
    source = SourceRange(document_id="doc1", start=0, end=12)
    base = Chunk(
        id=digest("c1"),
        source=source,
        text="Hello world.",
        token_count=3,
        embedding_input_tokens=5,
    )
    assert base.retrieval_text is None
    assert base.effective_retrieval_text == "Hello world."

    enriched = base.model_copy(update={"retrieval_text": "[Doc: a.md]\n\nHello world."})
    assert enriched.text == "Hello world."
    assert enriched.source == source
    assert enriched.effective_retrieval_text == "[Doc: a.md]\n\nHello world."


def test_chunk_config_preserves_baseline_effective_parameters_when_contextual_none():
    baseline = ChunkConfig()
    assert baseline.contextual_mode == "none"
    assert baseline.effective_parameters() == {
        "max_tokens": 384,
        "overlap": 48,
        "tokenizer_revision": baseline.tokenizer_revision,
    }

    structural = ChunkConfig(
        strategy="tokens",
        contextual_mode="structural",
        contextual_template="Doc: {document} | {section}",
    )
    params = structural.effective_parameters()
    assert params["contextual_mode"] == "structural"
    assert params["contextual_template"] == "Doc: {document} | {section}"

    llm = ChunkConfig(
        strategy="recursive",
        contextual_mode="llm",
        contextual_prompt="Locate chunk.",
        contextual_provider_id="local-ollama",
        contextual_model="qwen2.5:7b",
        contextual_max_calls=120,
    )
    llm_params = llm.effective_parameters()
    assert llm_params["strategy"] == "recursive"
    assert llm_params["contextual_mode"] == "llm"
    assert llm_params["contextual_prompt"] == "Locate chunk."
    assert llm_params["contextual_provider_id"] == "local-ollama"
    assert llm_params["contextual_model"] == "qwen2.5:7b"


def test_chunk_config_validates_provider_id_and_max_calls_and_large_max_tokens():
    cfg = ChunkConfig(max_tokens=4096, overlap=128, contextual_max_calls=5000)
    assert cfg.max_tokens == 4096
    assert cfg.contextual_max_calls == 5000

    # Empty strings normalize to None
    normalized = ChunkConfig(
        contextual_provider_id="",
        contextual_model="   ",
        contextual_template="",
        contextual_prompt="",
    )
    assert normalized.contextual_provider_id is None
    assert normalized.contextual_model is None
    assert normalized.contextual_template is None
    assert normalized.contextual_prompt is None

    with pytest.raises(ValidationError):
        ChunkConfig(contextual_provider_id="bad/provider id!")

    with pytest.raises(ValidationError):
        ChunkConfig(contextual_max_calls=0)

    with pytest.raises(ValidationError):
        ChunkConfig(contextual_max_calls=5001)


def test_structural_contextualizer_builds_prefix_and_preserves_text_and_source_range(tmp_path, counter):
    from raglab.chunking import chunk_document
    from raglab.contextual_chunking import contextual_plan, contextualize_chunks
    from raglab.models import Document, TextUnit
    from raglab.parsing import parse_bytes
    from raglab.storage import Store

    store = Store(tmp_path / "ws")
    md_doc = parse_bytes(
        "manual.md",
        b"# Introduzione\n\nTesto introduttivo.\n\n## Dettagli\n\nContenuto tecnico preciso.",
    )
    base_chunks = chunk_document(md_doc, ChunkConfig(strategy="structure", max_tokens=128), counter)

    none_cfg = ChunkConfig(strategy="structure", max_tokens=128, contextual_mode="none")
    none_chunks = contextualize_chunks([md_doc], base_chunks, none_cfg, store)
    assert all(c.retrieval_text is None for c in none_chunks)

    struct_cfg = ChunkConfig(strategy="structure", max_tokens=128, contextual_mode="structural")
    plan = contextual_plan([md_doc], base_chunks, struct_cfg, store)
    assert plan["calls"] == 0
    assert plan["within_budget"] is True
    assert plan["cost_upper_bound_estimate_usd"] == 0.0

    enriched = contextualize_chunks([md_doc], base_chunks, struct_cfg, store)
    assert len(enriched) == len(base_chunks)
    for orig, ctx_chunk in zip(base_chunks, enriched, strict=True):
        assert ctx_chunk.text == orig.text
        assert ctx_chunk.source == orig.source
        assert ctx_chunk.text == md_doc.text[ctx_chunk.source.start : ctx_chunk.source.end]
        assert ctx_chunk.retrieval_text is not None
        assert "manual.md" in ctx_chunk.retrieval_text
        assert ctx_chunk.retrieval_text.endswith(orig.text)
    assert any("Dettagli" in c.retrieval_text for c in enriched)

    # Slide & sheet metadata + custom template
    slide_text = "Ricavi Q3 in crescita del 15%."
    slide_doc = Document(
        id=digest("slide-doc"),
        name="deck.pptx",
        raw_hash=digest("raw-slide"),
        canonical_hash=digest(slide_text),
        parser="office-web-v1",
        format="pptx",
        text=slide_text,
        units=(
            TextUnit(
                start=0,
                end=len(slide_text),
                page=3,
                section="slide: 3",
                metadata={"slide": "3"},
            ),
        ),
        metadata={"title": "Risultati Q3"},
    )
    slide_chunks = chunk_document(
        slide_doc, ChunkConfig(strategy="tokens", max_tokens=64, overlap=8), counter
    )
    custom_cfg = ChunkConfig(
        strategy="tokens",
        max_tokens=64,
        overlap=8,
        contextual_mode="structural",
        contextual_template="Fonte={title} | File={filename} | Loc={location} | Sheet={sheet}",
    )
    slide_enriched = contextualize_chunks([slide_doc], slide_chunks, custom_cfg, store)
    assert slide_enriched[0].text == slide_text
    assert slide_enriched[0].source == slide_chunks[0].source
    assert "Fonte=Risultati Q3 | File=deck.pptx | Loc=slide 3 | Sheet=" in slide_enriched[0].retrieval_text
    assert slide_enriched[0].retrieval_text.endswith(slide_text)


def test_llm_contextualizer_disk_cache_local_zero_cost_and_strict_budget(
    tmp_path, counter, monkeypatch
):
    import json

    import httpx

    from raglab import providers
    from raglab.chunking import chunk_document
    from raglab.contextual_chunking import contextual_plan, contextualize_chunks
    from raglab.parsing import parse_bytes
    from raglab.providers import AIProviderProfile, ProviderCapabilities, save_provider
    from raglab.storage import Store

    store = Store(tmp_path / "ws")
    save_provider(
        store,
        AIProviderProfile(
            id="ollama-local",
            name="Ollama Locale",
            kind="ollama",
            base_url="http://127.0.0.1:11434/v1",
            capabilities=ProviderCapabilities(chat=True),
        ),
    )
    doc = parse_bytes(
        "guide.md",
        (
            "# Sezione Uno\n\nPrimo passaggio sui limiti di sicurezza. " * 3
            + "\n\n## Sezione Due\n\nSecondo passaggio sulla rotazione chiavi. " * 3
        ).encode(),
    )
    base_chunks = chunk_document(doc, ChunkConfig(strategy="structure", max_tokens=64, overlap=0), counter)
    assert len(base_chunks) >= 2

    # 1. Strict budget enforcement BEFORE first call, even on local provider
    tight_cfg = ChunkConfig(
        strategy="structure",
        max_tokens=64,
        overlap=0,
        contextual_mode="llm",
        contextual_provider_id="ollama-local",
        contextual_model="qwen2.5:7b",
        contextual_max_calls=len(base_chunks) - 1,
    )
    requests_sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        requests_sent.append(body)
        # Ensure OpenRouter-only keys are stripped for Ollama
        assert "provider" not in body
        assert "reasoning" not in body
        return httpx.Response(
            200,
            json={
                "id": f"ollama-{len(requests_sent)}",
                "model": "qwen2.5:7b",
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {"context": f"Contesto situazionale #{len(requests_sent)} per guide.md."}
                            )
                        },
                    }
                ],
                "usage": {"prompt_tokens": 30, "completion_tokens": 12},
            },
        )

    monkeypatch.setattr(providers, "_DEFAULT_TRANSPORT", httpx.MockTransport(handler))

    tight_plan = contextual_plan([doc], base_chunks, tight_cfg, store)
    assert tight_plan["within_budget"] is False
    assert tight_plan["calls"] == len(base_chunks)
    assert tight_plan["cached_units"] == 0
    with pytest.raises(ValueError, match="contextual_max_calls"):
        contextualize_chunks([doc], base_chunks, tight_cfg, store)
    assert requests_sent == []

    # 2. Within budget: executes LLM calls, records $0.00 local cost, writes persistent disk cache
    ok_cfg = tight_cfg.model_copy(update={"contextual_max_calls": len(base_chunks)})
    audit = {"calls": []}
    enriched = contextualize_chunks([doc], base_chunks, ok_cfg, store, audit=audit)
    assert len(requests_sent) == len(base_chunks)
    assert len(audit["calls"]) == len(base_chunks)
    assert all(c["cost"] == 0.0 and c["cost_source"] == "local" for c in audit["calls"])
    assert audit["contextual"]["cost_reported_usd"] == 0.0
    cache_files = list((store.root / "contextual-cache").glob("*.json"))
    assert len(cache_files) == len(base_chunks)
    for orig, chunk in zip(base_chunks, enriched, strict=True):
        assert chunk.text == orig.text
        assert chunk.source == orig.source
        assert "Contesto situazionale #" in chunk.retrieval_text
        assert chunk.retrieval_text.endswith(orig.text)

    # 3. Re-run skips ALL cached chunks (0 new calls), even if contextual_max_calls is smaller
    plan_cached = contextual_plan([doc], base_chunks, ok_cfg, store)
    assert plan_cached["cached_units"] == len(base_chunks)
    assert plan_cached["uncached_units"] == 0
    assert plan_cached["calls"] == 0
    assert plan_cached["within_budget"] is True

    calls_before = len(requests_sent)
    audit_cached = {"calls": []}
    reused = contextualize_chunks(
        [doc], base_chunks, ok_cfg.model_copy(update={"contextual_max_calls": 1}), store, audit=audit_cached
    )
    assert len(requests_sent) == calls_before
    assert audit_cached["calls"] == []
    assert [c.retrieval_text for c in reused] == [c.retrieval_text for c in enriched]

    # 4. Changing prompt invalidates cache key
    changed_cfg = ok_cfg.model_copy(update={"contextual_prompt": "Custom prompt v2."})
    plan_changed = contextual_plan([doc], base_chunks, changed_cfg, store)
    assert plan_changed["cached_units"] == 0
    assert plan_changed["uncached_units"] == len(base_chunks)


def test_api_chunking_preview_apply_and_cooperative_cancellation(lab, monkeypatch):
    import threading
    import time

    from fastapi.testclient import TestClient

    base, store, counter, _ = lab

    class SlowCancelableGenerator:
        def __init__(self, first_started: threading.Event, allow_continue: threading.Event):
            self.first_started = first_started
            self.allow_continue = allow_continue
            self.calls = 0

        def complete_json(self, system_prompt, payload):
            self.calls += 1
            if self.calls == 1:
                self.first_started.set()
                self.allow_continue.wait(timeout=3.0)
            return json.dumps({"context": f"Situational note {self.calls}"}), {
                "cost": 0.0,
                "cost_source": "local",
                "provider_kind": "ollama",
            }

    first_started = threading.Event()
    allow_continue = threading.Event()
    gen = SlowCancelableGenerator(first_started, allow_continue)
    app = create_app_for_test(store.root, counter=counter, task_generator=gen)
    client = TestClient(app)

    # 1. Structural plan & preview on tokens strategy
    struct_cfg = ChunkConfig(
        strategy="tokens",
        max_tokens=64,
        overlap=8,
        contextual_mode="structural",
        contextual_template="File: {filename} | Sec: {section}",
    )
    body = {
        "config": struct_cfg.model_dump(),
        "source_index_id": base.id,
        "document_name": base.documents[0].name,
    }
    plan_res = client.post("/api/chunking/plan", json=body)
    assert plan_res.status_code == 200, plan_res.text
    plan_json = plan_res.json()
    assert plan_json["corpus"]["calls"] == 0
    assert plan_json["corpus"]["contextual"]["mode"] == "structural"

    prev_res = client.post("/api/chunking/preview", json=body)
    assert prev_res.status_code == 200, prev_res.text
    prev_json = prev_res.json()
    assert prev_json["chunks"][0]["retrieval_text"].startswith(f"File: {base.documents[0].name}")
    assert prev_json["chunks"][0]["text"] == base.documents[0].text[
        prev_json["chunks"][0]["source"]["start"] : prev_json["chunks"][0]["source"]["end"]
    ]
    assert store.load_index().id == base.id

    # 2. Apply structural on tokens creates distinct snapshot (not colliding with baseline)
    apply_res = client.post("/api/chunking/apply", json=body)
    assert apply_res.status_code == 200, apply_res.text
    applied_id = apply_res.json()["index_id"]
    assert applied_id != base.id

    # 3. Cooperative cancellation during background LLM apply
    llm_cfg = ChunkConfig(
        strategy="structure",
        max_tokens=32,
        overlap=0,
        contextual_mode="llm",
        contextual_max_calls=100,
    )
    llm_plan = client.post(
        "/api/chunking/plan",
        json={
            "config": llm_cfg.model_dump(),
            "source_index_id": base.id,
            "document_name": base.documents[0].name,
        },
    )
    assert llm_plan.status_code == 200
    assert llm_plan.json()["corpus"]["calls"] >= 2

    start_res = client.post(
        "/api/chunking/apply?background=true",
        json={"config": llm_cfg.model_dump(), "source_index_id": base.id},
    )
    assert start_res.status_code == 202, start_res.text
    job_id = start_res.json()["job_id"]

    assert first_started.wait(timeout=3.0)
    cancel_res = client.post(f"/api/jobs/{job_id}/cancel")
    assert cancel_res.status_code == 200
    allow_continue.set()

    deadline = time.monotonic() + 5.0
    job_status = None
    while time.monotonic() < deadline:
        polled = client.get(f"/api/jobs/{job_id}").json()
        if polled["status"] in {"cancelled", "completed", "failed"}:
            job_status = polled["status"]
            break
        time.sleep(0.02)
    assert job_status == "cancelled"
    assert gen.calls < llm_plan.json()["corpus"]["calls"]


def create_app_for_test(workspace, *, counter, task_generator=None):
    from raglab.api import create_app

    return create_app(workspace, counter=counter, task_generator=task_generator)


def test_import_api_indexing_applies_contextual_chunking(tmp_path, counter):
    from fastapi.testclient import TestClient

    from raglab.api import create_app

    client = TestClient(create_app(tmp_path / "ws", counter=counter))
    upload = client.post(
        "/api/documents/upload",
        files=[
            ("files", ("policy.md", b"# Sicurezza\n\nRuotare le chiavi ogni 90 giorni.", "text/markdown"))
        ],
    )
    assert upload.status_code == 200, upload.text
    import_id = upload.json()["id"]

    parsed = client.post(f"/api/imports/{import_id}/parse", json={})
    assert parsed.status_code == 200, parsed.text

    indexed = client.post(
        f"/api/imports/{import_id}/index",
        json={
            "chunking": ChunkConfig(
                strategy="structure",
                max_tokens=128,
                contextual_mode="structural",
                contextual_template="PolicyDoc={filename} | Sez={section}",
            ).model_dump(),
            "collection_mode": "replace",
        },
    )
    assert indexed.status_code == 200, indexed.text
    snapshot_id = indexed.json()["index_id"]

    from raglab.storage import Store

    snapshot = Store(tmp_path / "ws").load_index(snapshot_id)
    assert len(snapshot.chunks) == 1
    assert snapshot.chunks[0].text == "# Sicurezza\n\nRuotare le chiavi ogni 90 giorni."
    assert snapshot.chunks[0].retrieval_text.startswith("PolicyDoc=policy.md | Sez=Sicurezza")


def test_bm25_and_query_match_retrieval_text_while_citations_preserve_original_span(tmp_path, counter):
    from fastapi.testclient import TestClient

    from raglab.api import create_app
    from raglab.chunking_service import chunk_job
    from raglab.models import RetrievalConfig
    from raglab.retrieval import BM25, retrieve
    from raglab.service import ingest

    doc_path = tmp_path / "metrics.md"
    doc_path.write_text("# Configurazione\n\nValore soglia impostato a 42 millisecondi.\n", encoding="utf-8")

    from raglab.storage import Store

    store = Store(tmp_path / "ws")
    base = ingest(doc_path, store, counter, ChunkConfig(strategy="tokens", max_tokens=64, overlap=0))
    # Without contextual enrichment, term "telemetry" is absent from chunk.text
    assert BM25(base.chunks).search("telemetry", RetrievalConfig()) == []

    # With structural template adding "telemetry" only to retrieval_text
    ctx_cfg = ChunkConfig(
        strategy="tokens",
        max_tokens=64,
        overlap=0,
        contextual_mode="structural",
        contextual_template="Dominio: telemetry | File: {filename}",
    )
    ctx_index, _ = chunk_job(base, ctx_cfg, counter, store)
    assert "telemetry" not in ctx_index.chunks[0].text
    assert "telemetry" in ctx_index.chunks[0].retrieval_text

    hits, _ = retrieve(ctx_index, store, "telemetry", RetrievalConfig(mode="bm25"))
    assert len(hits) == 1
    assert hits[0].chunk.text == ctx_index.chunks[0].text
    assert hits[0].chunk.source == ctx_index.chunks[0].source

    # Verify HTTP /api/query and /api/runs/{run_id}/chunks/{chunk_id}/source return original span
    store.activate_index(ctx_index.id)
    client = TestClient(create_app(store.root, counter=counter))
    q_res = client.post("/api/query", json={"question": "telemetry", "generate": False, "mode": "bm25"})
    assert q_res.status_code == 200, q_res.text
    run_data = q_res.json()
    assert len(run_data["retrieved"]) == 1
    retrieved_chunk = run_data["retrieved"][0]["chunk"]
    assert retrieved_chunk["text"] == ctx_index.chunks[0].text
    assert retrieved_chunk["source"] == ctx_index.chunks[0].source.model_dump()
    src_res = client.get(f"/api/runs/{run_data['run_id']}/source/S1")
    assert src_res.status_code == 200
    cit = src_res.json()["citation"]
    doc_text = src_res.json()["text"]
    assert doc_text[cit["source"]["start"] : cit["source"]["end"]] == ctx_index.chunks[0].text


def test_experiments_grid_search_over_contextual_mode_and_plan_estimate(lab):
    from raglab.datasets import DatasetRequest, Item
    from raglab.datasets import save as save_dataset
    from raglab.embeddings import EmbeddingConfig
    from raglab.experiments import Axis, SearchRequest, plan, search
    from raglab.graphs import default_graphs
    from raglab.models import RetrievalConfig

    base, store, counter, _ = lab
    store.activate_index(base.id)
    doc = next(d for d in base.documents if d.name == "errors.md")
    quote = doc.text[doc.text.index("Raise HTTPException") :].strip()
    dataset = save_dataset(
        store,
        DatasetRequest(
            name="Contextual Sweep",
            index_id=base.id,
            questions=[
                Item(
                    id="q-1",
                    question="HTTPException status_code",
                    expected_answer="Raise HTTPException.",
                    split="dev",
                    sources=[{"document_name": doc.name, "quote": quote}],
                ),
                Item(
                    id="q-2",
                    question="BackgroundTasks",
                    expected_answer="Use BackgroundTasks.",
                    split="test",
                    sources=[
                        {
                            "document_name": "background.md",
                            "quote": "Use BackgroundTasks to schedule small background tasks.",
                        }
                    ],
                ),
            ],
        ),
    )

    class FakeContextGenerator:
        def __init__(self):
            self.calls = 0

        def complete_json(self, system_prompt, payload):
            self.calls += 1
            return json.dumps({"context": f"Situational summary for {payload['document_name']}."}), {
                "cost": 0.0,
                "cost_source": "local",
                "provider_kind": "ollama",
            }

    gen = FakeContextGenerator()
    graph = default_graphs(base.chunk_config, RetrievalConfig(top_k=3))[1]
    body = SearchRequest(
        index_id=base.id,
        dataset_id=dataset["id"],
        graph=graph,
        axes=[Axis(node_id="index", field="chunking.contextual_mode", values=["none", "structural", "llm"])],
        max_api_calls=max(20, len(base.chunks) + 5),
        validate_test=False,
    )
    overview, candidates, _, _ = plan(body, store, EmbeddingConfig(), task_generator=gen, counter=counter)
    assert len(candidates) == 4  # baseline + none + structural + llm
    assert overview["max_api_calls_estimate"] >= len(base.chunks)
    llm_detail = next(v for v in overview["variants"] if any(c["value"] == "llm" for c in v["changes"]))
    assert llm_detail["contextual_calls"] == len(base.chunks)

    report = search(body, store, counter, EmbeddingConfig(), task_generator=gen)
    assert report["status"] == "completed", report.get("error")
    assert gen.calls == len(base.chunks)
    assert len(report["variants"]) == len(candidates)
    assert store.load_index().id == base.id

    # Second plan sees cached contextual chunks -> 0 contextual calls needed
    overview_cached, _, _, _ = plan(body, store, EmbeddingConfig(), task_generator=gen, counter=counter)
    llm_detail_cached = next(
        v for v in overview_cached["variants"] if any(c["value"] == "llm" for c in v["changes"])
    )
    assert llm_detail_cached["contextual_calls"] == 0


def test_prepare_vectors_embeds_contextual_retrieval_text_preserving_chunk_text(tmp_path):
    import numpy as np

    from raglab.embeddings import EmbeddingConfig, prepare_vectors
    from raglab.models import IndexSnapshot
    from raglab.parsing import parse_bytes
    from raglab.storage import Store

    store = Store(tmp_path / "store")
    doc = parse_bytes("spec.md", b"Original quote.")
    src = SourceRange(document_id=doc.id, start=0, end=15)
    chunk = Chunk(
        id=digest("ctx-chunk-1"),
        source=src,
        text="Original quote.",
        retrieval_text="[Doc: spec.md | Section: Limits]\n\nOriginal quote.",
        token_count=3,
        embedding_input_tokens=10,
    )
    snap = IndexSnapshot(
        id=digest("idx-ctx"),
        collection_id=digest("col-ctx"),
        chunk_config=ChunkConfig(contextual_mode="structural"),
        documents=(doc,),
        chunks=(chunk,),
        tokenizer_hash=ChunkConfig().tokenizer_revision,
    )
    seen_texts = []

    class CapturingEmbedder:
        def __init__(self):
            self.config = EmbeddingConfig(dimensions=4, provider_id="ollama-test")

        def embed(self, texts):
            seen_texts.extend(texts)
            vecs = np.ones((len(texts), 4), dtype=np.float32)
            return vecs, {"cost": 0.0, "cost_source": "local", "dimensions": 4}

    prepare_vectors(snap, store, CapturingEmbedder())
    assert seen_texts == ["[Doc: spec.md | Section: Limits]\n\nOriginal quote."]
    assert snap.chunks[0].text == "Original quote."
    assert snap.chunks[0].source == src





