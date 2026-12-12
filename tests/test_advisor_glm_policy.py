"""Native transport proofs for counselor policy and fixed generation capabilities."""

import json

import httpx

from raglab.advisor.models import LABELS, AdvisorRequest, Bundle, ExpertReport, GoalSpec, Plan, Review
from raglab.api import create_app
from raglab.generation import LLMConfig, OpenRouterGenerator, grounded_generation_contract
from raglab.graphs import default_graphs


def test_all_counselor_roles_send_native_glm_low_without_changing_pipeline_defaults(lab, monkeypatch):
    from raglab.advisor import runtime

    index, store, counter, retrieval = lab
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-only-key")
    monkeypatch.setenv("RAG_LLM_MODEL", "qwen/qwen3.7-flash")
    monkeypatch.setenv("RAG_LLM_REASONING_ENABLED", "false")
    requests = []
    graph = default_graphs(index.chunk_config, retrieval)[1].model_dump(mode="json")

    def respond(request):
        wire = json.loads(request.content)
        data = json.loads(wire["messages"][1]["content"])
        role = data["role"]
        requests.append(wire)
        result = {
            "summary": "Prova del trasporto",
            "configuration_status": "not_needed",
            "configuration_reason": "Dominio escluso nella fixture",
        }
        if role == "analyst":
            result = {"purpose": "Prova del trasporto", "requirements": ["Risposte con fonti"]}
        elif role == "coordinator":
            result = {"summary": "Prova", "assignments": []}
        elif role == "assembler":
            result = {
                "summary": "Prova",
                "candidates": [{"id": "proposal", "name": "Bozza", "rationale": ["Prova"], "graph": graph}],
            }
        elif role in {"critic", "verifier"}:
            result = {"accepted": True, "summary": "Prova del trasporto"}
        return httpx.Response(
            200,
            json={
                "id": "test-provider-id",
                "model": wire["model"],
                "usage": {"cost": 0, "total_tokens": 2},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps({"action": "finish", "result": result})},
                    }
                ],
            },
        )

    monkeypatch.setattr(
        runtime, "OpenRouterGenerator", lambda cfg: OpenRouterGenerator(cfg, httpx.MockTransport(respond))
    )
    app = create_app(store.root, counter=counter)
    manager = app.state.advisor
    job = manager.repo.create(AdvisorRequest(index_id=index.id, goal="Risposte con fonti", mode="design"))
    context = manager.context(job["id"])
    for role in LABELS:
        model = (
            GoalSpec
            if role == "analyst"
            else Plan
            if role == "coordinator"
            else Bundle
            if role == "assembler"
            else Review
            if role in {"critic", "verifier"}
            else ExpertReport
        )
        context.run_role(
            role, model, {"request": "Risposte con fonti", "constraints": ""}, {}, "native-policy"
        )
    assert len(requests) == len(LABELS)
    for wire in requests:
        assert wire["model"] == "z-ai/glm-5.3-flash"
        assert wire["reasoning"] == {"enabled": True, "effort": "low"}
        assert wire["max_tokens"] == 16384
        assert wire["provider"]["only"] == ["z-ai"]
    assert LLMConfig.from_env().model == "qwen/qwen3.7-flash"
    assert LLMConfig.from_env().reasoning_enabled is False
    raw = manager.repo.get(job["id"])["request"]
    raw["models"] = {"prompt": "qwen/qwen3.7-flash"}
    manager.repo.update(job["id"], request=raw)
    manager.context(job["id"]).run_role("prompt", ExpertReport, {}, {}, "native-override")
    assert requests[-1]["model"] == "qwen/qwen3.7-flash"
    assert "only" not in requests[-1]["provider"]


def test_legacy_job_keeps_legacy_resolution_and_explicit_role_override(lab):
    index, store, counter, _ = lab
    manager = create_app(store.root, counter=counter).state.advisor
    job = manager.repo.create(AdvisorRequest(index_id=index.id, goal="Risposte con fonti"))
    raw = manager.repo.get(job["id"])["request"]
    raw.pop("model_policy")
    raw["models"] = {"critic": "qwen/qwen3.7-flash"}
    manager.repo.update(job["id"], request=raw)
    context = manager.context(job["id"])
    assert context.body.model_policy is None
    assert context.body.models["critic"] == "qwen/qwen3.7-flash"


def test_generation_behavior_reaches_specialists_designer_critic_and_tool(lab):
    from test_advisor import DesignModel
    from test_advisor_specifications import run_design

    from raglab.advisor.tools import execute

    model = DesignModel()
    _, app, identifier, _ = run_design(lab, model)
    fixed = grounded_generation_contract()
    for call in model.calls:
        if call["role"] in {"prompt", "context"} or call["phase"] == "pipeline-design":
            assert call["input"]["runtime_behaviours"]["generate"] == fixed
        if call["role"] == "critic":
            assert call["input"]["verified_facts"]["runtime_behaviours"]["generate"] == fixed
    result = execute(
        app.state.advisor.context(identifier), "critic", "describe_node", {"type": "generate"}, {}
    )
    assert result["runtime_behaviour"] == fixed and fixed["semantic_support_guaranteed"] is False
    assert "unsupported_param" not in result["schema"]["properties"]
    assert {"prompt", "require_sources"}.issubset(result["schema"]["properties"])
