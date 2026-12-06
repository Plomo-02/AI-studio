"""Offline regressions: no provider calls; exercise compiled execution and preparation."""

import copy
import json
from pathlib import Path

import pytest
from test_advisor_specifications import CompilableModel, run_design

from raglab.advisor.compiler import compile_pipeline_design, materialize, verify_specialist_preservation
from raglab.advisor.design import PipelineDesign
from raglab.advisor.models import Candidate, ExpertReport
from raglab.advisor.specifications import (
    QuerySpecification,
    check_specialist_report,
    recipe_specifications,
    validate_component_mapping,
)
from raglab.models import ChunkConfig, RetrievalConfig, digest
from raglab.pdf_models import ParseConfig
from raglab.pipeline_models import MultiQueryConfig


class FaithfulModel(CompilableModel):
    def complete_json(self, system, payload):
        raw, diagnostics = super().complete_json(system, payload)
        turn = json.loads(raw)
        result = turn["result"]
        if payload["role"] == "query":
            result["query_candidates"] = [
                {
                    "id": "two_queries",
                    "operation": "multi_query",
                    "config": MultiQueryConfig(count=2, include_original=True, language="it").model_dump(
                        mode="json"
                    ),
                }
            ]
        if payload["role"] == "chunking":
            result["chunking_candidates"] = [
                ChunkConfig(
                    strategy="structure",
                    max_tokens=16,
                    overlap=0,
                ).model_dump(mode="json")
            ]
        if payload["phase"] == "pipeline-design":
            result["components"].insert(
                2,
                {
                    "id": "expand_query",
                    "name": "Multi-query",
                    "stage": "query",
                    "responsibility": "Generare due varianti",
                    "approach": "multi_query",
                    "rationale": "Copertura lessicale",
                    "inputs": ["domanda"],
                    "outputs": ["varianti"],
                    "depends_on": [],
                },
            )
            next(c for c in result["components"] if c["id"] == "retrieval")["depends_on"].append(
                "expand_query"
            )
            recipe = result["flowgraph_recipe"]
            recipe["query_spec"] = "two_queries"
            recipe["index_selection"] = {"mode": "rebuild", "chunking_candidate": 0}
            for mapping in recipe["component_mapping"]:
                if mapping["component_id"] == "index":
                    mapping["target"] = "index_build"
            recipe["component_mapping"].append(
                {
                    "component_id": "expand_query",
                    "target": "multi_query",
                    "explanation": "Specifica query",
                }
            )
        return json.dumps(turn), diagnostics


def compile_fixture(lab, template="baseline"):
    model = FaithfulModel(template)
    client, app, identifier, value = run_design(lab, model)
    context = app.state.advisor.context(identifier)
    compiled = compile_pipeline_design(
        value["report"]["pipeline_design"],
        value["report"]["reports"],
        context,
        value["report"]["profile"]["hash"],
    )
    return context, compiled, client, identifier, value


@pytest.mark.parametrize("template", ["baseline", "graphrag", "agent_graphrag"])
def test_query_and_preparation_choices_survive_compilation(lab, template):
    context, compiled, client, identifier, value = compile_fixture(lab, template)
    candidate = Candidate.model_validate(compiled["candidate"])
    nodes = {n.id: n for n in candidate.graph.nodes}
    assert nodes["multi_query"].parameters == {
        "count": 2,
        "include_original": True,
        "language": "it",
        "model": None,
    }
    destination = "graph_agent" if template == "agent_graphrag" else "retrieve"
    edges = {(e.source, e.target, e.target_port) for e in candidate.graph.edges}
    assert ("query", "multi_query", "query") in edges
    assert ("multi_query", destination, "query") in edges
    assert ("query", "generate", "query") in edges
    assert ("query", destination, "query") not in edges
    assert candidate.bindings["index"] == "prepared_index"
    assert candidate.resources[0].chunking.strategy == "structure"
    assert candidate.resources[0].chunking.overlap == 0
    if template != "baseline":
        assert candidate.resources[1].source == "prepared_index"
    assert compiled["validation"]["can_run"] is False
    assert compiled["quality_measured"] is False
    assert context.store.load_index().id == context.index.id
    assert client.post(f"/api/advisor/jobs/{identifier}/compile").json() == compiled
    assert client.get(f"/api/advisor/jobs/{identifier}").json()["budget"] == value["budget"]


def test_compiled_query_executes_variants_on_the_selected_new_index(lab):
    from raglab.service import query

    context, compiled, *_ = compile_fixture(lab)
    base_id = context.store.load_index().id
    graph, resolved, plan = materialize(compiled["candidate"], context, prepare=True)
    prepared = context.store.load_index(resolved["prepared_index"]["id"])
    assert prepared.id != base_id
    assert prepared.chunk_config.strategy == "structure" and prepared.chunk_config.overlap == 0
    assert context.store.load_index().id == base_id
    calls = []

    class TaskStub:
        def complete_json(self, system, payload):
            calls.append((system, payload))
            return json.dumps({"queries": ["HTTPException status_code", "BackgroundTasks add_task"]}), {
                "cost": 0
            }

    result = query(
        "FastAPI",
        context.index,
        context.store,
        context.counter,
        RetrievalConfig(),
        graph=graph,
        generate=False,
        task_generator=TaskStub(),
    )
    assert result["status"] == "retrieval_only", result.get("error")
    assert len(calls) == 1 and "Language: it" in calls[0][0]
    assert [q["query"] for q in result["retrieval"]["search_queries"]] == [
        "FastAPI",
        "HTTPException status_code",
        "BackgroundTasks add_task",
    ]
    assert result["index_id"] == prepared.id
    assert context.store.load_index().id == base_id


@pytest.mark.parametrize(
    "change", ["count", "include_original", "language", "model", "chunking", "binding", "edge"]
)
def test_proof_rejects_lost_choices(lab, change):
    _, compiled, *_ = compile_fixture(lab)
    candidate = copy.deepcopy(compiled["candidate"])
    node = next(n for n in candidate["graph"]["nodes"] if n["id"] == "multi_query")
    if change in {"count", "include_original", "language", "model"}:
        node["parameters"][change] = {
            "count": 3,
            "include_original": False,
            "language": "en",
            "model": "openai/gpt-4o-mini",
        }[change]
    elif change == "chunking":
        candidate["resources"][0]["chunking"]["strategy"] = "tokens"
    elif change == "binding":
        candidate["bindings"]["index"] = "base"
    else:
        next(e for e in candidate["graph"]["edges"] if e["source"] == "multi_query")["source"] = "query"
    with pytest.raises(ValueError):
        verify_specialist_preservation(candidate)


def test_recorded_glm_design_is_rejected_instead_of_silently_simplified():
    path = Path("documentazione/valutazioni/consulente-specialisti-2026-11-10/glm-full-1/result.json")
    if not path.is_file():
        pytest.skip("Archivio valutazioni locale assente")
    report = json.loads(path.read_text())["report"]
    design = PipelineDesign.model_validate(report["pipeline_design"])
    assert design.flowgraph_recipe.schema_version == 1
    with pytest.raises(ValueError, match="Ricetta v1 incompleta"):
        recipe_specifications(design, report["reports"], report["profile"]["hash"])


def test_component_mapping_error_names_future_component_left_unmapped():
    with pytest.raises(ValueError, match=r"senza mapping=\['future_hybrid'\]"):
        validate_component_mapping(
            ["retrieval", "future_hybrid"],
            ["retrieval"],
        )
    validate_component_mapping(["retrieval"], ["retrieval"])
    with pytest.raises(ValueError, match="mapping duplicati"):
        validate_component_mapping(["retrieval"], ["retrieval", "retrieval"])


@pytest.mark.parametrize(
    "change",
    ["legacy_query", "missing_query", "reuse", "missing_chunking", "tampered_report", "wrong_profile"],
)
def test_recipe_rejects_missing_or_incompatible_choices(lab, change):
    _, _, _, _, value = compile_fixture(lab)
    report = copy.deepcopy(value["report"])
    recipe = report["pipeline_design"]["flowgraph_recipe"]
    if change == "legacy_query":
        next(m for m in recipe["component_mapping"] if m["target"] == "multi_query")["target"] = "query"
    elif change == "missing_query":
        recipe["query_spec"] = None
    elif change == "reuse":
        recipe["index_selection"] = {"mode": "reuse"}
    elif change == "missing_chunking":
        recipe["index_selection"]["chunking_candidate"] = 2
    elif change == "tampered_report":
        report["reports"]["chunking"]["report"]["chunking_candidates"][0]["overlap"] = 1
    else:
        report["reports"]["query"]["profile_hash"] = "different"
        item = report["reports"]["query"]
        item["hash"] = digest({k: v for k, v in item.items() if k != "hash"})
    with pytest.raises(ValueError):
        recipe_specifications(
            PipelineDesign.model_validate(report["pipeline_design"]),
            report["reports"],
            report["profile"]["hash"],
        )


def test_query_choices_are_complete_and_domain_owned():
    spec = {"id": "queries", "operation": "multi_query", "config": MultiQueryConfig().model_dump(mode="json")}
    report = ExpertReport(summary="Proposta query", query_candidates=[spec]).model_dump(mode="json")
    check_specialist_report("query", report)
    with pytest.raises(ValueError, match="riservata"):
        check_specialist_report("context", report)
    spec["config"].pop("include_original")
    with pytest.raises(ValueError, match="incompleta"):
        QuerySpecification.model_validate(spec)


def test_parsing_choice_is_bound_to_new_index(lab):
    context, _, _, _, value = compile_fixture(lab)
    design = copy.deepcopy(value["report"]["pipeline_design"])
    reports = copy.deepcopy(value["report"]["reports"])
    parse = ParseConfig(mode="text").model_dump(mode="json")
    reports["documents"]["report"]["parsing_candidates"] = [parse]
    item = reports["documents"]
    item["hash"] = digest({k: v for k, v in item.items() if k != "hash"})
    design["flowgraph_recipe"]["index_selection"]["parsing_candidate"] = 0
    next(m for m in design["flowgraph_recipe"]["component_mapping"] if m["component_id"] == "documents")[
        "target"
    ] = "index_build"
    compiled = compile_pipeline_design(design, reports, context, value["report"]["profile"]["hash"])
    candidate = Candidate.model_validate(compiled["candidate"])
    assert candidate.resources[0].parsing == ParseConfig(mode="text")
    assert candidate.resources[0].chunking.strategy == "structure"
    assert candidate.specialist_decisions.report_hashes["documents"] == item["hash"]
    assert compiled["preservation"]["status"] == "passed"
    assert context.store.load_index().id == context.index.id
