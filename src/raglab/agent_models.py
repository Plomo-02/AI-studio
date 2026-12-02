"""Contratti dei nodi componibili; i segreti MCP rimangono nel workspace."""

from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from raglab.models import Contract
from raglab.pipeline_models import MemoryConfig, ModelName, ProviderId

HEX_ID_PATTERN = r"^[0-9a-f]{32}$"


def _validate_unique_hex_ids(value: list[str] | tuple[str, ...]) -> list[str]:
    if len(value) != len(set(value)) or any(
        len(item) != 32 or any(c not in "0123456789abcdef" for c in item) for item in value
    ):
        raise ValueError("I riferimenti ai tool devono essere ID univoci di 32 caratteri esadecimali")
    return list(value)


class IndexRefConfig(Contract):
    index_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class InlineSkillRef(Contract):
    skill_id: str = Field(pattern=HEX_ID_PATTERN)
    mode: Literal["on_demand", "always_on"] = "on_demand"


class InlineToolsSpec(Contract):
    enabled: list[Literal["search", "read_document", "calculator"]] = Field(default_factory=list)
    custom_endpoint_tools: list[str] = Field(default_factory=list, max_length=100)
    custom_python_tools: list[str] = Field(default_factory=list, max_length=100)

    @field_validator("custom_endpoint_tools", "custom_python_tools")
    @classmethod
    def valid_tool_ids(cls, value: list[str]) -> list[str]:
        return _validate_unique_hex_ids(value)


class InlineMCPConnectionRef(Contract):
    connection_id: str = Field(pattern=HEX_ID_PATTERN)
    tools_selection: Literal["all", "subset"] = "all"
    allowed_tools: tuple[str, ...] = Field(default=(), max_length=100)
    allow_writes: bool = False

    @field_validator("tools_selection", mode="before")
    @classmethod
    def normalize_tools_selection(cls, value: Any) -> Any:
        if value == "selected":
            return "subset"
        return value


class AgentConfig(Contract):
    prompt: str = Field(
        default="Rispondi alla domanda in italiano. Usa gli strumenti collegati quando servono.",
        max_length=12000,
    )
    model: ModelName | None = None
    provider_id: ProviderId | None = None
    max_steps: int = Field(default=3, ge=1, le=8)
    max_tool_calls: int = Field(default=3, ge=0, le=16)
    max_output_tokens: int = Field(default=768, ge=128, le=2048)
    context_tokens: int = Field(default=2400, ge=128, le=8000)
    top_k: int = Field(default=5, ge=1, le=50)
    retrieval_mode: Literal["bm25", "dense", "hybrid"] = "bm25"
    candidate_k: int = Field(default=20, ge=1, le=200)
    rrf_k: int = Field(default=60, ge=1, le=1000)
    min_score: float | None = Field(default=None, ge=-1, allow_inf_nan=False)
    require_sources: bool = False
    citation_policy: Literal["corpus", "corpus_or_calculator"] = "corpus"
    memory: MemoryConfig | None = None
    skills: tuple[InlineSkillRef, ...] = Field(default=(), max_length=50)
    inline_tools: InlineToolsSpec | None = None
    inline_mcp_connections: tuple[InlineMCPConnectionRef, ...] = Field(default=(), max_length=32)

    @model_validator(mode="after")
    def candidate_budget(self) -> "AgentConfig":
        if self.retrieval_mode == "hybrid" and self.candidate_k < self.top_k:
            raise ValueError("candidate_k deve essere almeno top_k per la ricerca ibrida")
        return self


class LoopConfig(AgentConfig):
    max_iterations: int = Field(default=3, ge=1, le=8)
    reviewer_model: ModelName | None = None
    reviewer_provider_id: ProviderId | None = None
    review_prompt: str = Field(
        default=(
            "Verifica correttezza, completezza e rispetto della richiesta. Accetta solo una "
            "risposta adeguata."
        ),
        max_length=12000,
    )
    on_limit: Literal["abstain", "last_answer"] = "abstain"


class RouterConfig(Contract):
    prompt: str = Field(default="Scegli il percorso più adatto alla domanda.", max_length=12000)
    model: ModelName | None = None
    provider_id: ProviderId | None = None
    mode: Literal["llm", "keywords", "jev", "laya"] = "llm"
    route_a: str = Field(default="Ricerca nei documenti", min_length=1, max_length=200)
    route_b: str = Field(default="Altra elaborazione", min_length=1, max_length=200)
    keywords: list[str] = Field(default_factory=list, max_length=100)
    max_output_tokens: int = Field(default=256, ge=128, le=1024)
    connection_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    decision_model: str = Field(default="jev-latest", min_length=1, max_length=200)
    confidence_threshold: float = Field(default=0.6, ge=0, le=1)
    fallback: Literal["a", "b"] = "b"


class ComplexityConfig(RouterConfig):
    prompt: str = (
        "Valuta la difficoltà della domanda: semplice se basta una risposta diretta, "
        "difficile se richiede più passaggi, analisi o strumenti."
    )
    route_a: str = "Facile · risposta diretta"
    route_b: str = "Difficile · ragionamento e strumenti"
    easy_model: ModelName = "openai/gpt-4.1-mini"
    hard_model: ModelName = "openai/gpt-4.1"


class DecisionConfig(RouterConfig):
    mode: Literal["jev", "laya"] = "jev"
    question_type: Literal["choice", "noul", "score"] = "choice"
    threshold: float = Field(default=0.5, ge=0, le=1)


class ToolsConfig(Contract):
    enabled: list[Literal["search", "read_document", "calculator"]] = Field(
        default_factory=lambda: ["search", "read_document", "calculator"]
    )
    custom_tools: list[str] = Field(default_factory=list, max_length=100)

    @field_validator("custom_tools")
    @classmethod
    def valid_tools(cls, value):
        return _validate_unique_hex_ids(value)


class MCPToolsConfig(Contract):
    connection_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    allowed_tools: list[str] = Field(default_factory=list, max_length=100)
    allow_writes: bool = False
    tools_selection: Literal["all", "selected"] = "all"


class MergeConfig(Contract):
    top_k: int = Field(default=20, ge=1, le=200)


AGENTS = {"agent", "react_agent", "self_rag", "reflection_agent", "agent_loop"}
NEW_PARAMETERS = {
    **dict.fromkeys(AGENTS, AgentConfig),
    "agent_loop": LoopConfig,
    "router": RouterConfig,
    "complexity_router": ComplexityConfig,
    "decision": DecisionConfig,
    "tools": ToolsConfig,
    "mcp_tools": MCPToolsConfig,
    "tools_merge": None,
    "evidence_merge": MergeConfig,
    "answer_merge": None,
    "index_ref": IndexRefConfig,
}
NEW_PORTS = {
    **{
        kind: (
            {
                "query": "Query",
                "index": "IndexRef",
                "evidence": "Evidence[]",
                "previous": "Answer",
                "tools": "Toolset",
                "mcp": "Toolset",
                "model": "ModelRef",
            },
            {"answer": "Answer", "query": "Query", "evidence": "Evidence[]"},
        )
        for kind in AGENTS
    },
    "router": ({"query": "Query", "previous": "Answer"}, {"route_a": "Query", "route_b": "Query"}),
    "decision": (
        {"query": "Query", "previous": "Answer"},
        {"route_a": "Query", "route_b": "Query", "decision": "Decision"},
    ),
    "complexity_router": (
        {"query": "Query", "previous": "Answer"},
        {"route_a": "Query", "route_b": "Query", "query": "Query", "model": "ModelRef"},
    ),
    "tools": ({}, {"tools": "Toolset"}),
    "mcp_tools": ({}, {"tools": "Toolset"}),
    "tools_merge": ({"a": "Toolset", "b": "Toolset"}, {"tools": "Toolset"}),
    "evidence_merge": ({"a": "Evidence[]", "b": "Evidence[]"}, {"evidence": "Evidence[]"}),
    "answer_merge": ({"a": "Answer", "b": "Answer"}, {"answer": "Answer"}),
}
OPTIONAL_INPUTS = {
    **{kind: {"index", "evidence", "previous", "tools", "mcp", "model"} for kind in AGENTS},
    "self_rag": {"evidence", "previous", "tools", "mcp", "model"},
    "router": {"previous"},
    "decision": {"previous"},
    "complexity_router": {"previous"},
    "generate": {"model"},
    "tools_merge": {"a", "b"},
    "evidence_merge": {"a", "b"},
    "answer_merge": {"a", "b"},
    "graph_retrieve": {"plan"},
}


def is_composable(graph):
    types = [n.type for n in graph.nodes]
    return (
        bool(getattr(graph, "result_node", None))
        or any(t in NEW_PORTS for t in types)
        or len(types) != len(set(types))
        or any(n.type == "index_ref" and n.parameters for n in graph.nodes)
    )


def output_node(graph):
    from raglab.graphs import QUERY

    if getattr(graph, "result_node", None):
        selected = next((n for n in graph.nodes if n.id == graph.result_node), None)
        if selected is None or selected.type not in QUERY or "answer" not in QUERY[selected.type][1]:
            raise ValueError("Seleziona un nodo con uscita risposta come risultato della pipeline")
        return selected
    candidates = [
        n
        for n in graph.nodes
        if n.type in QUERY and "answer" in QUERY[n.type][1] and not any(e.source == n.id for e in graph.edges)
    ]
    if len(candidates) != 1:
        raise ValueError(
            "Collega i risultati a una sola uscita finale; usa Seleziona risposta per riunire più rami"
        )
    return candidates[0]
