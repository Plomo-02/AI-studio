"""Offline proofs: complete domain contracts, read-only consultation and lossless compilation."""

import copy
import json

import pytest
from test_advisor import DesignModel, setup, theoretical_design, wait_job

from raglab.advisor.compiler import verify_specialist_preservation
from raglab.advisor.models import AdvisorRequest, Candidate, ExpertReport
from raglab.advisor.specifications import GraphRAGSpecification, knowledge_contracts
from raglab.advisor.tools import definitions, execute
from raglab.graph_studio import node_catalog
from raglab.graphs import Graph, default_graphs
from raglab.knowledge.agent import GraphAgentConfig
from raglab.knowledge.models import BuildConfig, GraphRetrievalConfig
from raglab.models import ChunkConfig, RetrievalConfig, digest
from raglab.pipeline_models import ContextConfig, GenerateConfig


def graph_spec(*, planner=False):
    return {
        "id": "graph_choice",
        "rationale": "Relazioni esplicite da confrontare con BM25",
        "build": BuildConfig(method="cooccurrence").model_dump(mode="json"),
        "retrieval": GraphRetrievalConfig(top_k=7, traversal="weighted").model_dump(mode="json"),
        "planner": GraphAgentConfig(allowed_seed_modes=("lexical",)).model_dump(mode="json")
        if planner
        else None,
    }


class CompilableModel(DesignModel):
    def __init__(self, template="graphrag", *, verdict="coherent", tool=None):
        super().__init__(verdict=verdict)
        self.template, self.schema_tool = template, tool

    def complete_json(self, system, payload):
        phase, role = payload["phase"], payload["role"]
        if role == "graph_rag" and self.schema_tool and not payload["history"]:
            self.calls.append(copy.deepcopy(payload))
            return json.dumps({"action": "tool", "tool": self.schema_tool}), {"cost": 0}
        raw, diagnostics = super().complete_json(system, payload)
        turn = json.loads(raw)
        result = turn["result"]
        if role == "graph_rag":
            result["graph_rag_candidates"] = [graph_spec(planner=self.template == "agent_graphrag")]
        if role == "classic_rag":
            result["retrieval_candidates"] = [
                {
                    "id": "lexical_choice",
                    "config": RetrievalConfig(top_k=7, candidate_k=23, min_score=0.1).model_dump(mode="json"),
                }
            ]
        if role == "context":
            result["context_candidates"] = [
                {"id": "context_choice", "config": {"context_tokens": 1700, "evidence_top_k": None}}
            ]
        if role == "prompt":
            result["generation_candidates"] = [
                {
                    "id": "generation_choice",
                    "config": GenerateConfig(max_output_tokens=512).model_dump(mode="json"),
                }
            ]
        if phase == "pipeline-design":
            design = theoretical_design()
            design["components"].insert(
                -1,
                {
                    "id": "context",
                    "name": "Contesto",
                    "stage": "context",
                    "responsibility": "Preparare evidenze",
                    "approach": "Budget esplicito",
                    "rationale": "Controllare testo inviato",
                    "inputs": ["evidenze"],
                    "outputs": ["contesto"],
                    "depends_on": ["retrieval"],
                },
            )
            design["components"][-1]["depends_on"] = ["context"]
            mapping = [
                {"component_id": "documents", "target": "base_index", "explanation": "Riusa fonti esistenti"},
                {"component_id": "index", "target": "base_index", "explanation": "Riusa chunking esistente"},
                *[
                    {"component_id": key, "target": target, "explanation": "Configurazione dello specialista"}
                    for key, target in (
                        ("retrieval", "retrieval"),
                        ("context", "context"),
                        ("answer", "generation"),
                    )
                ],
            ]
            if self.template != "baseline":
                design["components"].insert(
                    2,
                    {
                        "id": "knowledge",
                        "name": "KG",
                        "stage": "indexing",
                        "responsibility": "Estrazione",
                        "approach": "Co-occorrenze",
                        "rationale": "Ipotesi da misurare",
                        "inputs": ["indice"],
                        "outputs": ["KG"],
                        "depends_on": ["index"],
                    },
                )
                mapping.append(
                    {
                        "component_id": "knowledge",
                        "target": "knowledge_build",
                        "explanation": "Nuovo KG sullo stesso indice",
                    }
                )
            if self.template == "agent_graphrag":
                design["components"].insert(
                    3,
                    {
                        "id": "planner",
                        "name": "Planner",
                        "stage": "query",
                        "responsibility": "Pianifica",
                        "approach": "Decisione singola",
                        "rationale": "Adattamento limitato",
                        "inputs": ["domanda"],
                        "outputs": ["piano"],
                        "depends_on": ["knowledge"],
                    },
                )
                mapping.append(
                    {
                        "component_id": "planner",
                        "target": "planner",
                        "explanation": "Policy dello specialista",
                    }
                )
            design["flowgraph_recipe"] = {
                "schema_version": 2,
                "index_selection": {"mode": "reuse"},
                "template": self.template,
                "retrieval_spec": "lexical_choice" if self.template == "baseline" else "graph_choice",
                "context_spec": "context_choice",
                "generation_spec": "generation_choice",
                "component_mapping": mapping,
            }
            turn["result"] = design
        return json.dumps(turn), diagnostics


def run_design(lab, model):
    client, app, body = setup(lab, model)
    identifier = client.post(
        "/api/advisor/jobs", json={**body, "mode": "design", "discussion_rounds": 0}
    ).json()["id"]
    value = wait_job(client, identifier, target="completed")
    return client, app, identifier, value


def test_context_contract_migrates_saved_graph_without_changing_execution(lab):
    from raglab.embeddings import EmbeddingConfig
    from raglab.graph_studio import execution_plan
    from raglab.service import query

    index, store, counter, _ = lab
    clean = default_graphs(ChunkConfig(), RetrievalConfig(context_tokens=1800))[1]
    raw = clean.model_dump(mode="json")
    next(n for n in raw["nodes"] if n["type"] == "context")["parameters"].update(
        mode="dense", top_k=1, filters={"name": "not-a-document"}
    )
    legacy = Graph.model_validate(raw)
    assert legacy.semantic_hash() == clean.semantic_hash()
    assert legacy.context_compatibility[0].ignored_parameters["mode"] == "dense"
    assert Graph.model_validate_json(legacy.model_dump_json()) == legacy
    assert next(n for n in legacy.nodes if n.type == "context").parameters == {
        "context_tokens": 1800,
        "evidence_top_k": None,
    }
    plan = execution_plan(legacy, index, store, EmbeddingConfig(), generate=False)
    assert plan["can_run"] and any("senza effetto" in warning for warning in plan["warnings"])
    results = [
        query("FastAPI", index, store, counter, RetrievalConfig(), graph=g, generate=False)
        for g in (clean, legacy)
    ]
    assert results[0]["retrieved"] == results[1]["retrieved"]
    assert results[0]["context"] == results[1]["context"]
    schema = next(n["schema"] for n in node_catalog() if n["type"] == "context")
    assert (
        set(schema["properties"]) == {"context_tokens", "evidence_top_k"}
        and schema["additionalProperties"] is False
    )
    with pytest.raises(ValueError):
        ContextConfig(mode="dense")
    raw["nodes"][-2]["parameters"]["invented_parameter"] = True
    with pytest.raises(ValueError):
        Graph.model_validate(raw)


@pytest.mark.parametrize("field", ["build", "retrieval", "planner"])
def test_graph_specification_requires_all_parameters(field):
    spec = graph_spec(planner=True)
    spec[field].pop(next(iter(spec[field])))
    with pytest.raises(ValueError, match="incompleta"):
        GraphRAGSpecification.model_validate(spec)


def test_graph_specification_rejects_missing_or_ambiguous_resource():
    spec = graph_spec()
    spec["build"] = None
    with pytest.raises(ValueError, match="KG esistente"):
        GraphRAGSpecification.model_validate(spec)
    spec["build"] = BuildConfig().model_dump(mode="json")
    spec["retrieval"]["knowledge_graph_id"] = "a" * 64
    with pytest.raises(ValueError, match="KG esistente"):
        GraphRAGSpecification.model_validate(spec)


def test_domain_ownership_is_enforced():
    from raglab.advisor.specifications import check_specialist_report

    report = ExpertReport(summary="Specifiche complete", graph_rag_candidates=[graph_spec()]).model_dump()
    with pytest.raises(ValueError, match="riservata"):
        check_specialist_report("context", report)
    check_specialist_report("graph_rag", report)


@pytest.mark.parametrize(
    ("role", "owned_field"),
    [
        ("documents", "parsing_candidates"),
        ("chunking", "chunking_candidates"),
        ("memory", "memory_candidates"),
        ("graph_rag", "graph_rag_candidates"),
        ("classic_rag", "retrieval_candidates"),
        ("context", "context_candidates"),
        ("prompt", "generation_candidates"),
        ("rag_supervisor", None),
    ],
)
def test_specialist_receives_only_owned_configuration_fields(role, owned_field):
    from raglab.advisor.runtime import role_result_contract
    from raglab.advisor.specifications import SPECIFICATION_OWNERS, check_specialist_report

    schema, example = role_result_contract(role, ExpertReport)
    exposed = set(schema["properties"]) & set(SPECIFICATION_OWNERS)
    assert exposed == ({owned_field} if owned_field else set())
    assert set(example) & set(SPECIFICATION_OWNERS) == exposed
    assert schema["additionalProperties"] is False
    for field, owner in SPECIFICATION_OWNERS.items():
        if owner != role:
            with pytest.raises(ValueError, match="riservata"):
                check_specialist_report(role, {field: [{"id": "candidate"}]})


def test_graph_tools_are_domain_scoped_and_design_execution_is_blocked(lab):
    model = DesignModel()
    client, app, body = setup(lab, model)
    job = app.state.advisor.repo.create(AdvisorRequest.model_validate({**body, "mode": "design"}))
    context = app.state.advisor.context(job["id"])
    names = {t["name"] for t in definitions("graph_rag", "design")}
    assert {"describe_node", "describe_knowledge_schemas", "list_resources"} <= names
    assert not names & {"graph_pilot", "graph_probe"}
    result = execute(context, "graph_rag", "describe_knowledge_schemas", {}, {})
    assert result == knowledge_contracts()
    for key, model_type in (
        ("build", BuildConfig),
        ("retrieval", GraphRetrievalConfig),
        ("planner", GraphAgentConfig),
    ):
        assert set(result["schemas"][key]["properties"]) == set(model_type.model_fields)
        assert set(result["field_conditions"][key]) == set(model_type.model_fields)
    assert execute(context, "graph_rag", "describe_node", {"type": "graph_agent"}, {})["schema"]
    with pytest.raises(ValueError, match="competenza"):
        execute(context, "graph_rag", "describe_node", {"type": "mcp_tools"}, {})
    before = app.state.advisor.repo.get(job["id"])["budget"]["tool_calls"]
    with pytest.raises(ValueError, match="sola|consultazione"):
        execute(context, "graph_rag", "graph_pilot", {"config": {}}, {})
    assert app.state.advisor.repo.get(job["id"])["budget"]["tool_calls"] == before


def test_complete_knowledge_contracts_reach_specialist_without_preview(lab):
    model = CompilableModel(tool={"name": "describe_knowledge_schemas", "arguments": {}})
    _, _, _, value = run_design(lab, model)
    call = next(c for c in model.calls if c["role"] == "graph_rag" and c["history"])
    result = call["history"][0]["result"]
    assert len(json.dumps(result)) > 7500
    assert result["schemas"]["planner"]["properties"]["max_catalog_bytes"]
    assert "preview" not in result and "truncated" not in result
    assert value["report"]["reports"]["graph_rag"]["report"]["graph_rag_candidates"]


@pytest.mark.parametrize("template", ["baseline", "graphrag", "agent_graphrag"])
def test_compilation_preserves_every_selected_field_without_running(lab, template, monkeypatch):
    from raglab.advisor import compiler

    model = CompilableModel(template)
    client, app, identifier, value = run_design(lab, model)
    before = {
        "calls": len(model.calls),
        "active": lab[1].load_index().id,
        "graphs": lab[1].list_knowledge_graphs(),
        "budget": value["budget"],
    }

    def forbidden(*args, **kwargs):
        pytest.fail("Compilation must not execute queries or prepare resources")

    monkeypatch.setattr(compiler, "materialize", forbidden)
    monkeypatch.setattr(compiler, "build_knowledge", forbidden)
    response = client.post(f"/api/advisor/jobs/{identifier}/compile")
    assert response.status_code == 200, response.text
    compiled = response.json()
    assert compiled["preservation"]["status"] == "passed" and compiled["quality_measured"] is False
    assert compiled["validation"]["structural"] is True
    assert compiled["validation"]["resources_ready"] is (template == "baseline")
    assert compiled["validation"]["can_run"] is (template == "baseline")
    assert verify_specialist_preservation(compiled["candidate"])["status"] == "passed"
    assert len(model.calls) == before["calls"]
    assert lab[1].load_index().id == before["active"]
    assert lab[1].list_knowledge_graphs() == before["graphs"]
    after = client.get(f"/api/advisor/jobs/{identifier}").json()
    assert after["budget"] == before["budget"]
    assert after["report"]["ready"] is False
    assert client.get(f"/api/advisor/jobs/{identifier}/compilation").json() == compiled
    assert client.post(f"/api/advisor/jobs/{identifier}/compile").json() == compiled
    candidate = Candidate.model_validate(compiled["candidate"])
    changed = copy.deepcopy(compiled["candidate"])
    next(n for n in changed["graph"]["nodes"] if n["type"] == "context")["parameters"]["context_tokens"] += 1
    with pytest.raises(ValueError, match="alterate"):
        verify_specialist_preservation(changed)
    assert candidate.specialist_decisions.context.config.context_tokens == 1700


@pytest.mark.parametrize("change", ["spec", "mapping", "unsupported", "hash", "review"])
def test_compilation_rejects_unverified_or_lossy_design(lab, change):
    model = CompilableModel()
    client, app, identifier, value = run_design(lab, model)
    report = value["report"]
    design = report["pipeline_design"]
    if change == "spec":
        design["flowgraph_recipe"]["retrieval_spec"] = "invented"
    elif change == "mapping":
        design["flowgraph_recipe"]["component_mapping"].pop()
    elif change == "unsupported":
        design["components"][0]["stage"] = "memory"
    elif change == "review":
        report["design_review"]["verdict"] = "revise"
    if change != "hash":
        report["design_hash"] = digest(design)
    else:
        design["title"] = "Changed after review"
    app.state.advisor.repo.update(identifier, report=report)
    response = client.post(f"/api/advisor/jobs/{identifier}/compile")
    assert response.status_code == (409 if change in {"hash", "review"} else 422), response.text
    assert "compilation" not in client.get(f"/api/advisor/jobs/{identifier}").json()["report"]


def test_compilation_keeps_approved_legacy_hash_when_new_optional_fields_are_absent(lab):
    client, app, identifier, value = run_design(lab, CompilableModel(template="baseline"))
    report = copy.deepcopy(value["report"])
    report["pipeline_design"].pop("revision_responses")
    report["design_hash"] = digest(report["pipeline_design"])
    app.state.advisor.repo.update(identifier, report=report)
    response = client.post(f"/api/advisor/jobs/{identifier}/compile")
    assert response.status_code == 200, response.text
    assert response.json()["design_hash"] == report["design_hash"]


def test_context_top_k_limits_citations_without_changing_retrieval(lab):
    from raglab.retrieval import retrieve
    from raglab.service import build_context

    index, store, counter, _ = lab
    hits, _ = retrieve(index, store, "FastAPI errors background tasks", RetrievalConfig(top_k=10))
    assert len(hits) >= 2
    full = build_context(hits, index, counter, 8000)
    limited = build_context(hits, index, counter, 8000, evidence_top_k=1)
    assert len(full["citations"]) >= 2
    assert len(limited["citations"]) == 1
    assert limited["citations"][0] == full["citations"][0]
    assert any(item["reason"] == "context_top_k" for item in limited["excluded"])
    assert ContextConfig(evidence_top_k=None).evidence_top_k is None
    with pytest.raises(ValueError):
        ContextConfig(evidence_top_k=0)


@pytest.mark.parametrize("composable", [False, True])
def test_context_top_k_applies_in_both_graph_runtimes(lab, composable):
    from raglab.service import query

    index, store, counter, retrieval = lab
    graph = default_graphs(index.chunk_config, RetrievalConfig(top_k=10))[1]
    nodes = tuple(
        node.model_copy(update={"parameters": {"context_tokens": 8000, "evidence_top_k": 1}})
        if node.type == "context"
        else node
        for node in graph.nodes
    )
    graph = graph.model_copy(update={"nodes": nodes, "result_node": "generate" if composable else None})
    result = query(
        "FastAPI errors background tasks", index, store, counter, retrieval, graph=graph, generate=False
    )
    assert result["status"] == "retrieval_only"
    assert len(result["retrieved"]) >= 2
    assert len(result["context_citations"]) == 1
    assert any(item["reason"] == "context_top_k" for item in result["excluded_from_context"])
