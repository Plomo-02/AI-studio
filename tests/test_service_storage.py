import json

import pytest

from raglab.generation import GenerationResult
from raglab.graphs import default_graphs
from raglab.models import Answer, ChunkConfig
from raglab.service import ingest, query


def test_missing_provider_persists_retrieval_and_opens_snapshot_sources(lab, monkeypatch):
    index, store, counter, config = lab
    for key in ("OPENROUTER_API_KEY", "RAG_LLM_BASE_URL", "RAG_LLM_MODEL", "RAG_LLM_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    report = query("HTTPException", index, store, counter, config, generate=True)
    assert report["status"] == "blocked_configuration"
    assert report["answer"] is None
    assert report["retrieved"]
    persisted = store.load_run(report["run_id"])
    assert persisted["graph_hash"] == report["graph_hash"]
    html_path = store.root / "runs" / f"{report['run_id']}.html"
    assert html_path.is_file()
    source_html = html_path.parent / report["run_id"] / "S1.html"
    assert '<mark id="evidence">' in source_html.read_text(encoding="utf-8")
    assert (source_html.parent / "S1.md").read_bytes() == store.read_bytes(index.documents[1].raw_hash)


def test_openrouter_usage_cost_and_upstream_are_persisted(lab):
    import httpx
    from pydantic import SecretStr

    from raglab.generation import LLMConfig, OpenRouterGenerator

    def respond(request):
        return httpx.Response(
            200,
            json={
                "id": "gen-test",
                "model": "qwen/test-model",
                "provider": "Test upstream",
                "usage": {"prompt_tokens": 31, "completion_tokens": 9, "cost": 0.00003},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {"answer": "Use HTTPException", "abstained": False, "citations": ["S1"]}
                            )
                        },
                    }
                ],
            },
        )

    index, store, counter, config = lab
    generator = OpenRouterGenerator(
        LLMConfig(api_key=SecretStr("test-only-secret")), httpx.MockTransport(respond)
    )
    report = query("HTTPException", index, store, counter, config, generate=True, generator=generator)
    assert report["status"] == "completed"
    persisted = store.load_run(report["run_id"])
    assert persisted["cost"] == 0.00003
    assert persisted["cost_currency"] == "USD"
    assert persisted["cost_source"] == "openrouter_usage"
    assert persisted["upstream_provider"] == "Test upstream"
    assert "test-only-secret" not in json.dumps(persisted)


def test_graph_parameters_control_actual_retrieval_and_prompt_changes_reuse_index(lab):
    index, store, counter, config = lab
    graph = default_graphs(index.chunk_config, config)[1]
    nodes = tuple(
        n.model_copy(update={"parameters": {"top_k": 1}}) if n.type == "retrieve" else n for n in graph.nodes
    )
    configured = graph.model_copy(update={"nodes": nodes})
    first = query("HTTPException background", index, store, counter, config)
    second = query("HTTPException background", index, store, counter, config, graph=configured)
    assert len(first["retrieved"]) > len(second["retrieved"]) == 1
    assert first["index_id"] == second["index_id"]
    assert first["graph_hash"] != second["graph_hash"]


def test_explicit_test_stub_is_only_in_tests_and_empty_retrieval_never_calls_it(lab):
    index, store, counter, config = lab

    class TestOnlyGenerator:
        def generate(self, question, context, citations):
            return GenerationResult(
                answer=Answer(text="Test-only answer", abstained=False, citations=(citations[0],))
            )

    report = query(
        "HTTPException", index, store, counter, config, generate=True, generator=TestOnlyGenerator()
    )
    assert report["status"] == "completed"
    assert report["answer"]["citations"][0]["label"] == "S1"

    class ForbiddenGenerator:
        def generate(self, *args):
            pytest.fail("Nessuna chiamata in assenza di evidenze")

    empty = query("zzzxxyy", index, store, counter, config, generate=True, generator=ForbiddenGenerator())
    assert empty["answer"]["abstained"] is True
    assert empty["usage"] is None


def test_cache_identity_and_changed_chunking(tmp_path, counter):
    from raglab.storage import Store

    source = tmp_path / "doc.md"
    source.write_text("word " * 80, encoding="utf-8")
    store = Store(tmp_path / "workspace")
    first = ingest(source, store, counter, ChunkConfig(max_tokens=16, overlap=4))
    repeat = ingest(source, store, counter, ChunkConfig(max_tokens=16, overlap=4))
    changed = ingest(source, store, counter, ChunkConfig(max_tokens=24, overlap=4))
    assert first.id == repeat.id
    assert changed.id != first.id
    assert changed.collection_id == first.collection_id
    assert store.load_index(first.id).chunks == first.chunks


def test_artifact_integrity_and_safe_hashes(lab):
    _, store, _, _ = lab
    hash_value = store.put_json({"immutable": True})
    assert json.loads(store.read_bytes(hash_value))["immutable"]
    (store.artifacts / hash_value).write_text("corrupted", encoding="utf-8")
    with pytest.raises(ValueError, match="Corrupted"):
        store.read_bytes(hash_value)
    with pytest.raises(ValueError, match="hash"):
        store.read_bytes("../metadata.sqlite3")
