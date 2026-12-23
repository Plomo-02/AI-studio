"""Contratti dei nodi componibili; i segreti MCP rimangono nel workspace."""

from typing import Any, Literal

from pydantic import Field, field_validator, model_validator

from raglab.agent_prompts import AgentContextKey
from raglab.i18n import tr
from raglab.models import Contract
from raglab.pipeline_models import MemoryConfig, ModelName, ProviderId

HEX_ID_PATTERN = r"^[0-9a-f]{32}$"


def _validate_unique_hex_ids(value: list[str] | tuple[str, ...]) -> list[str]:
    if len(value) != len(set(value)) or any(
        len(item) != 32 or any(c not in "0123456789abcdef" for c in item) for item in value
    ):
        raise ValueError(
            tr(
                "I riferimenti ai tool devono essere ID univoci di 32 caratteri esadecimali",
                "Tool references must be unique 32-character hexadecimal IDs",
            )
        )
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


class AgentOutputField(Contract):
    name: str = Field(min_length=1, max_length=48, pattern=r"^[A-Za-z][A-Za-z0-9_]*$")
    type: Literal["Boolean", "Integer", "Number", "String", "Object", "Array"]


class StrategyEndpoint(Contract):
    node_id: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")
    port: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")


class ConditionConfig(Contract):
    operation: Literal["is_true"] = "is_true"


class RepeatConfig(Contract):
    body_graph: dict[str, Any]
    inputs: dict[str, StrategyEndpoint] = Field(default_factory=dict, max_length=16)
    outputs: dict[str, StrategyEndpoint] = Field(default_factory=dict, max_length=16)
    state_input: StrategyEndpoint
    state_output: StrategyEndpoint
    continue_output: StrategyEndpoint
    initial_state: dict[str, Any] = Field(default_factory=dict)
    max_iterations: int = Field(default=3, ge=1, le=8)
    limit_outcome: Literal["last_result", "error"] = "last_result"


class AgentConfig(Contract):
    prompt: str = Field(
        default="Answer the question in the same language as the user. Use connected tools when needed.",
        max_length=12000,
    )
    user_prompt: str = Field(default="", max_length=12000)
    context_inputs: tuple[AgentContextKey, ...] | None = None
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
    critique_prompt: str = Field(default="", max_length=12000)
    inline_tools: InlineToolsSpec | None = None
    inline_mcp_connections: tuple[InlineMCPConnectionRef, ...] = Field(default=(), max_length=32)
    output_fields: tuple[AgentOutputField, ...] = Field(default=(), max_length=16)
    strategy_graph: dict[str, Any] | None = None
    strategy_inputs: dict[str, StrategyEndpoint] = Field(default_factory=dict, max_length=16)
    strategy_outputs: dict[str, StrategyEndpoint] = Field(default_factory=dict, max_length=24)

    @field_validator("context_inputs")
    @classmethod
    def deduplicate_context_inputs(
        cls, value: tuple[AgentContextKey, ...] | None
    ) -> tuple[AgentContextKey, ...] | None:
        if value is None:
            return None
        return tuple(dict.fromkeys(value))

    @model_validator(mode="after")
    def candidate_budget(self) -> "AgentConfig":
        if self.retrieval_mode == "hybrid" and self.candidate_k < self.top_k:
            raise ValueError(
                tr(
                    "candidate_k deve essere almeno top_k per la ricerca ibrida",
                    "candidate_k must be at least top_k for hybrid search",
                )
            )
        names = [item.name for item in self.output_fields]
        reserved = {"answer", "query", "evidence", "data", "diagnostics"}
        if len(names) != len(set(names)) or set(names) & reserved:
            raise ValueError(
                tr(
                    "I nomi dei campi di output devono essere univoci e non riservati",
                    "Output field names must be unique and not reserved",
                )
            )
        if self.strategy_graph is None:
            if self.strategy_inputs or self.strategy_outputs:
                raise ValueError(
                    tr("I binding richiedono una strategy_graph", "Bindings require a strategy_graph")
                )
        else:
            if "answer" not in self.strategy_outputs:
                raise ValueError(
                    tr("La strategia deve associare l'uscita answer", "Strategy must map the answer output")
                )
            if not set(names).issubset(self.strategy_outputs):
                raise ValueError(
                    tr(
                        "La strategia deve associare tutte le uscite dichiarate",
                        "Strategy must map all declared outputs",
                    )
                )
        return self


class LoopConfig(AgentConfig):
    max_iterations: int = Field(default=3, ge=1, le=8)
    reviewer_model: ModelName | None = None
    reviewer_provider_id: ProviderId | None = None
    review_prompt: str = Field(
        default=(
            "Check accuracy, completeness, and adherence to the request. Accept only an adequate answer."
        ),
        max_length=12000,
    )
    on_limit: Literal["abstain", "last_answer"] = "abstain"


class RouterConfig(Contract):
    prompt: str = Field(default="Choose the most suitable route for the question.", max_length=12000)
    model: ModelName | None = None
    provider_id: ProviderId | None = None
    mode: Literal["llm", "keywords", "jev", "laya"] = "llm"
    route_a: str = Field(default="Document search", min_length=1, max_length=200)
    route_b: str = Field(default="Other processing", min_length=1, max_length=200)
    keywords: list[str] = Field(default_factory=list, max_length=100)
    max_output_tokens: int = Field(default=256, ge=128, le=1024)
    connection_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    decision_model: str = Field(default="jev-latest", min_length=1, max_length=200)
    confidence_threshold: float = Field(default=0.6, ge=0, le=1)
    fallback: Literal["a", "b"] = "b"


class ComplexityConfig(RouterConfig):
    prompt: str = (
        "Assess the question difficulty: easy if a direct answer suffices, "
        "hard if it requires multiple steps, analysis, or tools."
    )
    route_a: str = "Easy · direct answer"
    route_b: str = "Hard · reasoning & tools"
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


class PythonBinding(Contract):
    port: Literal["query", "data", "previous"]
    path: str = Field(default="", max_length=200, pattern=r"^(?:[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*)?$")


class PythonNodeConfig(Contract):
    code: str = Field(
        default="def run(args, context):\n    return {\"result\": args}\n",
        min_length=1,
        max_length=100_000,
    )
    bindings: dict[str, PythonBinding] = Field(
        default_factory=dict,
        max_length=32,
    )
    output_schema: dict[str, Any] = Field(default_factory=lambda: {"type": "object"}, max_length=64)
    output_path: str = Field(
        default="",
        max_length=200,
        pattern=r"^(?:[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*)?$",
    )
    timeout_seconds: float = Field(default=10, ge=1, le=30)
    max_output_bytes: int = Field(default=65536, ge=1024, le=262144)

    @model_validator(mode="after")
    def validate_code_and_schema(self):
        import ast

        from raglab.python_tools import _validate_draft2020_schema

        try:
            tree = ast.parse(self.code)
        except SyntaxError as error:
            raise ValueError(
                tr(
                    f"Errore di sintassi Python alla riga {error.lineno}: {error.msg}",
                    f"Python syntax error at line {error.lineno}: {error.msg}",
                )
            ) from None
        if not any(isinstance(item, ast.FunctionDef) and item.name == "run" for item in tree.body):
            raise ValueError(
                tr(
                    "Lo script deve definire def run(args, context)",
                    "The script must define def run(args, context)",
                )
            )
        for name in self.bindings:
            if not name or not name[0].isalpha() or not all(char.isalnum() or char == "_" for char in name):
                raise ValueError(
                    tr(
                        "I nomi degli argomenti devono essere identificatori Python semplici",
                        "Argument names must be simple Python identifiers",
                    )
                )
        _validate_draft2020_schema(self.output_schema)
        return self


class HttpEndpointManifest(Contract):
    endpoint_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    name: str = Field(min_length=1, max_length=64)
    url: str = Field(min_length=1, max_length=2000)
    input_schema: dict[str, Any]
    timeout_seconds: float = Field(ge=1, le=60)


class HttpNodeConfig(Contract):
    endpoint_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    endpoint_manifest: HttpEndpointManifest | None = None
    bindings: dict[str, PythonBinding] = Field(
        default_factory=dict,
        max_length=32,
    )
    output_schema: dict[str, Any] = Field(default_factory=lambda: {"type": "object"}, max_length=64)
    output_path: str = Field(
        default="",
        max_length=200,
        pattern=r"^(?:[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*)?$",
    )

    @model_validator(mode="after")
    def validate_output_schema(self):
        from raglab.python_tools import _validate_draft2020_schema

        if self.endpoint_manifest and self.endpoint_manifest.endpoint_id != self.endpoint_id:
            raise ValueError(
                tr(
                    "Il manifest HTTP deve riferirsi all'endpoint selezionato",
                    "The HTTP manifest must refer to the selected endpoint",
                )
            )
        _validate_draft2020_schema(self.output_schema)
        return self


AGENTS = {"agent", "react_agent", "self_rag", "reflection_agent", "agent_loop"}


def agent_output_ports(parameters: dict[str, Any] | None) -> dict[str, str]:
    """Return the declared typed outputs for an agent configuration."""
    fields = (parameters or {}).get("output_fields", ())
    strategy_outputs = (parameters or {}).get("strategy_outputs", {})
    if not fields and "data" not in strategy_outputs:
        return {}
    result = {"data": "Data"}
    for item in fields:
        if isinstance(item, dict) and isinstance(item.get("name"), str) and isinstance(item.get("type"), str):
            result[item["name"]] = item["type"]
    return result


def attach_validated_agent_outputs(
    node_id: str, parameters: dict[str, Any], result: dict[str, Any]
) -> dict[str, Any]:
    fields = (parameters or {}).get("output_fields", ())
    if not fields:
        return result
    from jsonschema import Draft202012Validator
    from referencing import Registry

    json_types = {
        "Boolean": "boolean",
        "Integer": "integer",
        "Number": "number",
        "String": "string",
        "Object": "object",
        "Array": "array",
    }
    properties = {item["name"]: {"type": json_types[item["type"]]} for item in fields}
    schema = {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }
    values = result.get("diagnostics", {}).get("responses", [])
    final = next(
        (
            item
            for item in reversed(values)
            if item.get("stage") == "act" and item.get("action") == "final"
        ),
        {},
    )
    data = final.get("data")
    try:
        Draft202012Validator(schema, registry=Registry()).validate(data)
    except Exception as error:
        details = getattr(error, "message", tr("output non valido", "invalid output"))
        path = next(iter(getattr(error, "path", ())), None)
        field = str(path) if path is not None else next(iter(properties), "data")
        raise ValueError(
            tr(
                f"{node_id}.{field}: output agent non valido ({details})",
                f"{node_id}.{field}: invalid agent output ({details})",
            )
        ) from None
    return {**result, "data": data, **data}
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
    "python": PythonNodeConfig,
    "http": HttpNodeConfig,
    "condition": ConditionConfig,
    "repeat": RepeatConfig,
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
                "data": "Data",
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
    "python": ({"query": "Query", "data": "Data", "previous": "Answer"}, {"data": "Data"}),
    "http": ({"query": "Query", "data": "Data", "previous": "Answer"}, {"data": "Data"}),
    "condition": ({"value": "Boolean"}, {"true": "Control", "false": "Control"}),
    "repeat": (
        {"query": "Query", "evidence": "Evidence[]", "data": "Data", "state": "Data"},
        {"answer": "Answer", "evidence": "Evidence[]", "data": "Data"},
    ),
}
OPTIONAL_INPUTS = {
    **{kind: {"query", "index", "evidence", "previous", "tools", "mcp", "model", "data"} for kind in AGENTS},
    "self_rag": {"evidence", "previous", "tools", "mcp", "model", "data"},
    "router": {"previous"},
    "decision": {"previous"},
    "complexity_router": {"previous"},
    "tools_merge": {"a", "b"},
    "evidence_merge": {"a", "b"},
    "answer_merge": {"a", "b"},
    "repeat": {"query", "evidence", "state", "data"},
    "graph_retrieve": {"plan"},
    "python": {"query", "data", "previous"},
    "http": {"query", "data", "previous"},
    "generate": {"query", "context", "evidence", "previous", "model", "data"},
}

CONTROL_RECEIVERS = AGENTS | {
    "rewrite", "multi_query", "hyde", "graph_agent", "retrieve", "graph_retrieve", "mmr",
    "rerank", "context", "generate", "router", "complexity_router", "decision", "tools",
    "mcp_tools", "tools_merge", "evidence_merge", "answer_merge", "python", "http", "repeat",
}
for _kind in CONTROL_RECEIVERS:
    OPTIONAL_INPUTS.setdefault(_kind, set()).add("control")


def is_composable(graph):
    types = [n.type for n in graph.nodes]
    if getattr(graph, "kind", "query") == "query":
        if not any(t in {"retrieve", "graph_retrieve"} for t in types):
            return True
        if any(
            n.type == "generate"
            and (
                bool((n.parameters or {}).get("prompt", "").strip())
                or (n.parameters or {}).get("temperature") is not None
                or (n.parameters or {}).get("require_sources", "auto") != "auto"
            )
            for n in graph.nodes
        ):
            return True
        if any(
            e.target_port in {"previous", "evidence"}
            for e in graph.edges
            if any(n.id == e.target and n.type == "generate" for n in graph.nodes)
        ):
            return True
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
            raise ValueError(
                tr(
                    "Seleziona un nodo con uscita risposta come risultato della pipeline",
                    "Select a node with an answer output as the pipeline result",
                )
            )
        return selected
    candidates = [
        n
        for n in graph.nodes
        if n.type in QUERY and "answer" in QUERY[n.type][1] and not any(e.source == n.id for e in graph.edges)
    ]
    if len(candidates) != 1:
        raise ValueError(
            tr(
                "Collega i risultati a una sola uscita finale; usa Seleziona risposta per riunire più rami",
                "Connect results to a single final output; use Answer Merge to combine multiple branches",
            )
        )
    return candidates[0]
