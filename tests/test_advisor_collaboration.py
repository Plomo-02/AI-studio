"""Offline proofs for requirement ownership, routed dialogue and bounded design repair."""

import copy
import json
from contextlib import contextmanager
from pathlib import Path

import pytest
from test_advisor import DesignModel, setup, theoretical_design, wait_job

from raglab.advisor.design import check_messages, check_revision_responses, ground_goal
from raglab.advisor.models import ExpertReport, GoalSpec


def test_requirements_cannot_promote_technical_advice_and_constraints_are_preserved():
    original = {"request": "Risposte con fonti", "constraints": "Tutti i modelli via OpenRouter"}
    goal = GoalSpec(purpose="Assistenza", requirements=[original["request"]]).model_dump()
    result = ground_goal(goal, original)
    assert result["must_preserve"] == [original["constraints"]]
    assert result["requirement_sources"][0]["quote"] == original["request"]
    assert result["requirement_sources"][1]["source"] == "constraints"
    goal["requirements"] = ["Il reranking deve avvenire localmente"]
    with pytest.raises(ValueError, match="citazione letterale"):
        ground_goal(goal, original)
    goal["requirements"] = ["Risposte brevi"]
    result = ground_goal(goal, {**original, "user_clarification": "Risposte brevi"})
    assert result["requirement_sources"][0]["source"] == "user_clarification"


def test_messages_reject_self_routing_and_forged_answers():
    question = {"id": "q1", "from": "classic_rag", "to": "context", "kind": "question"}
    answer = {"to": "classic_rag", "kind": "answer", "text": "Budget 1800", "reply_to": "q1"}
    check_messages("context", {"messages": [answer]}, [question])
    for change in ({"to": "context"}, {"reply_to": "missing"}, {"to": "documents"}, {"to": "critic"}):
        with pytest.raises(ValueError):
            check_messages("context", {"messages": [{**answer, **change}]}, [question])
    received_answer = {**question, "kind": "answer"}
    with pytest.raises(ValueError, match="kind=answer di classic_rag"):
        check_messages(
            "context",
            {"messages": [{**answer, "to": "documents"}]},
            [received_answer],
            require_answers=True,
            omit_acknowledgments=True,
        )


def test_every_assigned_finding_needs_a_specific_response():
    finding = {"component_id": "context", "problem": "Parametro mancante"}
    with pytest.raises(ValueError, match="ogni finding"):
        check_revision_responses({}, [finding])
    response = {**finding, "status": "contested", "explanation": "Il parametro è già nella specifica"}
    check_revision_responses({"revision_responses": [response]}, [finding])
    with pytest.raises(ValueError):
        check_revision_responses({"revision_responses": [response, response]}, [finding])
    with pytest.raises(ValueError, match="Nessun finding"):
        check_revision_responses({"revision_responses": [response]}, [])


def test_revision_contract_is_exposed_only_when_findings_exist():
    from raglab.advisor.design import PipelineDesign
    from raglab.advisor.runtime import role_result_contract

    schema, _ = role_result_contract("architecture", PipelineDesign)
    assert "revision_responses" not in schema["properties"]
    schema, _ = role_result_contract("architecture", PipelineDesign, [{"problem": "da correggere"}])
    assert "revision_responses" in schema["properties"]


def test_question_requires_answer_or_explicit_block_and_block_stays_unresolved():
    from raglab.advisor.workflow import unanswered

    question = {"id": "q", "from": "query", "to": "prompt", "kind": "question"}
    with pytest.raises(ValueError, match="Ogni domanda"):
        check_messages("prompt", {"messages": []}, [question], require_answers=True)
    blocked = {
        "to": "query",
        "kind": "answer",
        "reply_to": "q",
        "answer_status": "blocked",
        "text": "Manca il requisito necessario",
    }
    check_messages("prompt", {"messages": [blocked]}, [question], require_answers=True)
    assert unanswered({"messages": [question, blocked]}) == [question]


def test_critic_claims_cannot_deny_present_dependencies_or_require_unknown_parameters():
    from raglab.advisor.design import check_review_references, verified_design_facts

    design = theoretical_design()
    finding = {
        "component_id": "answer",
        "specialist": "architecture",
        "reference": {"source": "pipeline_design", "path": "/components/3"},
        "problem": "Collegamento mancante",
        "expected_change": "Collegare retrieval",
        "claim": {"kind": "missing_dependency", "dependency": "retrieval"},
    }
    from raglab.advisor.design import REVIEW_CRITERIA

    review = {
        "verdict": "revise",
        "summary": "Da correggere",
        "findings": [finding],
        "checks": [
            {
                "criterion": c,
                "status": "issue",
                "explanation": "Verificare",
                "references": [finding["reference"]],
            }
            for c in REVIEW_CRITERIA
        ],
    }
    payload = {"pipeline_design": design, "verified_facts": verified_design_facts(design)}
    with pytest.raises(ValueError, match="dipende gia"):
        check_review_references(review, payload, require_findings=True)
    finding["claim"] = {"kind": "parameter_change", "node_type": "generate", "parameter": "unsupported_param"}
    with pytest.raises(ValueError, match="non supportata"):
        check_review_references(review, payload, require_findings=True)
    finding["claim"]["parameter"] = "max_output_tokens"
    assert check_review_references(review, payload)["status"] == "passed"


def test_critic_can_report_missing_catalog_node_but_not_invent_dependency():
    from raglab.advisor.design import REVIEW_CRITERIA, check_review_references, verified_design_facts

    design = theoretical_design()
    reference = {"source": "pipeline_design", "path": "/components/3"}
    finding = {
        "component_id": "answer",
        "specialist": "context",
        "reference": reference,
        "problem": "Il progetto assume un reranker che non è presente",
        "expected_change": "Aggiungere rerank oppure rimuovere l'assunzione",
        "claim": {"kind": "missing_dependency", "dependency": "rerank", "node_type": "rerank"},
    }
    review = {
        "verdict": "revise",
        "summary": "Il progetto omette un nodo richiesto dalla motivazione",
        "findings": [finding],
        "checks": [
            {
                "criterion": criterion,
                "status": "issue" if criterion == "end_to_end" else "pass",
                "explanation": "Riferimento verificabile nel progetto",
                "references": [reference],
            }
            for criterion in REVIEW_CRITERIA
        ],
    }
    payload = {"pipeline_design": design, "verified_facts": verified_design_facts(design)}

    assert check_review_references(review, payload, require_findings=True)["status"] == "passed"

    finding["claim"] = {"kind": "missing_dependency", "dependency": "rerank_step", "node_type": "rerank"}
    with pytest.raises(ValueError, match="dependency uguale"):
        check_review_references(review, payload, require_findings=True)
    finding["claim"] = {"kind": "missing_dependency", "dependency": "made_up", "node_type": "made_up"}
    with pytest.raises(ValueError, match="catalogo"):
        check_review_references(review, payload, require_findings=True)
    finding["claim"] = {"kind": "missing_dependency", "dependency": "answer", "node_type": "generate"}
    with pytest.raises(ValueError, match="stesso componente"):
        check_review_references(review, payload, require_findings=True)


def test_false_dependency_finding_is_rejected_before_specialists_are_reopened(lab):
    class Model(DesignModel):
        def complete_json(self, system, payload):
            raw, diagnostics = super().complete_json(system, payload)
            if payload["role"] == "critic" and not payload["history"]:
                turn = json.loads(raw)
                review = turn["result"]
                review["verdict"] = "revise"
                review["checks"][0]["status"] = "issue"
                review["findings"] = [
                    {
                        "component_id": "answer",
                        "specialist": "architecture",
                        "reference": {"source": "pipeline_design", "path": "/components/3"},
                        "problem": "Dipendenza mancante",
                        "expected_change": "Collegare retrieval",
                        "claim": {"kind": "missing_dependency", "dependency": "retrieval"},
                    }
                ]
                raw = json.dumps(turn)
            return raw, diagnostics

    model = Model()
    value = run(lab, model, discussion_rounds=0)
    assert any(e["kind"] == "agent_output_rejected" and "dipende gia" in e["error"] for e in value["events"])
    assert not any(c["phase"].startswith("design-repair") for c in model.calls)
    assert value["report"]["design_review"]["verdict"] == "coherent"


def test_repair_checkpoint_retains_finished_specialists_and_resumes_only_failed_role(lab):
    from raglab.generation import ConfigurationError

    class Model(DesignModel):
        failed = False

        def complete_json(self, system, payload):
            if payload["phase"] == "pipeline-design-review":
                self.verdict = (
                    "revise"
                    if not any(c["phase"] == "pipeline-design-review" for c in self.calls)
                    else "coherent"
                )
            if payload["phase"] == "design-repair-1-graph_rag" and not self.failed:
                self.failed = True
                self.calls.append(copy.deepcopy(payload))
                raise ConfigurationError("Interruzione programmata offline")
            raw, diagnostics = super().complete_json(system, payload)
            if payload["phase"] == "pipeline-design-review" and self.verdict == "revise":
                turn = json.loads(raw)
                turn["result"]["findings"][0]["specialist"] = "documents"
                raw = json.dumps(turn)
            return raw, diagnostics

    model = Model()
    client, _, body = setup(lab, model)
    identifier = client.post(
        "/api/advisor/jobs", json={**body, "mode": "design", "discussion_rounds": 0}
    ).json()["id"]
    stopped = wait_job(client, identifier, target="failed")["report"]
    assert stopped["round"] == 1 and stopped["phase"] == "design_repair"
    assert stopped["repair_queue"] == ["graph_rag"]
    assert stopped["reports"]["documents"]["phase"] == "design-repair-1-documents"
    assert stopped["reports"]["context"]["phase"] == "design-repair-1-context"
    assert stopped["design_revision_history"][0]["review"]["verdict"] == "revise"
    assert (
        client.post(f"/api/advisor/jobs/{identifier}/resume", json={"retry_uncertain": True}).status_code
        == 200
    )
    completed = wait_job(client, identifier, target="completed")["report"]
    assert completed["design_review"]["verdict"] == "coherent"
    assert len([c for c in model.calls if c["phase"] == "design-repair-1-documents"]) == 1
    graph = next(c for c in model.calls if c["phase"] == "design-repair-1-graph_rag")
    assert graph["input"]["previous_domain_report"]["role"] == "graph_rag"
    assert "dipendenze" in graph["input"]["design_revision_feedback"]["activation_reason"]


def run(lab, model, **options):
    client, _, body = setup(lab, model)
    identifier = client.post("/api/advisor/jobs", json={**body, "mode": "design", **options}).json()["id"]
    return wait_job(client, identifier, target="completed")


def test_bad_analyst_requirement_returns_to_same_agent_before_propagation(lab):
    class Model(DesignModel):
        def complete_json(self, system, payload):
            raw, diagnostics = super().complete_json(system, payload)
            if payload["role"] == "analyst" and payload["phase"] == "brief" and not payload["history"]:
                turn = json.loads(raw)
                turn["result"]["requirements"] = ["Il reranking deve avvenire localmente"]
                raw = json.dumps(turn)
            return raw, diagnostics

    value = run(lab, Model(), constraints="Tutti i modelli via OpenRouter", discussion_rounds=0)
    assert any(e["kind"] == "agent_output_rejected" and e["role"] == "analyst" for e in value["events"])
    initial = value["report"]["initial_goal"]
    assert "Il reranking deve avvenire localmente" not in initial["requirements"]
    assert initial["requirement_sources"] and "Tutti i modelli via OpenRouter" in initial["must_preserve"]


def test_answer_reaches_question_author_without_repeating_delivered_questions(lab):
    class Model(DesignModel):
        def complete_json(self, system, payload):
            raw, diagnostics = super().complete_json(system, payload)
            turn = json.loads(raw)
            if payload["role"] not in {"analyst", "architecture", "critic"}:
                turn["result"]["messages"] = []
                if payload["role"] == "classic_rag" and payload["phase"] == "analysis-0-0":
                    turn["result"]["messages"] = [
                        {"to": "context", "kind": "question", "text": "Quale budget contesto?"}
                    ]
                if payload["role"] == "context":
                    turn["result"]["messages"] = [
                        {"to": m["from"], "kind": "answer", "text": "1800 token", "reply_to": m["id"]}
                        for m in payload["input"]["inbox"]
                        if m["kind"] == "question"
                    ]
            return json.dumps(turn), diagnostics

    model = Model()
    result = run(lab, model, discussion_rounds=2)
    replies = [
        c
        for c in model.calls
        if c["role"] == "classic_rag" and any(m["kind"] == "answer" for m in c["input"].get("inbox", []))
    ]
    assert len(replies) == 1
    assert result["report"]["unresolved_messages"] == []
    assert len([c for c in model.calls if c["role"] == "context"]) == 2


@pytest.mark.parametrize("with_question", [False, True])
def test_novera_answer_to_an_answer_does_not_hide_a_required_question(lab, monkeypatch, with_question):
    from raglab import observability

    run_dir = Path("documentazione/valutazioni/novera-counselor-runs/20261116T092845Z-9125cb")
    if not (run_dir / "result.json").is_file() or not (run_dir / "provider-calls.json").is_file():
        pytest.skip("Archivio valutazioni locale assente")
    original_question, original_answer = json.loads((run_dir / "result.json").read_text())["report"][
        "messages"
    ]
    original_call = next(
        row
        for row in json.loads((run_dir / "provider-calls.json").read_text())["calls"]
        if row["role"] == "graph_rag" and row["phase"] == "analysis-0-2"
    )
    original_report = json.loads(original_call["output"])["result"]
    observations = []

    class Observer:
        @contextmanager
        def start_as_current_observation(self, **observation):
            if observation["name"] == "consulente.messaggio_omesso":
                observations.append(observation["input"]["event"])
            yield self

        def update(self, **kwargs):
            pass

    monkeypatch.setattr(observability, "_client", Observer())

    class ReplayModel(DesignModel):
        def complete_json(self, system, payload):
            raw, diagnostics = super().complete_json(system, payload)
            turn = json.loads(raw)
            role, phase = payload["role"], payload["phase"]
            inbox = payload["input"].get("inbox", [])
            if phase == "analysis-0-0" and role in {"graph_rag", "classic_rag"}:
                turn["result"]["messages"] = (
                    [{key: original_question[key] for key in ("to", "kind", "text")}]
                    if role == "graph_rag"
                    else []
                )
            if phase == "analysis-0-1" and role == "classic_rag":
                turn["result"]["messages"][0]["text"] = original_answer["text"]
                if with_question:
                    turn["result"]["messages"].append(
                        {
                            "to": "graph_rag",
                            "kind": "question",
                            "text": "Quale confronto proponi?",
                        }
                    )
            if phase == "analysis-0-2" and role == "graph_rag":
                received = next(m for m in inbox if m["kind"] == "answer")
                valid_messages = turn["result"]["messages"]
                turn["result"] = copy.deepcopy(original_report)
                turn["result"]["messages"][0]["reply_to"] = received["id"]
                if payload["history"]:
                    turn["result"]["messages"] = valid_messages
            return json.dumps(turn), diagnostics

    model = ReplayModel()
    value = run(lab, model, discussion_rounds=2)
    reports, messages = value["report"]["reports"], value["report"]["messages"]
    retries = [c for c in model.calls if c["role"] == "graph_rag" and c["phase"] == "analysis-0-2"]
    assert len(retries) == (2 if with_question else 1)
    received = next(m for m in messages if m["from"] == "classic_rag" and m["kind"] == "answer")
    assert retries[0]["input"]["received_answer_ids"] == [received["id"]]
    assert "contributi al report" in retries[0]["input"]["task"]
    assert retries[0]["input"]["previous_domain_report"]["role"] == "graph_rag"
    expected = ExpertReport.model_validate(original_report).model_dump(mode="json")
    assert reports["graph_rag"]["report"]["graph_rag_candidates"] == expected["graph_rag_candidates"]
    assert not any(m["reply_to"] == received["id"] for m in messages)
    omitted = [event for event in value["events"] if event["kind"] == "agent_message_omitted"]
    if with_question:
        question = next(m for m in messages if m["from"] == "classic_rag" and m["kind"] == "question")
        assert retries[0]["input"]["pending_questions"] == [{"id": question["id"], "from": "classic_rag"}]
        assert "Rispondi alle domande ricevute" in retries[0]["input"]["task"]
        assert question["id"] in retries[1]["history"][0]["error"]
        assert "kind=answer di classic_rag" in retries[1]["history"][0]["error"]
        assert any(m["kind"] == "answer" and m["reply_to"] == question["id"] for m in messages)
        assert not omitted and not observations
    else:
        assert retries[0]["input"]["pending_questions"] == []
        assert "Rispondi alle domande ricevute" not in retries[0]["input"]["task"]
        assert len(omitted) == len(observations) == 1
        assert omitted[0]["reply_to"] == observations[0]["reply_to"] == received["id"]
        assert "report accettato" in omitted[0]["message"]
    assert value["report"]["unresolved_messages"] == []
    assert any(c["phase"] == "pipeline-design" for c in model.calls)


def test_negative_review_repairs_specialist_and_designer_with_detailed_feedback(lab):
    class Model(DesignModel):
        def complete_json(self, system, payload):
            if payload["phase"] == "pipeline-design-review":
                self.verdict = (
                    "revise"
                    if not any(c["phase"] == "pipeline-design-review" for c in self.calls)
                    else "coherent"
                )
            return super().complete_json(system, payload)

    model = Model()
    result = run(lab, model, max_rounds=2, discussion_rounds=0)["report"]
    assert result["design_review"]["verdict"] == "coherent"
    repair = next(c for c in model.calls if c["phase"] == "design-repair-1-context")
    assert repair["input"]["design_revision_feedback"]["assigned_findings"][0]["expected_change"]
    designs = [c for c in model.calls if c["phase"] == "pipeline-design"]
    assert len(designs) == 2 and designs[1]["input"]["revision_feedback"]["findings"]
    assert result["design_revision_history"][0]["specialists"] == ["context"]
    assert result["reports"]["context"]["report"]["revision_responses"][0]["status"] == "corrected"
    assert result["pipeline_design"]["revision_responses"][0]["problem"]
    reviews = [c for c in model.calls if c["phase"] == "pipeline-design-review"]
    assert reviews[1]["input"]["previous_review"]["verdict"] == "revise"
    assert result["design_readiness"]["compilation_status"] == "no_recipe"
    assert result["design_readiness"]["quality_measured"] is False


def test_negative_review_stops_at_cap_without_fabricating_approval(lab):
    model = DesignModel(verdict="revise")
    report = run(lab, model, max_rounds=2, discussion_rounds=0)["report"]
    assert report["design_readiness"]["revision_exhausted"]
    assert report["design_review"]["verdict"] == "revise"
    assert len([c for c in model.calls if c["phase"] == "pipeline-design"]) == 2


def test_missing_specialist_configuration_requires_explicit_decision(lab):
    class Model(DesignModel):
        def complete_json(self, system, payload):
            raw, diagnostics = super().complete_json(system, payload)
            if payload["role"] == "prompt" and not payload["history"]:
                turn = json.loads(raw)
                turn["result"].pop("configuration_status", None)
                turn["result"].pop("configuration_reason", None)
                raw = json.dumps(turn)
            return raw, diagnostics

    value = run(lab, Model(), discussion_rounds=0)
    assert any(e["kind"] == "agent_output_rejected" and e["role"] == "prompt" for e in value["events"])
    report = value["report"]["reports"]["prompt"]["report"]
    assert report["configuration_status"] == "not_needed" and report["configuration_reason"]


def test_critic_reads_corpus_through_tool_and_receives_result(lab):
    class Model(DesignModel):
        def complete_json(self, system, payload):
            if payload["role"] == "critic" and not payload["history"]:
                self.calls.append(copy.deepcopy(payload))
                doc = payload["input"]["corpus_profile"]["documents"][0]
                return json.dumps(
                    {
                        "action": "tool",
                        "tool": {"name": "read_passage", "arguments": {"document_id": doc["id"]}},
                    }
                ), {"cost": 0}
            raw, diagnostics = super().complete_json(system, payload)
            if payload["role"] == "critic":
                turn = json.loads(raw)
                turn["result"]["checks"][0]["references"] = [
                    {"source": "tool_observations", "path": "/0/result/text"}
                ]
                raw = json.dumps(turn)
            return raw, diagnostics

    model = Model()
    value = run(lab, model, discussion_rounds=0)
    assert any(
        e["kind"] == "tool_finished" and e["tool"] == "read_passage" and e["ok"] for e in value["events"]
    )
    final = next(c for c in model.calls if c["role"] == "critic" and c["history"])
    assert final["history"][0]["result"]["text"]
