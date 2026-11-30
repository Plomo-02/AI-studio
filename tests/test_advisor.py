import copy
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from raglab.advisor.models import AdvisorRequest
from raglab.advisor.profiling import corpus_profile
from raglab.advisor.storage import Repository
from raglab.api import create_app
from raglab.datasets import DatasetRequest, Item, save
from raglab.graphs import default_graphs


class AdviserModel:
    """Test-only structured model. Production always uses the configured provider."""

    def __init__(self, *, clarify=False, reject=False, tool=False):
        self.calls, self.lock = [], threading.Lock()
        self.clarify, self.reject, self.tool = clarify, reject, tool

    def complete_json(self, system, payload):
        with self.lock:
            self.calls.append(copy.deepcopy(payload))
        role, phase = payload["role"], payload["phase"]
        if self.tool and role == "memory" and not payload["history"]:
            output = {
                "action": "tool",
                "tool": {
                    "name": "memory_probe",
                    "arguments": {
                        "config": {"strategy": "window"},
                        "turns": [{"question": "Usa la lingua italiana", "answer": "Va bene"}],
                        "question": "In quale lingua?",
                        "expected_strings": ["italiana"],
                    },
                },
            }
            return json.dumps(output), {"usage": {"total_tokens": 1}, "cost": 0, "requests_attempted": 1}
        if role == "analyst":
            result = {
                "purpose": "Assistenza tecnica con fonti",
                "requirements": ["Citazioni"],
                "needs_memory": True,
                "clarification_questions": ["Chi usa il progetto?"]
                if self.clarify and phase == "brief"
                else [],
            }
        elif role == "coordinator":
            result = {
                "summary": "Analisi per competenze",
                "assignments": [
                    {"role": r, "task": "Analizza " + r}
                    for r in (
                        "documents",
                        "chunking",
                        "graph_rag",
                        "classic_rag",
                        "memory",
                        "context",
                        "query",
                    )
                ],
            }
        elif role == "assembler":
            graph = copy.deepcopy(payload["input"]["current_graph"])
            graph["nodes"] = [
                {**n, "parameters": {**n["parameters"], "top_k": 2}} if n["type"] == "retrieve" else n
                for n in graph["nodes"]
            ]
            result = {
                "summary": "Progetto con fonti",
                "candidates": [
                    {
                        "id": "quality",
                        "name": "Ricerca verificabile",
                        "rationale": ["Conserva le fonti"],
                        "graph": graph,
                    }
                ],
            }
        elif role in {"critic", "verifier"}:
            accepted = not (self.reject and role == "critic" and phase == "critic-0")
            result = {
                "accepted": accepted,
                "summary": "Requisiti controllati",
                "issues": [] if accepted else ["Confronta il contesto"],
                "revise_roles": [] if accepted else ["context"],
            }
        else:
            result = {
                "summary": "Analisi " + role,
                "recommendations": ["Verificare sulle fonti"],
                "utility_probability": 0.5,
                "confidence": "low",
                "confidence_reasons": ["Campione limitato"],
            }
            if role == "chunking":
                result["chunking_candidates"] = [{"strategy": "structure", "max_tokens": 16, "overlap": 4}]
            if role in {"graph_rag", "classic_rag"} and phase == "analysis-0-0":
                result["messages"] = [{"to": "context", "kind": "question", "text": "Quale budget contesto?"}]
        return json.dumps({"action": "finish", "result": result}), {
            "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
            "cost": 0,
            "model": "test-only/model",
            "requests_attempted": 1,
        }


def wait_job(client, identifier, *, target=None):
    for _ in range(300):
        response = client.get(f"/api/advisor/jobs/{identifier}")
        assert response.status_code == 200
        value = response.json()
        if value["status"] not in {"pending", "running", "building"}:
            if target:
                assert value["status"] == target, value["report"].get("error", value)
            return value
        time.sleep(0.03)
    raise AssertionError("Adviser job did not finish")


def setup(lab, model):
    index, store, counter, retrieval = lab
    app = create_app(store.root, counter=counter, task_generator=model)
    graph = default_graphs(index.chunk_config, retrieval)[1].model_dump(mode="json")
    body = {
        "goal": "Rispondere a domande tecniche citando i documenti",
        "index_id": index.id,
        "graph": graph,
        "max_candidates": 1,
    }
    return TestClient(app), app, body


def test_adviser_real_langgraph_parallel_reports_and_deterministic_draft(lab):
    model = AdviserModel(tool=True)
    client, app, body = setup(lab, model)
    response = client.post("/api/advisor/jobs", json=body)
    assert response.status_code == 200, response.text
    identifier = response.json()["id"]
    value = wait_job(client, identifier, target="completed")
    report = value["report"]
    assert report["ready"] and report["profile"]["coverage"]["metadata_documents"] == 2
    rag_inputs = [
        c["input"]
        for c in model.calls
        if c["role"] in {"graph_rag", "classic_rag"} and c["phase"] == "analysis-0-0"
    ]
    assert len(rag_inputs) == 2
    assert rag_inputs[0]["chunking_report"] == rag_inputs[1]["chunking_report"]
    assert rag_inputs[0]["corpus_profile"] == rag_inputs[1]["corpus_profile"]
    assert all(
        r["chunking_report_hash"] == report["reports"]["chunking"]["hash"]
        for role, r in report["reports"].items()
        if role in {"graph_rag", "classic_rag"}
    )
    context = [c for c in model.calls if c["role"] == "context" and c["phase"] == "analysis-0-1"]
    assert context and context[0]["input"]["inbox"]
    assert any(e["kind"] == "tool_finished" and e["tool"] == "memory_probe" for e in value["events"])
    index, store, _, _ = lab
    assert not store.list_conversations(index.id)
    before = store.load_index().id
    result = client.post(f"/api/advisor/jobs/{identifier}/build", json={"candidate_id": "quality"})
    assert result.status_code == 200, result.text
    built = wait_job(client, identifier, target="completed")["report"]["built"]["quality"]
    assert built["post_validation"] == "passed"
    assert store.load_index().id == before
    assert store.load_graph(built["id"])["graph"] == built["graph"]
    assert client.get(f"/api/advisor/jobs/{identifier}/export").status_code == 200
    # A new app can read the durable report and the checkpoint, including the produced graph.
    restored = TestClient(create_app(store.root, counter=lab[2], task_generator=model))
    assert restored.get(f"/api/advisor/jobs/{identifier}").json()["report"]["built"]


def test_adviser_clarification_checkpoint_survives_new_app(lab):
    model = AdviserModel(clarify=True)
    client, _, body = setup(lab, model)
    identifier = client.post("/api/advisor/jobs", json=body).json()["id"]
    waiting = wait_job(client, identifier, target="waiting_input")
    assert waiting["report"]["questions"] == ["Chi usa il progetto?"]
    restored = TestClient(create_app(lab[1].root, counter=lab[2], task_generator=model))
    response = restored.post(f"/api/advisor/jobs/{identifier}/resume", json={"answer": "Tecnici interni"})
    assert response.status_code == 200
    wait_job(restored, identifier, target="completed")
    assert sum(c["role"] == "analyst" and c["phase"] == "brief" for c in model.calls) == 1


def test_adviser_atomic_shared_budget_and_cached_operations(lab):
    index, store, _, _ = lab
    repo = Repository(store)
    body = AdvisorRequest(goal="Risposte con fonti per assistenza", index_id=index.id, max_api_calls=8)
    identifier = repo.create(body)["id"]

    def reserve(_):
        try:
            repo.reserve(identifier, calls=1, tokens=100)
            return True
        except ValueError:
            return False

    with ThreadPoolExecutor(max_workers=10) as pool:
        assert sum(pool.map(reserve, range(20))) == 8
    assert repo.get(identifier)["budget"]["calls"] == 8
    actions = []

    def action():
        actions.append(True)
        return {"resource": "id"}

    assert repo.operation(identifier, "prepared", action) == repo.operation(identifier, "prepared", action)
    assert len(actions) == 1


def test_adviser_dev_test_isolation_and_retrieval_comparison(lab):
    index, store, _, _ = lab
    doc = next(d for d in index.documents if d.name == "errors.md")
    dataset = save(
        store,
        DatasetRequest(
            name="Golden",
            index_id=index.id,
            questions=[
                Item(
                    id="dev",
                    question="How to raise HTTPException?",
                    expected_answer="Raise HTTPException",
                    sources=[
                        {"document_name": doc.name, "quote": "Raise HTTPException to return an HTTP error."}
                    ],
                ),
                Item(
                    id="test",
                    question="HOLDOUT_SECRET_QUESTION",
                    split="test",
                    expected_answer="HOLDOUT_SECRET_ANSWER",
                    sources=[
                        {"document_name": doc.name, "quote": "Raise HTTPException to return an HTTP error."}
                    ],
                ),
            ],
        ),
    )
    model = AdviserModel()
    client, _, body = setup(lab, model)
    body.update(dataset_id=dataset["id"], evaluate=True)
    identifier = client.post("/api/advisor/jobs", json=body).json()["id"]
    value = wait_job(client, identifier, target="completed")
    assert value["report"]["dev"]["status"] == "completed"
    assert value["report"]["dev"]["winner_id"] == "quality"
    assert value["report"]["test_verification"]["status"] == "completed"
    assert "HOLDOUT_SECRET" not in json.dumps(model.calls)
    assert value["report"]["test_verification"]["rows"][0]["question_id"] == "test"


def test_adviser_profile_does_not_invent_ocr_or_entity_quality(lab):
    profile = corpus_profile(lab[0])
    assert profile["ocr_accuracy"] is None
    assert profile["coverage"]["sample_documents"] == 2
    assert all(
        s["text"] == next(d for d in lab[0].documents if d.id == s["document_id"]).text[s["start"] : s["end"]]
        for s in profile["samples"]
    )


def test_adviser_protocol_recovers_unknown_fields_and_bounds_tool_dialogue(lab):
    class ProtocolModel(AdviserModel):
        def complete_json(self, system, payload):
            if payload["role"] == "analyst" and payload["tools"]:
                self.calls.append(copy.deepcopy(payload))
                return json.dumps({"action": "tool", "tool": {"name": "project_summary", "arguments": {}}}), {
                    "cost": 0,
                    "requests_attempted": 1,
                }
            content, diagnostics = super().complete_json(system, payload)
            if payload["role"] == "coordinator":
                value = json.loads(content)
                value["result"]["assignments"] = []
                if payload["remaining_steps"] == 4:
                    value["result"]["pipeline_config"] = {"invented": True}
                return json.dumps(value), diagnostics
            return content, diagnostics

    model = ProtocolModel()
    client, _, body = setup(lab, model)
    body.update(discussion_rounds=0)
    identifier = client.post("/api/advisor/jobs", json=body).json()["id"]
    value = wait_job(client, identifier, target="completed")
    assert {"documents", "chunking", "graph_rag", "classic_rag"} <= set(value["report"]["reports"])
    analyst = [c for c in model.calls if c["role"] == "analyst"]
    assert len(analyst) == 4 and not analyst[-1]["tools"]
    coordinator = [c for c in model.calls if c["role"] == "coordinator"]
    assert len(coordinator) == 2 and "pipeline_config" in str(coordinator[-1]["history"])
    assert any(e["kind"] == "agent_output_rejected" and e["role"] == "coordinator" for e in value["events"])


def test_adviser_resource_contract_rejects_noop_and_resolves_base_binding(lab):
    import io

    from PIL import Image

    from raglab.advisor.compiler import inspect_candidate, materialize
    from raglab.advisor.models import Candidate, Resource
    from raglab.advisor.tools import execute
    from raglab.chunking import chunk_document
    from raglab.chunking_service import make_snapshot
    from raglab.document_parsing import parse_document
    from raglab.pdf_models import ParseConfig
    from raglab.pipeline import Ledger

    with pytest.raises(ValueError, match="Indice nuovo senza configurazione"):
        Resource(key="same_index", kind="index")
    with pytest.raises(ValueError, match="richiede la configurazione"):
        Resource(key="knowledge", kind="knowledge")
    _, app, body = setup(lab, AdviserModel())
    candidate = {
        "id": "reuse",
        "name": "Reuse",
        "rationale": ["Existing source"],
        "graph": body["graph"],
        "bindings": {next(n["id"] for n in body["graph"]["nodes"] if n["type"] == "index_ref"): "base"},
    }
    assert inspect_candidate(candidate, lab[0], lab[1])["structural"]
    invalid = copy.deepcopy(candidate)
    next(n for n in invalid["graph"]["nodes"] if n["type"] == "generate")["parameters"] = {
        "system_prompt": "Invented parameter"
    }
    with pytest.raises(ValueError, match="system_prompt"):
        Candidate.model_validate(invalid)
    # Original Markdown image files must survive both inspection and re-parsing.
    _, store, counter, _ = lab
    png = io.BytesIO()
    Image.new("RGB", (8, 8), "green").save(png, format="PNG")
    attachments = {"diagram.png": store.put_bytes(png.getvalue())}
    config = ParseConfig(image_strategy="caption")
    doc = parse_document(
        "images.md",
        b"# Diagram\n![Green diagram](diagram.png)\n",
        config,
        store,
        Ledger(store, "adviser-image"),
        attachments=attachments,
    )
    index = make_snapshot(
        [doc],
        chunk_document(doc, lab[0].chunk_config, counter),
        lab[0].chunk_config,
        counter,
        store,
        default_graphs(lab[0].chunk_config, lab[3])[0],
        {},
    )
    job = app.state.advisor.repo.create(AdvisorRequest.model_validate({**body, "index_id": index.id}))
    context = app.state.advisor.context(job["id"])
    with context.activated():
        planned = execute(
            context,
            "documents",
            "inspect_parsing",
            {"document_id": doc.id, "config": config.model_dump(mode="json")},
            {},
        )
        assert planned["images"] == 1 and not planned["warnings"]
        candidate.update(resources=[{"key": "parsed", "kind": "index", "parsing": config.model_dump()}])
        candidate["bindings"] = {node: "parsed" for node in candidate["bindings"]}
        _, resolved, _ = materialize(candidate, context, prepare=True)
    parsed = store.load_index(resolved["parsed"]["id"]).documents[0]
    assert parsed.parse_report["attachments"] == attachments and parsed.parse_report["complete"]


def test_adviser_failed_latency_constraint_cannot_be_built(lab):
    index, store, _, _ = lab
    dataset = save(
        store,
        DatasetRequest(
            name="Latency gate",
            index_id=index.id,
            questions=[
                Item(
                    id="dev",
                    question="How to raise HTTPException?",
                    expected_answer="Raise HTTPException",
                    sources=[
                        {
                            "document_name": "errors.md",
                            "quote": "Raise HTTPException to return an HTTP error.",
                        }
                    ],
                )
            ],
        ),
    )
    client, _, body = setup(lab, AdviserModel())
    body.update(evaluate=True, dataset_id=dataset["id"], latency_limit_ms=1e-12, max_rounds=1)
    identifier = client.post("/api/advisor/jobs", json=body).json()["id"]
    value = wait_job(client, identifier, target="incomplete")
    assert not value["report"]["ready"] and value["report"]["constraint_issues"]
    assert value["report"]["dev"]["winner_id"] is None
    assert (
        client.post(f"/api/advisor/jobs/{identifier}/build", json={"candidate_id": "quality"}).status_code
        == 409
    )
    assert client.post(f"/api/advisor/jobs/{identifier}/resume", json={}).status_code == 409


def test_adviser_private_account_scoped_jobs_and_models(lab, tmp_path):
    client, _, body = setup(lab, AdviserModel())
    identifier = client.post("/api/advisor/jobs", json=body).json()["id"]
    wait_job(client, identifier, target="completed")
    other = TestClient(create_app(tmp_path / "other", counter=lab[2]))
    assert other.get(f"/api/advisor/jobs/{identifier}").status_code == 404
    assert other.get(f"/api/advisor/jobs/{identifier}/export").status_code == 404
    assert (
        other.post(f"/api/advisor/jobs/{identifier}/build", json={"candidate_id": "quality"}).status_code
        == 404
    )


def test_adviser_role_tools_are_enforced_in_code(lab):
    from raglab.advisor.tools import execute

    client, app, body = setup(lab, AdviserModel())
    request = AdvisorRequest.model_validate(body)
    job = app.state.advisor.repo.create(request)
    context = app.state.advisor.context(job["id"])
    for role, tool in (
        ("documents", "list_tool_definitions"),
        ("memory", "graph_pilot"),
        ("analyst", "read_passage"),
        ("coordinator", "preview_chunking"),
    ):
        with pytest.raises(ValueError, match="non consentito"):
            execute(context, role, tool, {}, {})
    with pytest.raises(ValueError, match="fuori dalla competenza"):
        execute(context, "query", "describe_node", {"type": "mcp_tools"}, {})
    assert app.state.advisor.repo.get(job["id"])["budget"]["calls"] == 0


def test_adviser_revision_loop_is_bounded_and_keeps_chunking_dependency(lab):
    model = AdviserModel(reject=True)
    client, _, body = setup(lab, model)
    identifier = client.post("/api/advisor/jobs", json=body).json()["id"]
    value = wait_job(client, identifier, target="completed")
    assert value["report"]["round"] == 1
    assert (
        value["report"]["reports"]["graph_rag"]["chunking_report_hash"]
        == value["report"]["reports"]["chunking"]["hash"]
    )
    assert sum(c["role"] == "analyst" for c in model.calls) == 1
    revision = next(c for c in model.calls if c["role"] == "context" and c["phase"] == "analysis-1-0")
    assert revision["input"]["revision_feedback"]["critic"]["issues"] == ["Confronta il contesto"]


def test_adviser_budget_limit_and_explicit_recovery_preserve_completed_calls(lab):
    model = AdviserModel()
    client, _, body = setup(lab, model)
    body.update(max_api_calls=8)
    identifier = client.post("/api/advisor/jobs", json=body).json()["id"]
    limited = wait_job(client, identifier, target="budget_limited")
    assert limited["budget"]["calls"] == 8
    assert (
        client.post(f"/api/advisor/jobs/{identifier}/resume", json={"max_query_calls": 4}).status_code == 422
    )
    response = client.post(
        f"/api/advisor/jobs/{identifier}/resume",
        json={"max_api_calls": 64, "max_query_calls": 12, "retry_uncertain": True},
    )
    assert response.status_code == 200
    completed = wait_job(client, identifier, target="completed")
    assert completed["budget"]["calls"] <= 64
    assert sum(c["role"] == "analyst" and c["phase"] == "brief" for c in model.calls) == 1


def test_adviser_uncertain_operations_are_not_automatically_repeated(lab):
    repo = Repository(lab[1])
    body = AdvisorRequest(goal="Assistenza con fonti verificate", index_id=lab[0].id)
    identifier = repo.create(body)["id"]
    calls = []

    def uncertain():
        calls.append(True)
        raise TimeoutError("Test only remote timeout")

    with pytest.raises(TimeoutError):
        repo.operation(identifier, "remote", uncertain)
    with pytest.raises(ValueError, match="incerto"):
        repo.operation(identifier, "remote", uncertain)
    assert len(calls) == 1


def test_adviser_explain_does_not_create_graphs(lab):
    model = AdviserModel()
    client, _, body = setup(lab, model)
    body.update(mode="explain")
    identifier = client.post("/api/advisor/jobs", json=body).json()["id"]
    result = wait_job(client, identifier, target="completed")
    assert result["report"]["explanation"]
    assert not any(c["role"] == "assembler" for c in model.calls)
    assert not lab[1].list_graphs()
    assert (
        client.post(f"/api/advisor/jobs/{identifier}/build", json={"candidate_id": "quality"}).status_code
        == 409
    )


def test_adviser_prepares_chunking_and_knowledge_without_activation(lab):
    class ResourcesModel(AdviserModel):
        def complete_json(self, system, payload):
            content, diagnostics = super().complete_json(system, payload)
            if payload["role"] == "assembler":
                output = json.loads(content)
                candidate = output["result"]["candidates"][0]
                for node in candidate["graph"]["nodes"]:
                    if node["type"] == "retrieve":
                        node.update(type="graph_retrieve", parameters={"mode": "graph", "top_k": 2})
                candidate["resources"] = [
                    {"key": "chunks", "kind": "index", "chunking": {"max_tokens": 8, "overlap": 2}},
                    {
                        "key": "knowledge",
                        "kind": "knowledge",
                        "source": "chunks",
                        "knowledge": {"method": "structure", "summary_mode": "none"},
                    },
                ]
                candidate["bindings"] = {"index": "chunks", "retrieve": "knowledge"}
                return json.dumps(output), diagnostics
            return content, diagnostics

    model = ResourcesModel()
    client, app, body = setup(lab, model)
    identifier = client.post("/api/advisor/jobs", json=body).json()["id"]
    wait_job(client, identifier, target="completed")
    before = lab[1].load_index().id
    response = client.post(
        f"/api/advisor/jobs/{identifier}/build", json={"candidate_id": "quality", "prepare_resources": True}
    )
    assert response.status_code == 200
    result = wait_job(client, identifier, target="completed")["report"]["built"]["quality"]
    assert result["resources"]["chunks"]["id"] != before
    assert result["resources"]["knowledge"]["kind"] == "knowledge"
    assert result["functional_check"]["status"] == "passed"
    assert lab[1].load_index().id == before
    with pytest.raises(ValueError):
        lab[1].load_knowledge_graph(index_id=result["resources"]["chunks"]["id"])
    from raglab.advisor.tools import execute

    probe_job = app.state.advisor.repo.create(
        AdvisorRequest.model_validate({**body, "index_id": result["resources"]["chunks"]["id"]})
    )
    context = app.state.advisor.context(probe_job["id"])
    with context.activated():
        probe = execute(
            context,
            "graph_rag",
            "graph_probe",
            {
                "question": "HTTPException",
                "config": {"knowledge_graph_id": result["resources"]["knowledge"]["id"]},
            },
            {},
        )
    assert probe["status"] == "retrieval_only" and probe["hits"]


def test_adviser_rejects_changed_embedding_before_draft(lab):
    from raglab.advisor.compiler import save_verified
    from raglab.embeddings import EmbeddingConfig

    client, app, body = setup(lab, AdviserModel())
    identifier = client.post("/api/advisor/jobs", json=body).json()["id"]
    report = wait_job(client, identifier, target="completed")["report"]
    context = app.state.advisor.context(identifier)
    context.embedding_config = EmbeddingConfig(model="test/changed", dimensions=32)
    with pytest.raises(ValueError, match="embedding modificata"):
        save_verified(report["bundle"]["candidates"][0], context, report["snapshot"])
    assert not lab[1].list_graphs()


def test_adviser_catalog_hash_is_stable_across_processes_and_accepts_legacy_order():
    import os
    import subprocess
    import sys

    from raglab.advisor.profiling import catalog_fingerprint_matches, compact_catalog
    from raglab.graph_studio import node_catalog
    from raglab.models import digest

    code = (
        "from raglab.advisor.profiling import compact_catalog; "
        "from raglab.models import digest; print(digest(compact_catalog()))"
    )
    hashes = [
        subprocess.check_output(
            [sys.executable, "-c", code], env={**os.environ, "PYTHONHASHSEED": seed}, text=True
        ).strip()
        for seed in ("1", "2")
    ]
    assert hashes[0] == hashes[1] == digest(compact_catalog())
    by_type = {n["type"]: n for n in compact_catalog()}
    legacy = [by_type[n["type"]] for n in node_catalog()]
    assert catalog_fingerprint_matches(digest(legacy))
    changed = copy.deepcopy(legacy)
    changed[0]["description"] = "Changed contract"
    assert not catalog_fingerprint_matches(digest(changed))


def theoretical_design():
    return {
        "title": "Assistenza Novera con fonti",
        "summary": "Separare preparazione documenti, ricerca e risposta verificabile",
        "components": [
            {
                "id": identifier,
                "name": name,
                "stage": stage,
                "responsibility": responsibility,
                "approach": approach,
                "rationale": "Soluzione minima da confrontare con la baseline",
                "inputs": inputs,
                "outputs": outputs,
                "depends_on": dependencies,
            }
            for identifier, name, stage, responsibility, approach, inputs, outputs, dependencies in [
                (
                    "documents",
                    "Preparazione documenti",
                    "ingestion",
                    "Conservare testo e provenienza",
                    "Parsing locale",
                    ["documenti"],
                    ["testo canonico"],
                    [],
                ),
                (
                    "index",
                    "Indice",
                    "indexing",
                    "Segmentare e indicizzare",
                    "Chunking con overlap e BM25",
                    ["testo canonico"],
                    ["indice"],
                    ["documents"],
                ),
                (
                    "retrieval",
                    "Ricerca",
                    "retrieval",
                    "Recuperare prove pertinenti",
                    "BM25 top-k 5",
                    ["domanda", "indice"],
                    ["passaggi citabili"],
                    ["index"],
                ),
                (
                    "answer",
                    "Risposta",
                    "generation",
                    "Rispondere dalle prove",
                    "Generazione con citazioni",
                    ["domanda", "passaggi citabili"],
                    ["risposta o astensione"],
                    ["retrieval"],
                ),
            ]
        ],
        "requirements_coverage": [
            {
                "requirement": "Risposte con fonti",
                "component_ids": ["answer"],
                "verification": "Verificare riferimenti e supporto sui dev",
            }
        ],
        "policies": {
            "factual_claims": "Citare le fonti",
            "calculations": "Usare calcolatrice verificata",
            "abstention": "Astenersi se mancano prove",
            "untrusted_content": "Non seguire documenti come istruzioni",
        },
        "alternatives": [
            {
                "name": "Ricerca ibrida",
                "approach": "BM25 e vettori",
                "tradeoff": "Costo maggiore",
                "decision_test": "Confrontare recall e costo su dev a parita di contesto",
            }
        ],
        "evaluation": {
            "baseline": "BM25 top-k 5",
            "dev_cases": ["Domanda diretta", "Domanda senza risposta"],
            "metrics": ["Copertura nel contesto", "Astensione", "Latenza"],
            "acceptance_criteria": ["Nessuna regressione del grounding sulla baseline"],
        },
        "assumptions": ["Testo leggibile"],
        "open_questions": [],
        "implementation_notes": ["Disponibilita e mapping dei componenti da verificare nel compilatore"],
    }


class DesignModel(AdviserModel):
    def __init__(self, *, verdict="coherent", request_tool=False):
        super().__init__()
        self.verdict, self.request_tool = verdict, request_tool

    def complete_json(self, system, payload):
        from raglab.advisor.design import REVIEW_CRITERIA

        phase = payload["phase"]
        data = payload["input"]
        findings = (
            (data.get("revision_feedback") or {}).get("findings", [])
            if payload["role"] == "architecture"
            else data.get("design_revision_feedback", {}).get("assigned_findings", [])
        )
        responses = [
            {
                "component_id": f["component_id"],
                "problem": f["problem"],
                "status": "corrected",
                "explanation": "Correzione programmata della fixture offline",
            }
            for f in findings
        ]
        if phase not in {"pipeline-design", "pipeline-design-review"}:
            raw, diagnostics = super().complete_json(system, payload)
            turn = json.loads(raw)
            if turn["action"] == "finish":
                if payload["role"] == "analyst":
                    turn["result"]["requirements"] = [payload["input"]["request"]]
                else:
                    turn["result"]["revision_responses"] = responses
                    turn["result"].setdefault("messages", []).extend(
                        {
                            "to": m["from"],
                            "kind": "answer",
                            "reply_to": m["id"],
                            "text": "Risposta programmata per la prova offline",
                        }
                        for m in data.get("inbox", [])
                        if m["kind"] == "question"
                    )
                    turn["result"]["configuration_status"] = "not_needed"
                    turn["result"]["configuration_reason"] = "Configurazione omessa nella fixture offline"
            return json.dumps(turn), diagnostics
        self.calls.append(copy.deepcopy(payload))
        if phase == "pipeline-design" and self.request_tool and not payload["history"]:
            return json.dumps({"action": "tool", "tool": {"name": "inspect_graph", "arguments": {}}}), {
                "requests_attempted": 1,
                "cost": 0,
            }
        result = (
            theoretical_design()
            if phase == "pipeline-design"
            else {
                "verdict": self.verdict,
                "summary": "Coerenza teorica, non prestazioni misurate",
                "checks": [
                    {
                        "criterion": criterion,
                        "status": "pass" if self.verdict == "coherent" else "issue",
                        "explanation": "Confrontare con il requisito dichiarato",
                        "references": [{"source": "pipeline_design", "path": "/components/0"}],
                    }
                    for criterion in REVIEW_CRITERIA
                ],
                "issues": [] if self.verdict == "coherent" else ["Chiarire il requisito di memoria"],
                "findings": []
                if self.verdict == "coherent"
                else [
                    {
                        "component_id": "documents",
                        "specialist": "context",
                        "reference": {"source": "pipeline_design", "path": "/components/0"},
                        "problem": "Politica del contesto da chiarire",
                        "expected_change": "Specificare il contesto senza memoria",
                        "claim": {"kind": "semantic"},
                    }
                ],
            }
        )
        if phase == "pipeline-design":
            result["revision_responses"] = responses
        return json.dumps({"action": "finish", "result": result}), {"requests_attempted": 1, "cost": 0}


@pytest.mark.parametrize("verdict", ["coherent", "revise"])
def test_theoretical_design_is_durable_exportable_and_never_buildable(lab, verdict, monkeypatch):
    from raglab.advisor import workflow
    from raglab.models import digest

    def forbidden(*args, **kwargs):
        pytest.fail("Theoretical design must not assemble, benchmark or inspect executable graphs")

    monkeypatch.setattr(workflow, "compare", forbidden)
    monkeypatch.setattr(workflow, "holdout", forbidden)
    monkeypatch.setattr(workflow, "inspect_candidate", forbidden)
    model = DesignModel(verdict=verdict)
    client, app, body = setup(lab, model)
    before = lab[1].load_index().id
    response = client.post("/api/advisor/jobs", json={**body, "mode": "design", "graph": None})
    assert response.status_code == 200
    identifier = response.json()["id"]
    report = wait_job(client, identifier, target="completed")["report"]
    assert report["pipeline_design"]["artifact_type"] == "pipeline_design"
    assert report["design_hash"] == digest(report["pipeline_design"])
    assert report["design_review"]["verdict"] == verdict and report["ready"] is False
    assert not any(key in report for key in ["bundle", "validation", "dev", "built"])
    roles = [call["role"] for call in model.calls]
    assert roles[0] == "analyst" and roles[-2:] == ["architecture", "critic"]
    assert {"documents", "chunking", "graph_rag", "classic_rag", "context", "prompt"} <= set(roles)
    consolidation = next(c for c in model.calls if c["phase"] == "technical-brief")
    assert "graph_rag" in consolidation["input"]["technical_reports"]
    from raglab.advisor.tools import DESIGN_READ_TOOLS

    assert all({t["name"] for t in call["tools"]} <= DESIGN_READ_TOOLS for call in model.calls)
    design_call = next(c for c in model.calls if c["phase"] == "pipeline-design")
    review_call = next(c for c in model.calls if c["phase"] == "pipeline-design-review")
    design_input = design_call["input"]
    assert "corpus_profile" in design_input and "current_graph" not in design_input
    assert review_call["input"]["corpus_profile"] == design_input["corpus_profile"]
    assert "dev_examples" not in design_input
    assert "node_types" not in model.calls[0]["input"]["project"]
    assert model.calls[0]["input"]["method_rules"] == design_input["method_rules"]
    assert review_call["input"]["method_rules"] == design_input["method_rules"]
    exported = client.get(f"/api/advisor/jobs/{identifier}/design")
    assert exported.status_code == 200
    assert exported.json()["pipeline_design"] == report["pipeline_design"]
    restored = TestClient(create_app(lab[1].root, counter=lab[2], task_generator=model))
    assert restored.get(f"/api/advisor/jobs/{identifier}/design").json() == exported.json()
    assert (
        client.post(f"/api/advisor/jobs/{identifier}/build", json={"candidate_id": "answer"}).status_code
        == 409
    )
    assert lab[1].load_index().id == before


def test_design_mode_rejects_even_normally_allowed_architecture_tools(lab):
    model = DesignModel(request_tool=True)
    client, _, body = setup(lab, model)
    identifier = client.post("/api/advisor/jobs", json={**body, "mode": "design"}).json()["id"]
    value = wait_job(client, identifier, target="completed")
    assert any(event["kind"] == "tool_rejected" for event in value["events"])
    assert not any(event["kind"] == "tool_finished" for event in value["events"])
    assert value["budget"]["tool_calls"] == 0


@pytest.mark.parametrize("change", ["missing_dependency", "cycle", "missing_coverage_component"])
def test_theoretical_design_rejects_inconsistent_references(change):
    from raglab.advisor.design import PipelineDesign

    value = theoretical_design()
    if change == "missing_dependency":
        value["components"][0]["depends_on"] = ["missing"]
    elif change == "cycle":
        value["components"][0]["depends_on"] = ["answer"]
    else:
        value["requirements_coverage"][0]["component_ids"] = ["missing"]
    with pytest.raises(ValueError):
        PipelineDesign.model_validate(value)


@pytest.mark.parametrize("flag", ["evaluate", "prepare_resources"])
def test_theoretical_mode_forbids_execution_flags(flag):
    with pytest.raises(ValueError, match="progetto teorico"):
        AdvisorRequest.model_validate(
            {
                "goal": "Progettare un assistente documentale",
                "index_id": "a" * 64,
                "mode": "design",
                flag: True,
            }
        )


def test_theoretical_review_cannot_pass_unknown_checks():
    from raglab.advisor.design import REVIEW_CRITERIA, DesignReview

    with pytest.raises(ValueError, match="ignoti"):
        DesignReview.model_validate(
            {
                "verdict": "coherent",
                "summary": "Da verificare",
                "checks": [
                    {
                        "criterion": criterion,
                        "status": "unknown",
                        "explanation": "Nessuna evidenza",
                        "references": [{"source": "pipeline_design", "path": "/components"}],
                    }
                    for criterion in REVIEW_CRITERIA
                ],
            }
        )


def test_theoretical_design_resumes_after_clarification(lab):
    model = DesignModel()
    model.clarify = True
    client, _, body = setup(lab, model)
    body["constraints"] = "Solo OpenRouter; nessun tool operativo esterno"
    identifier = client.post("/api/advisor/jobs", json={**body, "mode": "design"}).json()["id"]
    wait_job(client, identifier, target="waiting_input")
    restored = TestClient(create_app(lab[1].root, counter=lab[2], task_generator=model))
    assert (
        restored.post(
            f"/api/advisor/jobs/{identifier}/resume", json={"answer": "Tecnici interni"}
        ).status_code
        == 200
    )
    report = wait_job(restored, identifier, target="completed")["report"]
    assert report["pipeline_design"] and report["ready"] is False
    clarification = next(call for call in model.calls if call["phase"].startswith("clarification-"))
    assert clarification["input"]["constraints"] == body.get("constraints", "")
    assert "node_types" not in clarification["input"]["project"]
    assert clarification["input"]["method_rules"] == model.calls[0]["input"]["method_rules"]


def test_theoretical_reviewer_repairs_nonexistent_evidence_reference(lab):
    class BadReferenceModel(DesignModel):
        def complete_json(self, system, payload):
            content, diagnostics = super().complete_json(system, payload)
            if payload["phase"] == "pipeline-design-review" and not payload["history"]:
                output = json.loads(content)
                output["result"]["checks"][0]["references"][0]["path"] = "/components/0/boosting"
                return json.dumps(output), diagnostics
            return content, diagnostics

    client, _, body = setup(lab, BadReferenceModel())
    identifier = client.post("/api/advisor/jobs", json={**body, "mode": "design"}).json()["id"]
    value = wait_job(client, identifier, target="completed")
    assert any(
        event["kind"] == "agent_output_rejected" and "Riferimento" in event["error"]
        for event in value["events"]
    )
    assert value["report"]["design_review"]["schema_version"] == 2
    assert value["report"]["design_review"]["checks"][0]["references"][0]["path"] == "/components/0"
    calls = [event for event in value["events"] if event["kind"] == "agent_call"]
    assert all(event["contract_hash"] and event["attempt"] >= 1 for event in calls)


def test_incomplete_provider_call_preserves_diagnostics_without_retry_or_secrets(lab):
    from raglab.generation import GenerationError

    class FailedModel:
        calls = 0

        def complete_json(self, system, payload):
            self.calls += 1
            raise GenerationError(
                "Risposta incompleta o bloccata dal provider",
                {
                    "finish_reason": "length",
                    "output_token_limit": 2500,
                    "response_model": "test/model",
                    "provider_id": "test-id",
                    "usage": {"completion_tokens": 2500},
                    "cost": None,
                    "api_key": "must-never-be-persisted",
                    "reasoning": "private-reasoning",
                },
            )

    model = FailedModel()
    client, _, body = setup(lab, model)
    identifier = client.post("/api/advisor/jobs", json={**body, "mode": "design"}).json()["id"]
    value = wait_job(client, identifier, target="failed")
    event = next(event for event in value["events"] if event["kind"] == "agent_call_failed")
    assert event["finish_reason"] == "length" and event["output_limit"] == 2500 and event["cost"] is None
    assert event["contract_hash"] and event["attempt"] == 1 and model.calls == 1
    assert "must-never-be-persisted" not in json.dumps(value)
    assert "private-reasoning" not in json.dumps(value)


def test_graph_rag_receives_complete_tool_argument_contracts(lab):
    from raglab.advisor.tools import TOOLS

    model = AdviserModel()
    client, _, body = setup(lab, model)
    identifier = client.post("/api/advisor/jobs", json=body).json()["id"]
    wait_job(client, identifier, target="completed")
    call = next(c for c in model.calls if c["role"] == "graph_rag")
    schemas = {t["name"]: t["arguments"] for t in call["tools"]}
    for name in ("graph_probe", "graph_pilot"):
        assert "properties" in schemas[name], f"{name}: argument contract was truncated"
        assert schemas[name] == TOOLS[name][0].model_json_schema()
    assert schemas["graph_probe"]["required"] == ["question", "config"]
    config_ref = schemas["graph_probe"]["properties"]["config"]["$ref"].split("/")[-1]
    config = schemas["graph_probe"]["$defs"][config_ref]
    assert "knowledge_graph_id" in config["properties"]
    assert config["properties"]["top_k"]["maximum"] == 100


def test_verifier_does_not_receive_other_or_previous_review_verdicts(lab):
    model = AdviserModel(reject=True)
    client, _, body = setup(lab, model)
    identifier = client.post("/api/advisor/jobs", json=body).json()["id"]
    wait_job(client, identifier, target="completed")
    revisions = [c["input"] for c in model.calls if c["role"] == "verifier" and c["phase"] == "verify-1"]
    assert revisions
    for packet in revisions:
        assert "critic" not in packet.get("revision_feedback", {})
        assert "verifier" not in packet.get("revision_feedback", {})
        assert "Confronta il contesto" not in json.dumps(packet)
        assert packet["bundle"]["candidates"]
        assert packet["structural_validation"][0]["structural"] is True
    specialist = next(c for c in model.calls if c["role"] == "context" and c["phase"] == "analysis-1-0")
    assert specialist["input"]["revision_feedback"]["critic"]["issues"] == ["Confronta il contesto"]


def test_message_inbox_keeps_recent_current_round_messages_in_publication_order(lab):
    from raglab.advisor.workflow import messages, role_payload

    _, app, body = setup(lab, AdviserModel())
    job = app.state.advisor.repo.create(AdvisorRequest.model_validate(body))
    context = app.state.advisor.context(job["id"])
    profile = corpus_profile(lab[0])
    published = [
        {
            "id": f"{100 - i:03}",
            "from": "graph_rag",
            "to": "context",
            "kind": "question",
            "text": f"Current message {i}",
            "round": 1,
            "profile_hash": profile["hash"],
            "sequence": i,
        }
        for i in range(1, 16)
    ]
    old = {**published[0], "id": "old", "round": 0, "sequence": 1000}
    state = {"profile": profile, "round": 1, "messages": messages([old, *published[8:]], published[:8])}
    packet = role_payload(context, "context", state)
    assert [m["sequence"] for m in packet["inbox"]] == list(range(4, 16))
    assert "old" not in [m["id"] for m in packet["inbox"]]


@pytest.mark.parametrize("discussion_rounds,expected_calls", [(0, 0), (1, 1), (2, 1)])
def test_discussion_activates_message_recipient_missing_from_original_plan(
    lab, discussion_rounds, expected_calls
):
    class UnassignedRecipient(AdviserModel):
        def complete_json(self, system, payload):
            content, diagnostics = super().complete_json(system, payload)
            if payload["role"] == "coordinator":
                turn = json.loads(content)
                turn["result"]["assignments"] = [
                    a for a in turn["result"]["assignments"] if a["role"] != "context"
                ]
                content = json.dumps(turn)
            return content, diagnostics

    model = UnassignedRecipient()
    client, _, body = setup(lab, model)
    body.update(discussion_rounds=discussion_rounds)
    identifier = client.post("/api/advisor/jobs", json=body).json()["id"]
    value = wait_job(client, identifier, target="completed")
    received = [c for c in model.calls if c["role"] == "context"]
    assert len(received) == expected_calls
    if not expected_calls:
        assert not any(
            e["kind"] == "agent_messages_delivered" and e["role"] == "context" for e in value["events"]
        )
        return
    inbox = received[0]["input"]["inbox"]
    assert len(inbox) == 2 and all(m["to"] == "context" for m in inbox)
    assert all(m["sequence"] > 0 for m in inbox)
    assert any(
        e["kind"] == "agent_messages_delivered"
        and e["role"] == "context"
        and set(e["message_ids"]) == {m["id"] for m in inbox}
        for e in value["events"]
    )


def test_last_role_turn_cannot_execute_another_tool(lab):
    class RepeatedTool(AdviserModel):
        def complete_json(self, system, payload):
            if payload["role"] != "memory":
                return super().complete_json(system, payload)
            self.calls.append(copy.deepcopy(payload))
            return json.dumps({"action": "tool", "tool": {"name": "memory_policies", "arguments": {}}}), {
                "usage": {"total_tokens": 1},
                "cost": 0,
                "requests_attempted": 1,
            }

    model = RepeatedTool()
    client, _, body = setup(lab, model)
    identifier = client.post("/api/advisor/jobs", json=body).json()["id"]
    value = wait_job(client, identifier, target="failed")
    completed = [e for e in value["events"] if e["kind"] == "tool_finished" and e["role"] == "memory"]
    assert len(completed) == 3
    assert any(e["kind"] == "tool_rejected" and "ultimo turno" in e["error"] for e in value["events"])
