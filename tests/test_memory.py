import json
from uuid import uuid4

import numpy as np
import pytest
from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.embeddings import EmbeddingConfig
from raglab.graph_studio import add_rewrite, template_graph
from raglab.memory import build_memory, memory_plan
from raglab.pipeline import Ledger, TrackedEmbedder
from raglab.pipeline_models import MemoryConfig, RewriteConfig
from raglab.service import query


class MemoryModel:
    def __init__(self, *, invalid=False, ambiguous=False, invented=False):
        self.calls, self.invalid, self.ambiguous, self.invented = [], invalid, ambiguous, invented

    def complete_json(self, system, payload):
        self.calls.append((system, payload))
        if "new_turns" in payload:
            raw = {"summary": "The discussion concerns HTTPException and its status_code parameter."}
        elif "memory" in payload:
            raw = {
                "query": "Which parameters does HTTPException accept?",
                "reason": "Risolvo il riferimento al turno precedente.",
                "used_memory_ids": ["turn:invented"]
                if self.invented
                else [e["id"] for e in payload["memory"][:1]],
                "needs_clarification": self.ambiguous,
                "clarification": "A quale classe ti riferisci?" if self.ambiguous else None,
            }
        else:
            raw = {"queries": ["HTTPException status_code"]}
        return "not json" if self.invalid else json.dumps(raw), {
            "llm_requests_attempted": 1,
            "cost": 0.0001,
            "usage": {"total_tokens": 20},
        }


class MemoryVectors:
    config = EmbeddingConfig(dimensions=2)

    def __init__(self):
        self.calls = []

    def embed(self, texts):
        self.calls.append(texts)
        matrix = np.array([[1, 0.1] if "HTTPException" in t else [0.1, 1] for t in texts], dtype=np.float32)
        matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
        return matrix, {"requests_attempted": 1, "cost": 0.00001, "usage": {"total_tokens": 10}}


@pytest.mark.parametrize("ambiguous", [False, True])
def test_composable_result_keeps_rewrite_and_clarification_in_conversation(lab, ambiguous):
    index, store, counter, config = lab
    session = session_for(lab)
    add_turn(store, session)
    graph = template_graph(index.chunk_config, "conversational").model_copy(
        update={"result_node": "generate"}
    )
    result = query(
        "Which parameters does it accept?",
        index,
        store,
        counter,
        config,
        graph=graph,
        conversation_id=session["id"],
        task_generator=MemoryModel(ambiguous=ambiguous),
    )
    assert result["status"] == ("needs_clarification" if ambiguous else "retrieval_only"), result.get("error")
    assert result["rewrite"]["status"] == ("needs_clarification" if ambiguous else "rewritten")
    assert result["conversation_turn_id"]
    if not ambiguous:
        assert (
            result["retrieval"]["search_queries"][0]["query"] == "Which parameters does HTTPException accept?"
        )


def session_for(lab, config=None, title="Chat test"):
    index, store, _, _ = lab
    return store.create_conversation(index.id, title, (config or MemoryConfig()).model_dump(mode="json"))


def add_turn(
    store, session, question="Tell me about HTTPException", answer="It accepts status_code.", **extra
):
    latest = store.load_conversation(session["id"])
    report = {
        "run_id": uuid4().hex,
        "question": question,
        "answer": {"text": answer, "abstained": False},
        "status": "completed",
        **extra,
    }
    return store.append_conversation_turn(session["id"], latest["revision"], report)


def memory_for(lab, session, config, model=None, vectors=None):
    _, store, counter, _ = lab
    ledger = Ledger(store, uuid4().hex)
    ledger.begin("rewrite")
    memory = build_memory(
        "HTTPException parameters",
        store.load_conversation(session["id"]),
        config,
        store,
        counter,
        ledger,
        TrackedEmbedder(vectors, ledger) if vectors else None,
        model,
    )
    return memory, ledger.summary()


@pytest.mark.parametrize(
    "strategy",
    ["none", "buffer", "window", "token_window", "summary", "summary_window", "retrieval", "hybrid"],
)
def test_memory_strategies_are_bounded_and_chat_scoped(lab, strategy):
    config = MemoryConfig(
        strategy=strategy,
        buffer_overflow="trim_oldest",
        window_turns=2,
        recent_turns=1,
        summary_trigger_turns=2,
        max_history_tokens=128,
        max_history_bytes=700,
    )
    session = session_for(lab, config)
    other = session_for(lab, title="Other")
    add_turn(lab[1], other, question="SECRET_OTHER_SESSION")
    for i in range(6):
        add_turn(lab[1], session, question=f"HTTPException question {i}", answer="status_code details " * 30)
    memory, costs = memory_for(lab, session, config, MemoryModel())
    assert memory["tokens_e5"] <= 128 and memory["bytes"] <= 700
    assert "SECRET_OTHER_SESSION" not in json.dumps(memory)
    assert memory["conversation_id"] == session["id"]
    assert bool(memory["entries"]) == (strategy != "none")
    if strategy not in {"summary", "summary_window"}:
        assert costs["requests_attempted"] == 0


def test_summary_reuses_checkpoint_and_records_its_sources(lab):
    config = MemoryConfig(strategy="summary_window", window_turns=2, summary_trigger_turns=2)
    session = session_for(lab, config)
    turns = [add_turn(lab[1], session, question=f"HTTPException {i}") for i in range(6)]
    model = MemoryModel()
    first, costs = memory_for(lab, session, config, model)
    assert costs["requests_attempted"] == 1 and first["summary"]["through_sequence"] == 4
    second, audit = memory_for(lab, session, config, model)
    assert second["summary"] == first["summary"] and audit["requests_attempted"] == 0
    with lab[1].connection() as db:
        artifact = db.execute("SELECT artifact_hash FROM memory_summaries").fetchone()[0]
    stored = json.loads(lab[1].read_bytes(artifact))
    assert stored["source_turn_ids"] == [t["id"] for t in turns[:4]]
    add_turn(lab[1], session, question="A fifth older reference")
    third, audit = memory_for(lab, session, config, model)
    assert third["summary"] == first["summary"] and audit["requests_attempted"] == 0


@pytest.mark.parametrize("mode", ["dense", "hybrid"])
def test_memory_retrieval_embeddings_are_cached_and_do_not_create_chunk_index(lab, mode):
    cfg = MemoryConfig(strategy="retrieval", retrieval_mode=mode)
    session = session_for(lab, cfg)
    add_turn(lab[1], session)
    add_turn(lab[1], session, question="How does BackgroundTasks work?")
    vectors = MemoryVectors()
    first, costs = memory_for(lab, session, cfg, vectors=vectors)
    assert first["entries"] and costs["requests_attempted"] == 2
    second, costs = memory_for(lab, session, cfg, vectors=vectors)
    assert costs["requests_attempted"] == 0 and second["entries"] == first["entries"]
    assert lab[1].load_vector_index(lab[0].id, vectors.config.semantic_hash()) is None


def test_first_turn_skips_rewrite_and_next_query_uses_memory(lab):
    index, store, counter, config = lab
    session = session_for(lab)
    graph = template_graph(index.chunk_config, "conversational")
    model = MemoryModel()
    first = query(
        "Tell me about HTTPException",
        index,
        store,
        counter,
        config,
        graph=graph,
        conversation_id=session["id"],
        task_generator=model,
    )
    assert first["status"] == "retrieval_only" and not model.calls
    assert first["rewrite"]["status"] == "skipped_no_history"
    second = query(
        "And what parameters does it accept?",
        index,
        store,
        counter,
        config,
        graph=graph,
        conversation_id=session["id"],
        task_generator=model,
    )
    assert second["status"] == "retrieval_only" and second["retrieved"]
    assert second["question"] == "And what parameters does it accept?"
    assert second["retrieval"]["search_queries"][0]["query"] == "Which parameters does HTTPException accept?"
    assert second["memory"]["entries"][0]["text"].startswith("User: Tell me about HTTPException")
    assert store.load_conversation(session["id"])["turns"] == 2


def test_rewrite_precedes_multiquery_and_preserves_original(lab):
    from raglab.graphs import Edge, Node

    index, store, counter, config = lab
    session = session_for(lab)
    add_turn(store, session)
    graph = add_rewrite(template_graph(index.chunk_config), RewriteConfig())
    graph = graph.model_copy(
        update={
            "nodes": (*graph.nodes, Node(id="multi_query", type="multi_query")),
            "edges": tuple(
                e for e in graph.edges if not (e.target == "retrieve" and e.target_port == "query")
            )
            + (
                Edge(source="rewrite", source_port="query", target="multi_query", target_port="query"),
                Edge(source="multi_query", source_port="query", target="retrieve", target_port="query"),
            ),
        }
    )
    model = MemoryModel()
    result = query(
        "And its parameters?",
        index,
        store,
        counter,
        config,
        graph=graph,
        conversation_id=session["id"],
        task_generator=model,
    )
    assert result["status"] == "retrieval_only", result.get("error")
    assert model.calls[1][1]["question"] == "Which parameters does HTTPException accept?"
    assert result["question"] == "And its parameters?"
    assert result["retrieval"]["search_queries"][0]["query"] == "Which parameters does HTTPException accept?"


@pytest.mark.parametrize("invented", [False, True])
def test_invalid_rewrite_stops_or_explicitly_uses_original(lab, invented):
    index, store, counter, config = lab
    session = session_for(lab)
    add_turn(store, session)
    model = MemoryModel(invalid=not invented, invented=invented)
    graph = add_rewrite(template_graph(index.chunk_config), RewriteConfig())
    result = query(
        "HTTPException parameters",
        index,
        store,
        counter,
        config,
        graph=graph,
        conversation_id=session["id"],
        task_generator=model,
    )
    assert result["status"] == "failed" and result["pipeline"]["cost_reported_usd"] == 0.0001
    assert store.load_conversation(session["id"])["turns"] == 1
    fallback = add_rewrite(template_graph(index.chunk_config), RewriteConfig(on_error="original"))
    result = query(
        "HTTPException parameters",
        index,
        store,
        counter,
        config,
        graph=fallback,
        conversation_id=session["id"],
        task_generator=model,
    )
    assert result["status"] == "retrieval_only" and result["rewrite"]["status"] == "fallback_original"


def test_ambiguity_requests_clarification_without_search_and_remembers_the_exchange(lab):
    index, store, counter, config = lab
    session = session_for(lab)
    add_turn(store, session)
    result = query(
        "And that?",
        index,
        store,
        counter,
        config,
        graph=template_graph(index.chunk_config, "conversational"),
        conversation_id=session["id"],
        task_generator=MemoryModel(ambiguous=True),
    )
    assert result["status"] == "needs_clarification" and not result["retrieved"]
    assert result["rewrite"]["clarification"] == "A quale classe ti riferisci?"
    turns = store.conversation_turns(session["id"])
    assert turns[-1]["clarification"] == result["rewrite"]["clarification"]


def test_api_sessions_revisions_overrides_and_export(lab):
    index, store, counter, _ = lab
    model = MemoryModel()
    client = TestClient(create_app(store.root, counter=counter, task_generator=model))
    session = client.post("/api/conversations", json={"index_id": index.id}).json()
    response = client.post(
        "/api/query",
        json={
            "question": "HTTPException",
            "generate": False,
            "conversation_id": session["id"],
            "conversation_revision": 0,
            "rewrite": {},
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["conversation_id"] == session["id"]
    assert client.get(f"/api/conversations/{session['id']}").json()["turns"] == 1
    stale = client.post(
        "/api/query",
        json={
            "question": "And its parameters?",
            "generate": False,
            "conversation_id": session["id"],
            "conversation_revision": 0,
            "rewrite": {},
        },
    )
    assert stale.status_code == 409 and not model.calls
    updated = client.post(
        f"/api/conversations/{session['id']}/settings",
        json={"revision": 1, "title": "My memory", "config": {"strategy": "none"}},
    )
    assert updated.status_code == 200 and updated.json()["revision"] == 2
    response = client.post(
        "/api/query",
        json={
            "question": "And its parameters?",
            "generate": False,
            "conversation_id": session["id"],
            "rewrite": {},
        },
    )
    assert response.status_code == 200 and not model.calls
    exported = client.get(f"/api/conversations/{session['id']}/export").json()
    assert len(exported["messages"]) == 2 and exported["title"] == "My memory"


def test_memory_budget_plan_and_stale_revision_block_before_inference(lab):
    index, store, counter, config = lab
    session = session_for(
        lab, MemoryConfig(strategy="retrieval", retrieval_mode="dense", max_embedding_calls=1)
    )
    add_turn(store, session)
    model, vectors = MemoryModel(), MemoryVectors()
    graph = template_graph(index.chunk_config, "conversational")
    planned = memory_plan(store, store.load_conversation(session["id"]), RewriteConfig(), vectors.config)
    assert not planned["within_budget"]
    result = query(
        "And its parameters?",
        index,
        store,
        counter,
        config,
        graph=graph,
        conversation_id=session["id"],
        task_generator=model,
        embedder=vectors,
    )
    assert result["status"] == "blocked_configuration" and not model.calls and not vectors.calls
    with pytest.raises(ValueError, match="has changed"):
        query(
            "And its parameters?",
            index,
            store,
            counter,
            config,
            graph=graph,
            conversation_id=session["id"],
            conversation_revision=0,
            task_generator=model,
        )


def test_memory_assistant_policy_and_index_isolation(lab):
    index, store, counter, config = lab
    session = session_for(lab)
    add_turn(store, session, answer="ASSISTANT_PRIVATE_TEXT")
    snapshot, _ = memory_for(lab, session, MemoryConfig(include_assistant=False))
    assert "ASSISTANT_PRIVATE_TEXT" not in json.dumps(snapshot)
    other_index = index.model_copy(update={"id": "a" * 64})
    store.save_index(other_index)
    with pytest.raises(ValueError, match="another index"):
        query("HTTPException", other_index, store, counter, config, conversation_id=session["id"])


def test_always_rewrite_can_work_without_conversation(lab):
    index, store, counter, config = lab
    model = MemoryModel()
    graph = add_rewrite(template_graph(index.chunk_config), RewriteConfig(mode="always", language="en"))
    result = query(
        "HTTPException parameters?", index, store, counter, config, graph=graph, task_generator=model
    )
    assert result["status"] == "retrieval_only" and result["rewrite"]["status"] == "rewritten"
    assert result["memory"]["conversation_id"] is None and result["pipeline"]["requests_attempted"] == 1


def test_full_buffer_rejects_overflow_before_any_model_call(lab):
    index, store, counter, config = lab
    session = session_for(lab, MemoryConfig(strategy="buffer", max_history_tokens=128))
    for i in range(5):
        add_turn(store, session, question=f"HTTPException {i}", answer="long history " * 100)
    model = MemoryModel()
    result = query(
        "And its parameters?",
        index,
        store,
        counter,
        config,
        graph=template_graph(index.chunk_config, "conversational"),
        conversation_id=session["id"],
        task_generator=model,
    )
    assert result["status"] == "blocked_configuration"
    assert not model.calls and result["pipeline"]["requests_attempted"] == 0


def test_generation_uses_resolved_question_and_never_treats_history_as_document_evidence(lab):
    from raglab.generation import GenerationResult
    from raglab.models import Answer

    index, store, counter, config = lab
    session = session_for(lab)
    add_turn(store, session, answer="HISTORY_UNVERIFIED_SENTINEL")

    class AnswerModel:
        def generate(self, question, context, citations):
            assert question == "Which parameters does HTTPException accept?"
            assert "HISTORY_UNVERIFIED_SENTINEL" not in context
            return GenerationResult(
                answer=Answer(text="Use status_code.", citations=(citations[0],), abstained=False),
                diagnostics={"llm_requests_attempted": 1, "cost": 0.0001},
            )

    result = query(
        "And its parameters?",
        index,
        store,
        counter,
        config,
        graph=template_graph(index.chunk_config, "conversational"),
        conversation_id=session["id"],
        generate=True,
        generator=AnswerModel(),
        task_generator=MemoryModel(),
    )
    assert result["status"] == "completed", result.get("error")
    assert "HISTORY_UNVERIFIED_SENTINEL" not in result["context"]


def test_real_tokenizer_memory_budget_includes_summary_identifiers(lab, real_tokenizer_dir):
    from raglab.chunking import TokenCounter

    counter = TokenCounter(real_tokenizer_dir / "tokenizer.json")
    index, store, _, retrieval = lab
    session = session_for(lab)
    for i in range(5):
        add_turn(store, session, question=f"HTTPException {i} 🧭", answer="dettaglio " * 200)

    class LongSummary(MemoryModel):
        def complete_json(self, system, payload):
            return json.dumps({"summary": "dettaglio 🧭 " * 200}), {
                "llm_requests_attempted": 1,
                "cost": 0.0001,
            }

    snapshot, _ = memory_for(
        (index, store, counter, retrieval),
        session,
        MemoryConfig(
            strategy="summary_window",
            window_turns=1,
            summary_trigger_turns=1,
            max_history_tokens=128,
            max_history_bytes=600,
        ),
        LongSummary(),
    )
    assert snapshot["tokens_e5"] <= 128 and snapshot["bytes"] <= 600
    assert snapshot["truncated"]
