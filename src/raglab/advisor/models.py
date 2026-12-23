from typing import Any, Literal

from pydantic import Field, model_validator

from raglab.advisor.specifications import (
    CompilationDecisions,
    ContextSpecification,
    GenerationSpecification,
    GraphRAGSpecification,
    QuerySpecification,
    RetrievalSpecification,
    RevisionResponse,
)
from raglab.graphs import Graph
from raglab.knowledge.models import BuildConfig
from raglab.models import ChunkConfig, Contract
from raglab.pdf_models import ParseConfig
from raglab.pipeline_models import MemoryConfig, ModelName

Role = Literal[
    "analyst",
    "coordinator",
    "documents",
    "chunking",
    "graph_rag",
    "classic_rag",
    "rag_supervisor",
    "query",
    "context",
    "architecture",
    "prompt",
    "tools",
    "memory",
    "assembler",
    "critic",
    "verifier",
]
EXPERTS = (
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
)
LABELS = {
    "analyst": "Analista del progetto",
    "coordinator": "Coordinatore operativo",
    "documents": "Documenti, parsing e OCR",
    "chunking": "Chunking e indici",
    "graph_rag": "Esperto GraphRAG",
    "classic_rag": "Ricerca lessicale e vettoriale",
    "rag_supervisor": "Supervisore RAG",
    "query": "Preparazione delle query",
    "context": "Risultati e contesto",
    "architecture": "Architetture agentiche",
    "prompt": "Prompt e modelli",
    "tools": "Tool e MCP",
    "memory": "Memoria della pipeline",
    "assembler": "Architetto assemblatore",
    "critic": "Critico trasversale",
    "verifier": "Verificatore indipendente",
}
LABELS_EN = {
    "analyst": "Project Analyst",
    "coordinator": "Operations Coordinator",
    "documents": "Documents, Parsing & OCR",
    "chunking": "Chunking & Indexes",
    "graph_rag": "GraphRAG Specialist",
    "classic_rag": "Lexical & Vector Search",
    "rag_supervisor": "RAG Supervisor",
    "query": "Query Preparation",
    "context": "Results & Context",
    "architecture": "Agentic Architectures",
    "prompt": "Prompts & Models",
    "tools": "Tools & MCP",
    "memory": "Pipeline Memory",
    "assembler": "Pipeline Assembler",
    "critic": "Cross-Domain Critic",
    "verifier": "Independent Verifier",
}


def get_role_labels(locale: str | None = None) -> dict[str, str]:
    """Return advisor role labels localized for the requested or current UI locale."""
    from raglab.i18n import get_locale, normalize_locale

    resolved = normalize_locale(locale) if locale is not None else get_locale()
    return dict(LABELS if resolved == "it" else LABELS_EN)


class AdvisorModelPolicy(Contract):
    model: ModelName = "z-ai/glm-5.3-flash"
    reasoning_enabled: bool = True
    reasoning_effort: Literal["low", "high", "max"] = "low"
    max_output_tokens: int = Field(default=16384, ge=1024, le=65536)
    timeout_seconds: float = Field(default=300, gt=0, le=300)
    max_total_tokens: int = Field(default=1000000, ge=10000, le=1000000)
    providers: tuple[str, ...] = ("z-ai",)

    @model_validator(mode="after")
    def reasoning_required(self):
        if not self.reasoning_enabled:
            raise ValueError("La policy del counselor con reasoning_effort richiede ragionamento attivo")
        return self


class AdvisorRequest(Contract):
    name: str = Field(default="Progetto suggerito", min_length=1, max_length=100)
    goal: str = Field(min_length=10, max_length=10000)
    mode: Literal["improve", "create", "explain", "design"] = "improve"
    index_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    graph: Graph | None = None
    dataset_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    constraints: str = Field(default="", max_length=5000)
    models: dict[Role, ModelName] = Field(default_factory=dict, max_length=16)
    model_policy: AdvisorModelPolicy | None = Field(default_factory=AdvisorModelPolicy)
    max_rounds: int = Field(default=2, ge=1, le=3)
    discussion_rounds: int = Field(default=1, ge=0, le=2)
    max_candidates: int = Field(default=2, ge=1, le=3)
    max_api_calls: int = Field(default=64, ge=8, le=300)
    max_estimated_tokens: int = Field(default=10000000, ge=10000, le=10000000)
    max_tool_calls: int = Field(default=64, ge=0, le=300)
    evaluate: bool = False
    prepare_resources: bool = False
    max_dev_questions: int = Field(default=10, ge=1, le=50)
    objective: Literal[
        "evidence_recall_at_5",
        "ndcg_at_k",
        "mrr_at_k",
        "precision_at_k",
        "context_evidence_recall",
        "faithfulness",
        "answer_relevance",
        "answer_correctness",
    ] = "evidence_recall_at_5"
    max_query_calls: int = Field(default=8, ge=1, le=30)
    max_query_tokens: int = Field(default=100000, ge=1000, le=500000)
    latency_limit_ms: float | None = Field(default=None, gt=0)
    query_cost_limit_usd: float | None = Field(default=None, gt=0)
    minimum_improvement: float = Field(default=0, ge=0, le=1)

    @model_validator(mode="after")
    def design_only(self):
        if self.mode == "design" and (self.evaluate or self.prepare_resources):
            raise ValueError("Il progetto teorico non esegue benchmark o preparazioni di risorse")
        return self


class RequirementSource(Contract):
    field: Literal["requirements", "must_preserve"]
    index: int = Field(ge=0)
    source: Literal["request", "constraints", "user_clarification"]
    quote: str


class GoalSpec(Contract):
    purpose: str = Field(min_length=1, max_length=2500)
    tasks: list[str] = Field(default_factory=list, max_length=20)
    requirements: list[str] = Field(default_factory=list, max_length=25)
    must_preserve: list[str] = Field(default_factory=list, max_length=25)
    assumptions: list[str] = Field(default_factory=list, max_length=20)
    success_criteria: list[str] = Field(default_factory=list, max_length=20)
    needs_memory: bool = False
    needs_tools: bool = False
    clarification_questions: list[str] = Field(default_factory=list, max_length=3)
    requirement_sources: list[RequirementSource] = Field(default_factory=list)


class Assignment(Contract):
    role: Literal[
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
    task: str = Field(min_length=1, max_length=2000)


class Plan(Contract):
    summary: str = Field(min_length=1, max_length=2500)
    assignments: list[Assignment] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def unique(self):
        if len({a.role for a in self.assignments}) != len(self.assignments):
            raise ValueError("Un solo incarico per esperto")
        return self


class Message(Contract):
    to: Role
    kind: Literal["question", "constraint", "objection", "answer", "proposal"] = "question"
    text: str = Field(min_length=1, max_length=2000)
    reply_to: str | None = None
    answer_status: Literal["answered", "blocked", "declined"] = "answered"


class ExpertReport(Contract):
    summary: str = Field(min_length=1, max_length=4000)
    findings: list[str] = Field(default_factory=list, max_length=15)
    source_refs: list[str] = Field(default_factory=list, max_length=30)
    recommendations: list[str] = Field(default_factory=list, max_length=15)
    assumptions: list[str] = Field(default_factory=list, max_length=10)
    capability_gaps: list[str] = Field(default_factory=list, max_length=10)
    utility_probability: float | None = Field(default=None, ge=0, le=1)
    confidence: Literal["low", "medium", "high"] = "low"
    confidence_reasons: list[str] = Field(default_factory=list, max_length=10)
    calibration: Literal["uncalibrated"] = "uncalibrated"
    messages: list[Message] = Field(default_factory=list, max_length=6)
    chunking_candidates: list[ChunkConfig] = Field(default_factory=list, max_length=3)
    parsing_candidates: list[ParseConfig] = Field(default_factory=list, max_length=3)
    memory_candidates: list[MemoryConfig] = Field(default_factory=list, max_length=3)
    graph_rag_candidates: list[GraphRAGSpecification] = Field(default_factory=list, max_length=3)
    retrieval_candidates: list[RetrievalSpecification] = Field(default_factory=list, max_length=3)
    context_candidates: list[ContextSpecification] = Field(default_factory=list, max_length=3)
    generation_candidates: list[GenerationSpecification] = Field(default_factory=list, max_length=3)
    query_candidates: list[QuerySpecification] = Field(default_factory=list, max_length=3)
    test_suggestions: list[str] = Field(default_factory=list, max_length=10)
    configuration_status: Literal["unspecified", "proposed", "not_needed", "blocked"] = "unspecified"
    configuration_reason: str = Field(default="", max_length=1500)
    revision_responses: list[RevisionResponse] = Field(default_factory=list, max_length=20)


class Resource(Contract):
    key: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_-]{0,49}$")
    kind: Literal["index", "dense", "knowledge"]
    source: str = Field(default="base", max_length=64)
    chunking: ChunkConfig | None = None
    parsing: ParseConfig | None = None
    knowledge: BuildConfig | None = None

    @model_validator(mode="after")
    def configuration(self):
        if self.kind == "index" and not (self.chunking or self.parsing):
            raise ValueError("Indice nuovo senza configurazione: riusa l'indice base con resources=[]")
        if self.kind == "knowledge" and self.knowledge is None:
            raise ValueError("La risorsa knowledge richiede la configurazione di estrazione")
        if self.kind != "index" and (self.chunking or self.parsing):
            raise ValueError("Parsing e chunking appartengono soltanto a risorse index")
        if self.kind != "knowledge" and self.knowledge:
            raise ValueError("L'estrazione appartiene soltanto a risorse knowledge")
        return self


class Candidate(Contract):
    id: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_-]{0,49}$")
    name: str = Field(min_length=1, max_length=100)
    rationale: list[str] = Field(min_length=1, max_length=20)
    requirements_coverage: list[str] = Field(default_factory=list, max_length=25)
    tradeoffs: list[str] = Field(default_factory=list, max_length=15)
    graph: Graph
    resources: list[Resource] = Field(default_factory=list, max_length=12)
    bindings: dict[str, str] = Field(default_factory=dict, max_length=30)
    capability_gaps: list[str] = Field(default_factory=list, max_length=15)
    specialist_decisions: CompilationDecisions | None = None

    @model_validator(mode="after")
    def reserved_identifier(self):
        if self.id == "baseline":
            raise ValueError("baseline e riservato alla configurazione di controllo")
        if self.graph.kind != "query":
            raise ValueError("Il consulente produce grafi query di AI Studio")
        self.graph.normalized().validate_graph()
        return self


class Bundle(Contract):
    schema_version: Literal[1] = 1
    summary: str = Field(min_length=1, max_length=4000)
    candidates: list[Candidate] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def unique(self):
        if len({c.id for c in self.candidates}) != len(self.candidates):
            raise ValueError("ID dei candidati duplicati")
        return self


class Review(Contract):
    accepted: bool
    summary: str = Field(min_length=1, max_length=3000)
    issues: list[str] = Field(default_factory=list, max_length=20)
    revise_roles: list[Role] = Field(default_factory=list, max_length=10)


class ToolRequest(Contract):
    name: str = Field(min_length=1, max_length=80)
    arguments: dict[str, Any] = Field(default_factory=dict)


class AgentTurn(Contract):
    action: Literal["tool", "finish"]
    tool: ToolRequest | None = None
    result: dict[str, Any] | None = None
