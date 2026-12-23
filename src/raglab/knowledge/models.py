from __future__ import annotations

from typing import Literal

from pydantic import Field, field_validator, model_validator

from raglab.i18n import tr
from raglab.models import Contract, RetrievalConfig, SourceRange
from raglab.pipeline_models import ModelName

VERSION = "knowledge-graph-v1"


class BuildConfig(Contract):
    method: Literal["structure", "cooccurrence", "llm_open", "llm_schema"] = "cooccurrence"
    document_names: tuple[str, ...] = Field(default=(), max_length=100)
    max_chunks: int | None = Field(default=None, ge=1, le=2000)
    sampling: Literal["first", "uniform"] = "first"
    include_structure: bool = True
    include_cooccurrence: bool = False
    term_mode: Literal["technical", "capitalized", "keywords", "custom"] = "technical"
    custom_terms: tuple[str, ...] = Field(default=(), max_length=100)
    stopwords: tuple[str, ...] = Field(default=(), max_length=200)
    cooccurrence_window: Literal["sentence", "chunk"] = "sentence"
    min_mentions: int = Field(default=1, ge=1, le=100)
    max_entities_per_chunk: int = Field(default=12, ge=2, le=40)
    max_relations_per_chunk: int = Field(default=20, ge=1, le=80)
    entity_types: tuple[str, ...] = ("CONCEPT", "API", "CLASS", "FUNCTION", "LIBRARY", "PARAMETER")
    relation_types: tuple[str, ...] = ("USES", "PART_OF", "RETURNS", "DEPENDS_ON", "CONFIGURES", "RAISES")
    aliases: dict[str, str] = Field(default_factory=dict, max_length=100)
    merge_case: bool = True
    merge_by_type: bool = True
    directed_relations: bool = True
    require_relation_mentions: bool = True
    min_confidence: float = Field(default=0.5, ge=0, le=1)
    gleaning_passes: int = Field(default=0, ge=0, le=2)
    model: ModelName | None = None
    cache_revision: str = Field(default="v1", min_length=1, max_length=100)
    extraction_output_tokens: int = Field(default=2048, ge=512, le=4096)
    instructions: str = Field(default="", max_length=2000)
    community_method: Literal["components", "louvain", "label_propagation"] = "louvain"
    community_resolution: float = Field(default=1, ge=0.1, le=4)
    community_levels: int = Field(default=1, ge=1, le=4)
    random_seed: int = Field(default=42, ge=0, le=2147483647)
    summary_mode: Literal["extractive", "llm", "none"] = "extractive"
    max_summary_calls: int = Field(default=4, ge=1, le=100)
    community_source_chunks: int = Field(default=4, ge=1, le=10)
    summary_output_tokens: int = Field(default=512, ge=128, le=1536)
    max_nodes: int = Field(default=3000, ge=10, le=10000)
    max_edges: int = Field(default=12000, ge=10, le=50000)
    evidence_limit: int = Field(default=3, ge=1, le=10)

    @field_validator("entity_types", "relation_types")
    @classmethod
    def normalized_types(cls, value):
        return tuple(dict.fromkeys(item.strip().upper() for item in value))

    @model_validator(mode="after")
    def valid_names(self):
        for values in (self.entity_types, self.relation_types, self.custom_terms, self.stopwords):
            if len(values) > 200 or any(not value.strip() or len(value) > 200 for value in values):
                raise ValueError(
                    tr(
                        "Tipi, termini e stopword devono essere non vuoti e lunghi al massimo 200 caratteri",
                        "Types, terms, and stopwords must be non-empty and at most 200 characters",
                    )
                )
        if any(
            not key.strip() or not value.strip() or max(len(key), len(value)) > 200
            for key, value in self.aliases.items()
        ):
            raise ValueError(tr("Alias non validi", "Invalid aliases"))
        if self.method == "llm_schema" and (not self.entity_types or not self.relation_types):
            raise ValueError(
                tr(
                    "Lo schema vincolato richiede tipi di entità e di relazione",
                    "Schema-guided extraction requires both entity and relationship types",
                )
            )
        if self.term_mode == "custom" and not self.custom_terms and self.method == "cooccurrence":
            raise ValueError(
                tr(
                    "Inserisci i termini per l'estrazione personalizzata",
                    "Enter terms for custom extraction",
                )
            )
        return self


class Evidence(Contract):
    chunk_id: str
    source: SourceRange
    quote: str


class KnowledgeNode(Contract):
    id: str
    label: str
    kind: Literal["entity", "document", "section", "chunk"]
    entity_type: str = ""
    description: str = ""
    aliases: tuple[str, ...] = ()
    mentions: int = 1
    chunk_ids: tuple[str, ...] = ()
    evidence: tuple[Evidence, ...] = ()
    community_id: str | None = None


class KnowledgeEdge(Contract):
    id: str
    source: str
    target: str
    kind: str
    directed: bool = True
    weight: float = Field(default=1, gt=0)
    confidence: float = Field(default=1, ge=0, le=1)
    chunk_ids: tuple[str, ...] = ()
    evidence: tuple[Evidence, ...] = ()


class Community(Contract):
    id: str
    level: int
    label: str
    node_ids: tuple[str, ...]
    chunk_ids: tuple[str, ...]
    summary: str
    summary_kind: Literal["none", "extractive", "llm"]
    parent_id: str | None = None


class KnowledgeGraph(Contract):
    id: str
    schema_version: Literal[1] = 1
    implementation: str = VERSION
    index_id: str
    collection_id: str
    config: BuildConfig
    document_ids: tuple[str, ...]
    chunk_ids: tuple[str, ...]
    nodes: tuple[KnowledgeNode, ...]
    edges: tuple[KnowledgeEdge, ...]
    communities: tuple[Community, ...]
    extraction_artifacts: tuple[str, ...] = ()
    model_identity: dict | None = None


class GraphRetrievalConfig(RetrievalConfig):
    mode: Literal["graph"] = "graph"
    top_k: int = Field(default=10, ge=1, le=100)
    knowledge_graph_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    search_mode: Literal["local", "community", "hybrid", "paths"] = "local"
    seed_mode: Literal["lexical", "dense", "hybrid"] = "lexical"
    seed_k: int = Field(default=4, ge=1, le=20)
    seed_kinds: tuple[Literal["entity", "section", "chunk", "document"], ...] = ()
    seed_entity_types: tuple[str, ...] = Field(default=(), max_length=50)
    traversal: Literal["bfs", "dfs", "weighted", "pagerank"] = "bfs"
    direction: Literal["out", "in", "both"] = "both"
    max_hops: int = Field(default=2, ge=0, le=6)
    max_visited_nodes: int = Field(default=80, ge=2, le=500)
    max_visited_edges: int = Field(default=300, ge=1, le=3000)
    max_neighbors: int = Field(default=12, ge=1, le=100)
    relation_types: tuple[str, ...] = Field(default=(), max_length=50)
    allowed_kinds: tuple[Literal["entity", "section", "chunk", "document"], ...] = ()
    min_edge_weight: float = Field(default=0, ge=0)
    min_confidence: float = Field(default=0, ge=0, le=1)
    hop_decay: float = Field(default=0.75, gt=0, le=1)
    edge_weighting: Literal["uniform", "weight", "confidence"] = "weight"
    hub_penalty: float = Field(default=0.3, ge=0, le=2)
    pagerank_alpha: float = Field(default=0.85, gt=0, lt=1)
    pagerank_iterations: int = Field(default=100, ge=10, le=300)
    pagerank_tolerance: float = Field(default=1e-6, ge=1e-9, le=0.01)
    community_level: int = Field(default=0, ge=0, le=3)
    community_k: int = Field(default=3, ge=1, le=20)
    community_query_weight: float = Field(default=0.5, ge=0, le=1)
    community_only: bool = False
    path_source: str | None = None
    path_target: str | None = None
    max_paths: int = Field(default=3, ge=1, le=10)
    path_metric: Literal["hops", "inverse_weight"] = "hops"
    path_search_budget: int = Field(default=1500, ge=50, le=10000)
    max_chunks_per_node: int = Field(default=2, ge=1, le=20)
    chunk_text_weight: float = Field(default=0.3, ge=0, le=1)
    chunk_mode: Literal["none", "bm25", "dense", "hybrid"] = "none"
    chunk_scope: Literal["graph", "index"] = "graph"
    graph_weight: float = Field(default=0.7, gt=0, lt=1)

    def chunk_config(self):
        return RetrievalConfig.model_validate(
            {
                **{key: getattr(self, key) for key in RetrievalConfig.model_fields},
                "mode": self.chunk_mode if self.chunk_mode != "none" else "bm25",
            }
        )
