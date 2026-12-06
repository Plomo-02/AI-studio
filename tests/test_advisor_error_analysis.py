import copy
from pathlib import Path

import pytest

from raglab.advisor.design import REVIEW_CRITERIA, DesignReview, PipelineDesign, check_review_references
from raglab.advisor.error_analysis import analyze, file_hash, read_json, replay_output
from scripts.experiments.build_advisor_design_controls import build_controls
from scripts.experiments.evaluate_advisor_design_reviews import evaluate

ARCHIVE = Path("documentazione/valutazioni/macos-dev-v3")


def review_for(case, verdict="coherent"):
    return {
        "schema_version": 2,
        "verdict": verdict,
        "summary": "Risposta simulata per verificare i controlli",
        "checks": [
            {
                "criterion": criterion,
                "status": "pass" if verdict == "coherent" else "issue",
                "explanation": "Ipotesi della fixture, non una valutazione reale",
                "references": [{"source": "pipeline_design", "path": "/components/0"}],
            }
            for criterion in REVIEW_CRITERIA
        ],
        "issues": [] if verdict == "coherent" else ["Problema deliberato nella fixture"],
    }


def test_archive_reconstruction_preserves_calls_cost_unknowns_and_recovered_errors(monkeypatch):
    if not (ARCHIVE / "provider-calls.json").is_file():
        pytest.skip("Archivio valutazioni locale assente")
    import httpx

    def forbidden(*args, **kwargs):
        pytest.fail("Offline audit must not send requests")

    monkeypatch.setattr(httpx.Client, "send", forbidden)
    before = file_hash(ARCHIVE / "provider-calls.json")
    result = analyze(ARCHIVE)
    assert len(result["attempts"]) == 143 and result["new_model_calls"] == 0
    assert result["unmatched_events"] == [] and result["unknown_cost_calls"] == 4
    assert result["known_cost_subtotal_usd"] == pytest.approx(0.03406806)
    assembler = next(row for row in result["roles"] if row["role"] == "assembler")
    assert assembler["completed_provider_calls"] == 12 and assembler["observed_rejected_calls"] == 8
    assert assembler["recovered_rejected_calls"] == 4 and assembler["not_recovered_rejected_calls"] == 4
    assert sum(row["current_schema_rejections"] for row in result["roles"]) == 13
    assert all(row["finish_reason"] is None for row in result["attempts"])
    assert file_hash(ARCHIVE / "provider-calls.json") == before


def test_historical_failed_tool_arguments_are_replayed_without_executing_tool():
    if not (ARCHIVE / "provider-calls.json").is_file():
        pytest.skip("Archivio valutazioni locale assente")
    calls = read_json(ARCHIVE / "provider-calls.json")["calls"]
    failure = next(
        call
        for call in calls
        if call["role"] == "graph_rag"
        and call.get("output")
        and "graph_probe" in call["output"]
        and '"action": "tool"' in call["output"]
    )
    result = replay_output("graph_rag", failure["output"])
    assert result["status"] == "rejected"
    assert {"question", "config"} <= {error["path"] for error in result["errors"]}


def test_authored_controls_are_reproducible_schema_valid_and_not_model_results():
    controls = build_controls()
    assert controls == build_controls()
    assert len(controls["cases"]) == 12 and controls["new_model_calls"] == 0
    assert len({case["brief_id"] for case in controls["cases"]}) == 6
    for case in controls["cases"]:
        PipelineDesign.model_validate(case["pipeline_design"])
        assert case["evidence_type"] == "authored_control_not_model_output"
    assert controls == read_json(Path("data/advisor-design-controls-v1/controls.json"))


def test_absent_reviews_are_pending_not_passed_or_scored_as_zero():
    result = evaluate(build_controls(), [])
    assert result["status"] == "awaiting_reviews" and result["pending_reviews"] == 12
    assert result["valid_reviews"] == 0 and result["agreement_rate"] is None


@pytest.mark.parametrize("verdict,metric", [("coherent", "false_approvals"), ("revise", "false_rejections")])
def test_scorer_counts_wrong_approvals_and_wrong_rejections_separately(verdict, metric):
    controls = build_controls()
    mocked = [
        {"case_id": case["id"], "design_hash": case["design_hash"], "review": review_for(case, verdict)}
        for case in controls["cases"]
    ]
    result = evaluate(controls, mocked)
    assert result["valid_reviews"] == 12 and result[metric] == 6
    assert result["agreement_rate"] == 0.5 and result["new_model_calls"] == 0


def test_scorer_rejects_review_of_another_design_version():
    controls = build_controls()
    case = controls["cases"][0]
    result = evaluate(controls, [{"case_id": case["id"], "design_hash": "wrong", "review": review_for(case)}])
    assert (
        result["invalid_reviews"] == 1 and result["valid_reviews"] == 0 and result["agreement_rate"] is None
    )


@pytest.mark.parametrize(
    "path", ["/components/999", "/components/-1", "/components/01", "/components/0/boosting"]
)
def test_reviewer_cannot_cite_nonexistent_parameters_or_invalid_indices(path):
    case = build_controls()["cases"][0]
    review = review_for(case)
    review["checks"][0]["references"][0]["path"] = path
    with pytest.raises(ValueError, match="inesistente"):
        check_review_references(review, {"pipeline_design": case["pipeline_design"]})


def test_resolved_reference_does_not_claim_semantic_grounding():
    case = build_controls()["cases"][0]
    result = check_review_references(review_for(case), {"pipeline_design": case["pipeline_design"]})
    assert result["resolved_references"] == 6 and result["semantic_support"] == "not_verified"


def test_review_rejection_needs_an_explicit_issue_and_unknown_needs_unknown_check():
    case = build_controls()["cases"][0]
    review = review_for(case)
    for verdict in ["revise", "insufficient_information"]:
        value = copy.deepcopy(review)
        value["verdict"] = verdict
        with pytest.raises(ValueError):
            DesignReview.model_validate(value)


def test_pilot_preparation_never_loads_credentials_or_calls_models(tmp_path, monkeypatch, capsys):
    import sys
    from types import SimpleNamespace

    from scripts.experiments import run_advisor_design_pilot as pilot

    def forbidden(*args, **kwargs):
        pytest.fail("Pilot preparation must not load credentials or construct an inference app")

    monkeypatch.setattr(
        pilot, "prepare", lambda *args, **kwargs: (None, None, SimpleNamespace(id="a" * 64), None)
    )
    monkeypatch.setattr(pilot, "config_from_account", forbidden)
    monkeypatch.setattr(pilot, "create_app", forbidden)
    monkeypatch.setattr(sys, "argv", ["pilot", "--output", str(tmp_path / "prepared")])
    pilot.main()
    value = read_json(tmp_path / "prepared/pilot-protocol.json")
    assert value["request"]["mode"] == "design" and value["request"]["dataset_id"] is None
    assert value["request"]["max_tool_calls"] == 0 and value["max_calls"] == 8
    assert value["nominal_calls"] == 3 and value["maximum_budget_usd"] == 0.03
    assert "prepared_not_executed" in capsys.readouterr().out


@pytest.mark.parametrize("extra", [[], ["--budget-usd", "0.04"]])
def test_live_pilot_requires_an_explicit_bounded_budget(tmp_path, monkeypatch, extra):
    import sys

    from scripts.experiments import run_advisor_design_pilot as pilot

    monkeypatch.setattr(sys, "argv", ["pilot", "--live", "--output", str(tmp_path), *extra])
    with pytest.raises(SystemExit) as failure:
        pilot.main()
    assert failure.value.code == 2


@pytest.mark.parametrize(
    "role,contract,expected",
    [
        ("architecture", {"artifact_type": "pipeline_design"}, 6144),
        ("architecture", {}, 2500),
        ("assembler", {}, 6144),
    ],
)
def test_diagnostic_adapter_honors_design_output_limit(tmp_path, monkeypatch, role, contract, expected):
    from pydantic import SecretStr

    from raglab.generation import LLMConfig, OpenRouterGenerator
    from scripts.experiments.evaluate_advisor import LiveProvider

    limits = []

    def complete(adapter, system, payload):
        limits.append(adapter.config.max_output_tokens)
        return "{}", {
            "finish_reason": "stop",
            "output_token_limit": adapter.config.max_output_tokens,
            "cost": 0,
        }

    monkeypatch.setattr(OpenRouterGenerator, "complete_json", complete)
    provider = LiveProvider(LLMConfig(api_key=SecretStr("test-only")), [], tmp_path / "calls.json")
    provider.complete_json("system", {"role": role, "result_contract": contract})
    assert limits == [expected]
    assert provider.calls[0]["output_token_limit"] == expected


def test_diagnostic_adapter_cost_only_limit_without_token_quota(tmp_path, monkeypatch):
    from pydantic import SecretStr

    from raglab.generation import ConfigurationError, LLMConfig, OpenRouterGenerator
    from scripts.experiments.evaluate_advisor import LiveProvider

    calls = []

    def complete(adapter, system, payload):
        calls.append(adapter.config.max_output_tokens)
        return "{}", {"cost": None, "usage": {"total_tokens": 10}}

    monkeypatch.setattr(OpenRouterGenerator, "complete_json", complete)
    provider = LiveProvider(
        LLMConfig(api_key=SecretStr("test-only")),
        [],
        tmp_path / "calls.json",
        max_calls=4,
        max_cost=0.0005,
        max_tokens=None,
        advisor_output_limits={"graph_rag": 6144},
    )
    payload = {"role": "graph_rag", "result_contract": {}}
    with pytest.raises(ConfigurationError, match="Limite globale"):
        provider.complete_json("system", payload)
    assert calls == [] and provider.calls == []

    provider.max_cost = 0.01
    provider.complete_json("system", payload)
    assert calls == [6144] and provider.calls[0]["estimated_cost_usd"] > 0
    provider.max_cost = provider.calls[0]["estimated_cost_usd"] * 1.5
    with pytest.raises(ConfigurationError, match="Limite globale"):
        provider.complete_json("system", payload)
    assert calls == [6144]


def test_diagnostic_cost_guard_uses_selected_model_prices(tmp_path, monkeypatch):
    from pydantic import SecretStr

    from raglab.generation import ConfigurationError, LLMConfig, OpenRouterGenerator
    from scripts.experiments.evaluate_advisor import LiveProvider

    def forbidden(*args, **kwargs):
        pytest.fail("La prenotazione GLM supera il budget: nessun invio consentito")

    monkeypatch.setattr(OpenRouterGenerator, "complete_json", forbidden)
    provider = LiveProvider(
        LLMConfig(api_key=SecretStr("test-only"), model="z-ai/glm-5.3-flash"),
        [],
        tmp_path / "calls.json",
        max_cost=0.001,
        max_tokens=None,
        input_usd_per_million=0.15,
        output_usd_per_million=0.50,
    )
    with pytest.raises(ConfigurationError, match="Limite globale"):
        provider.complete_json("system", {"role": "critic"})
    assert provider.calls == []
