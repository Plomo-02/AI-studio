"""Conceptual pipeline contract, independent of executable Flowgraph nodes and ports."""

from typing import Literal

from pydantic import Field, model_validator

from raglab.advisor.specifications import FlowgraphRecipe, RevisionResponse
from raglab.models import Contract

THEORETICAL_RULES = {
    "requirements_origin": "I requisiti derivano dalla richiesta e dai vincoli originali. "
    "Statistiche del corpus, nodi correnti e convenzioni del prodotto non sono requisiti dell'utente.",
    "model_gateway": "L'esecuzione attuale dei modelli, inclusi embedding e reranking, passa da OpenRouter. "
    "Parsing, ricerca BM25, calcolo e orchestrazione possono essere locali; "
    "non descrivere l'inferenza LLM via API come inferenza locale. "
    "Il progetto di produzione puo raccomandare modelli locali, ma deve indicarli come "
    "capability non ancora eseguibile nell'app e non inserirli in ricette compilabili. "
    "I vincoli espliciti dell'utente valgono anche per le alternative.",
    "metrics": {
        "precision_at_k": "Misura quanti chunk recuperati intersecano evidenze annotate; "
        "non misura precisione o correttezza delle citazioni.",
        "citation_validity": "Verifica i riferimenti e gli intervalli citati; "
        "non dimostra il supporto delle affermazioni.",
        "faithfulness": "Valuta se le affermazioni sono supportate dal contesto; "
        "un giudizio del modello non e una garanzia.",
    },
}


def ground_goal(goal, payload):
    """Keep hard requirements literal; interpretation belongs in assumptions."""
    sources = {key: payload.get(key, "") for key in ("request", "constraints", "user_clarification")}
    constraint = sources["constraints"]
    if constraint and constraint not in goal["must_preserve"]:
        goal["must_preserve"].append(constraint)
    evidence = []
    for field in ("requirements", "must_preserve"):
        for index, text in enumerate(goal[field]):
            source = next((key for key, value in sources.items() if text and text in value), None)
            if source is None:
                raise ValueError(
                    f"{field}/{index}: requisito senza citazione letterale originale. "
                    "Copia il requisito dalla richiesta; sposta interpretazioni e scelte in assumptions."
                )
            evidence.append({"field": field, "index": index, "source": source, "quote": text})
    goal["requirement_sources"] = evidence
    return goal


def check_messages(role, report, inbox, *, require_answers=False, omit_acknowledgments=False):
    from raglab.advisor.models import EXPERTS

    received = {m["id"]: m for m in inbox}
    questions = {m["id"]: m["from"] for m in inbox if m["kind"] == "question"}
    replied = set()
    omitted = {}
    for position, message in enumerate(report.get("messages", [])):
        if message["to"] not in EXPERTS:
            raise ValueError("Destinatario non consultabile: scegli uno specialista dalla directory")
        if message["to"] == role:
            raise ValueError("Automessaggio vietato: scegli lo specialista competente o messages=[]")
        if message["kind"] == "answer":
            reply_to = message.get("reply_to")
            original = received.get(reply_to)
            if (
                omit_acknowledgments
                and not questions
                and original is not None
                and original["kind"] == "answer"
                and original["from"] == message["to"]
                and original["to"] == role
            ):
                omitted[position] = original
                continue
            if reply_to not in questions:
                target = (
                    f"un messaggio kind={original['kind']} di {original['from']}"
                    if original
                    else ("un ID assente dall'inbox")
                )
                expected = (
                    f"Domande ricevute (reply_to → to): {questions}."
                    if questions
                    else "Nessuna domanda ricevuta: usa le risposte nel report e rimuovi kind=answer."
                )
                raise ValueError(f"reply_to={reply_to!r} indica {target}. {expected}")
            if message["to"] != questions[reply_to]:
                raise ValueError(
                    f"Per reply_to={reply_to!r} usa to={questions[reply_to]!r}, mittente della domanda."
                )
            if require_answers and reply_to in replied:
                raise ValueError(f"Risposta duplicata per la domanda {reply_to!r}: inviane una sola.")
            replied.add(reply_to)
        elif message.get("reply_to") is not None:
            raise ValueError("reply_to e riservato alle risposte")
    if require_answers and (missing := questions.keys() - replied):
        expected = {qid: questions[qid] for qid in sorted(missing)}
        raise ValueError(
            "Ogni domanda ricevuta richiede una risposta: kind=answer, reply_to=ID, "
            "answer_status=answered|blocked|declined e text con risposta o motivo. "
            f"Domande ancora senza risposta (reply_to → to): {expected}"
        )
    return omitted


def check_revision_responses(result, findings):
    expected = {(f["component_id"], f["problem"]) for f in findings}
    responses = result.get("revision_responses", [])
    actual = {(r["component_id"], r["problem"]) for r in responses}
    if not expected and responses:
        raise ValueError(
            "Nessun finding assegnato: revision_responses deve essere [] o omesso. "
            "Messaggi irrisolti e raccomandazioni non sono rilievi del critico."
        )
    if actual != expected or len(actual) != len(responses):
        raise ValueError(
            "revision_responses deve rispondere una volta a ogni finding assegnato: "
            "component_id, problem, status=corrected|contested|unresolved, explanation"
        )


class DesignComponent(Contract):
    id: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_-]{0,49}$")
    name: str = Field(min_length=1, max_length=120)
    stage: Literal[
        "ingestion",
        "indexing",
        "query",
        "retrieval",
        "context",
        "generation",
        "tools",
        "memory",
        "evaluation",
    ]
    responsibility: str = Field(min_length=1, max_length=1500)
    approach: str = Field(min_length=1, max_length=1500)
    rationale: str = Field(min_length=1, max_length=1500)
    inputs: list[str] = Field(min_length=1, max_length=12)
    outputs: list[str] = Field(min_length=1, max_length=12)
    depends_on: list[str] = Field(default_factory=list, max_length=20)


class RequirementCoverage(Contract):
    requirement: str = Field(min_length=1, max_length=1000)
    component_ids: list[str] = Field(min_length=1, max_length=20)
    verification: str = Field(min_length=1, max_length=1500)


class DesignAlternative(Contract):
    name: str = Field(min_length=1, max_length=120)
    approach: str = Field(min_length=1, max_length=1500)
    tradeoff: str = Field(min_length=1, max_length=1500)
    decision_test: str = Field(min_length=1, max_length=1500)


class DesignPolicies(Contract):
    factual_claims: str = Field(min_length=1, max_length=1500)
    calculations: str = Field(min_length=1, max_length=1500)
    abstention: str = Field(min_length=1, max_length=1500)
    untrusted_content: str = Field(min_length=1, max_length=1500)


class DesignEvaluation(Contract):
    baseline: str = Field(min_length=1, max_length=1500)
    dev_cases: list[str] = Field(min_length=1, max_length=15)
    metrics: list[str] = Field(min_length=1, max_length=15)
    acceptance_criteria: list[str] = Field(min_length=1, max_length=15)


class PipelineDesign(Contract):
    schema_version: Literal[1] = 1
    artifact_type: Literal["pipeline_design"] = "pipeline_design"
    title: str = Field(min_length=1, max_length=120)
    summary: str = Field(min_length=1, max_length=3000)
    components: list[DesignComponent] = Field(min_length=1, max_length=24)
    requirements_coverage: list[RequirementCoverage] = Field(min_length=1, max_length=25)
    policies: DesignPolicies
    alternatives: list[DesignAlternative] = Field(min_length=1, max_length=5)
    evaluation: DesignEvaluation
    assumptions: list[str] = Field(default_factory=list, max_length=15)
    open_questions: list[str] = Field(default_factory=list, max_length=10)
    implementation_notes: list[str] = Field(default_factory=list, max_length=15)
    flowgraph_recipe: FlowgraphRecipe | None = None
    revision_responses: list[RevisionResponse] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def dependencies(self):
        by_id = {component.id: component for component in self.components}
        if len(by_id) != len(self.components):
            raise ValueError("ID dei componenti teorici duplicati")
        pending = {}
        for component in self.components:
            missing = set(component.depends_on) - by_id.keys()
            if missing:
                raise ValueError(f"Dipendenze teoriche sconosciute per {component.id}: {sorted(missing)}")
            pending[component.id] = set(component.depends_on)
        for requirement in self.requirements_coverage:
            if set(requirement.component_ids) - by_id.keys():
                raise ValueError("Copertura requisito con componente teorico sconosciuto")
        # Feedback loops belong inside a component's approach, not in resource dependencies.
        while pending:
            ready = {key for key, dependencies in pending.items() if not dependencies}
            if not ready:
                raise ValueError("Ciclo nelle dipendenze teoriche; descrivi i loop dentro un componente")
            pending = {key: dependencies - ready for key, dependencies in pending.items() if key not in ready}
        return self


ReviewCriterion = Literal[
    "goal_fit",
    "end_to_end",
    "evidence_policy",
    "complexity",
    "testability",
    "assumptions",
]
REVIEW_CRITERIA = (
    "goal_fit",
    "end_to_end",
    "evidence_policy",
    "complexity",
    "testability",
    "assumptions",
)


class ReviewReference(Contract):
    source: Literal[
        "goal",
        "pipeline_design",
        "corpus_profile",
        "specialist_reports",
        "method_rules",
        "tool_observations",
        "verified_facts",
    ]
    path: str = Field(pattern=r"^/", min_length=2, max_length=300)


class DesignCheck(Contract):
    criterion: ReviewCriterion
    status: Literal["pass", "issue", "unknown"]
    explanation: str = Field(min_length=1, max_length=1500)
    references: list[ReviewReference] = Field(min_length=1, max_length=8)


class FindingClaim(Contract):
    kind: Literal["semantic", "missing_dependency", "parameter_change"] = "semantic"
    dependency: str | None = None
    node_type: str | None = None
    parameter: str | None = None

    @model_validator(mode="after")
    def complete(self):
        if self.kind == "missing_dependency" and not self.dependency:
            raise ValueError("missing_dependency richiede dependency")
        if self.kind == "parameter_change" and (not self.node_type or not self.parameter):
            raise ValueError("parameter_change richiede node_type e parameter")
        return self


def verified_design_facts(design):
    from raglab.generation import grounded_generation_contract
    from raglab.graph_studio import node_catalog

    return {
        "components": {
            c["id"]: {key: c[key] for key in ("depends_on", "inputs", "outputs")}
            for c in design["components"]
        },
        "node_types": sorted(n["type"] for n in node_catalog()),
        "configurable_parameters": {
            n["type"]: sorted(n["schema"].get("properties", {})) for n in node_catalog()
        },
        "scope": "Fatti estratti dal progetto e dai contratti; nessuna prova di qualita semantica.",
        "runtime_behaviours": {"generate": grounded_generation_contract()},
    }


class DesignFinding(Contract):
    component_id: str
    specialist: Literal[
        "documents",
        "chunking",
        "graph_rag",
        "classic_rag",
        "query",
        "context",
        "architecture",
        "prompt",
        "tools",
        "memory",
    ]
    reference: ReviewReference
    problem: str = Field(min_length=1, max_length=1500)
    expected_change: str = Field(min_length=1, max_length=1500)
    claim: FindingClaim = Field(default_factory=FindingClaim)


class DesignReview(Contract):
    schema_version: Literal[2] = 2
    verdict: Literal["coherent", "revise", "insufficient_information"]
    summary: str = Field(min_length=1, max_length=2500)
    checks: list[DesignCheck] = Field(min_length=6, max_length=6)
    issues: list[str] = Field(default_factory=list, max_length=20)
    findings: list[DesignFinding] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def consistent_verdict(self):
        if {check.criterion for check in self.checks} != set(REVIEW_CRITERIA):
            raise ValueError("La revisione teorica deve coprire tutti e sei i criteri una sola volta")
        if self.verdict == "coherent" and (
            self.issues or self.findings or any(c.status != "pass" for c in self.checks)
        ):
            raise ValueError("Un progetto con problemi o criteri ignoti non puo essere dichiarato coerente")
        if self.verdict == "revise" and not any(c.status == "issue" for c in self.checks):
            raise ValueError("Una revisione richiesta deve indicare almeno un criterio con problema")
        if self.verdict == "insufficient_information" and not any(c.status == "unknown" for c in self.checks):
            raise ValueError("Le informazioni insufficienti richiedono almeno un criterio ignoto")
        return self


def check_review_references(review, payload, *, require_findings=False):
    """Resolve evidence pointers; existence is not proof of semantic support."""
    review = DesignReview.model_validate(review)
    resolved = 0
    if require_findings and review.verdict == "revise" and not review.findings:
        raise ValueError(
            "La revisione negativa richiede findings con componente, specialista e correzione attesa"
        )
    components = {c["id"] for c in payload["pipeline_design"]["components"]}
    for finding in review.findings:
        if finding.component_id not in components:
            raise ValueError("Componente della correzione inesistente")
        claim = finding.claim
        facts = verified_design_facts(payload["pipeline_design"])
        if claim.kind == "missing_dependency":
            if claim.dependency in components:
                if claim.dependency == finding.component_id:
                    raise ValueError("Dipendenza richiesta riferita allo stesso componente")
                if claim.dependency in facts["components"][finding.component_id]["depends_on"]:
                    raise ValueError(
                        f"Rilievo contraddetto dal progetto: {finding.component_id} "
                        f"dipende gia da {claim.dependency}"
                    )
            elif claim.dependency != claim.node_type or claim.node_type not in facts["node_types"]:
                raise ValueError(
                    "Una dipendenza nuova richiede dependency uguale a un node_type "
                    f"del catalogo: {facts['node_types']}"
                )
        if claim.kind == "parameter_change":
            fields = facts["configurable_parameters"].get(claim.node_type)
            if fields is None or claim.parameter not in fields:
                raise ValueError(
                    f"Correzione non supportata: {claim.node_type}.{claim.parameter}; "
                    f"parametri configurabili: {fields}"
                )
    checks = [(check.criterion, check.references) for check in review.checks]
    checks += [("finding", [finding.reference]) for finding in review.findings]
    for criterion, references in checks:
        for reference in references:
            try:
                value = payload[reference.source]
                for token in reference.path[1:].split("/"):
                    token = token.replace("~1", "/").replace("~0", "~")
                    if isinstance(value, list):
                        if not token.isdecimal() or (len(token) > 1 and token.startswith("0")):
                            raise KeyError(token)
                        value = value[int(token)]
                    elif isinstance(value, dict):
                        value = value[token]
                    else:
                        raise KeyError(token)
            except (KeyError, IndexError, TypeError):
                raise ValueError(
                    f"Riferimento della revisione inesistente: {criterion}, "
                    f"{reference.source}{reference.path}"
                ) from None
            resolved += 1
    return {"status": "passed", "resolved_references": resolved, "semantic_support": "not_verified"}
