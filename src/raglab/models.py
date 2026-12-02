from __future__ import annotations

import hashlib
import json
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

PositiveInt = Annotated[int, Field(gt=0)]


def digest(value: Any) -> str:
    if isinstance(value, bytes):
        return hashlib.sha256(value).hexdigest()
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SourceRange(Contract):
    """Intervallo semiaperto [start, end), in caratteri Unicode del testo canonico."""

    document_id: str
    start: Annotated[int, Field(ge=0)]
    end: PositiveInt

    @model_validator(mode="after")
    def ordered(self) -> SourceRange:
        if self.end <= self.start:
            raise ValueError("L'intervallo deve essere non vuoto")
        return self


class TextUnit(Contract):
    start: int
    end: int
    page: int | None = None
    section: str | None = None
    metadata: dict[str, str] = Field(default_factory=dict)


class Document(Contract):
    id: str
    name: str
    raw_hash: str
    canonical_hash: str
    parser: str
    format: Literal["markdown", "pdf", "docx", "xlsx", "csv", "pptx", "html"]
    text: str
    units: tuple[TextUnit, ...]
    metadata: dict[str, str] = Field(default_factory=dict)
    parse_report: dict = Field(default_factory=dict)


class Chunk(Contract):
    id: str
    source: SourceRange
    text: str
    token_count: PositiveInt
    embedding_input_tokens: PositiveInt
    page: int | None = None
    section: str | None = None
    metadata: dict[str, str] = Field(default_factory=dict)
    context_source: SourceRange | None = None
    parent_id: str | None = None
    context_kind: Literal["parent", "sentence_window"] | None = None
    retrieval_text: str | None = None

    @property
    def effective_retrieval_text(self) -> str:
        """Return contextualized text for indexing/retrieval, falling back to canonical text."""
        return self.retrieval_text or self.text

    @model_validator(mode="after")
    def context_contains_child(self) -> Chunk:
        if self.context_source and (
            self.context_source.document_id != self.source.document_id
            or self.context_source.start > self.source.start
            or self.context_source.end < self.source.end
        ):
            raise ValueError("Il contesto esteso deve contenere il child nella stessa fonte")
        return self


class ChunkConfig(Contract):
    strategy: Literal[
        "tokens",
        "characters",
        "sentences",
        "paragraphs",
        "recursive",
        "structure",
        "code",
        "semantic",
        "parent_child",
        "sentence_window",
    ] = "tokens"
    max_tokens: Annotated[int, Field(ge=8, le=8192)] = 384
    overlap: Annotated[int, Field(ge=0)] = 48
    tokenizer_revision: str = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
    character_size: Annotated[int, Field(ge=32, le=16000)] = 1200
    parent_tokens: Annotated[int, Field(ge=64, le=16384)] = 1536
    window_sentences: Annotated[int, Field(ge=0, le=5)] = 1
    semantic_threshold: Annotated[float, Field(ge=0, le=2)] = 0.25
    semantic_min_tokens: Annotated[int, Field(ge=8, le=8192)] = 64
    semantic_buffer: Annotated[int, Field(ge=0, le=2)] = 0
    contextual_mode: Literal["none", "structural", "llm"] = "none"
    contextual_template: str | None = Field(default=None, max_length=500)
    contextual_prompt: str | None = Field(default=None, max_length=2000)
    contextual_provider_id: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    contextual_model: str | None = Field(default=None, max_length=150)
    contextual_max_calls: int = Field(default=50, ge=1, le=5000)

    @model_validator(mode="before")
    @classmethod
    def _normalize_contextual_strings(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        normalized = dict(value)
        for key in (
            "contextual_template",
            "contextual_prompt",
            "contextual_provider_id",
            "contextual_model",
        ):
            raw = normalized.get(key)
            if isinstance(raw, str):
                stripped = raw.strip()
                normalized[key] = stripped or None
        return normalized

    @model_validator(mode="after")
    def overlap_fits(self) -> ChunkConfig:
        if self.strategy not in {"semantic", "sentence_window"} and self.overlap >= self.max_tokens:
            raise ValueError("overlap deve essere minore di max_tokens")
        if self.strategy in {"parent_child", "sentence_window"} and self.parent_tokens < self.max_tokens:
            raise ValueError("Il contesto esteso deve essere almeno grande quanto il passaggio indicizzato")
        if self.strategy == "semantic" and self.semantic_min_tokens > self.max_tokens:
            raise ValueError("Il minimo semantico non può superare il massimo del chunk")
        return self

    def effective_parameters(self) -> dict:
        """La baseline token mantiene gli hash originali; i parametri inattivi non contano."""
        result = {key: getattr(self, key) for key in ("max_tokens", "overlap", "tokenizer_revision")}
        if self.strategy != "tokens":
            result["strategy"] = self.strategy
            fields = {
                "characters": ["character_size"],
                "parent_child": ["parent_tokens"],
                "sentence_window": ["parent_tokens", "window_sentences"],
                "semantic": ["semantic_threshold", "semantic_min_tokens", "semantic_buffer"],
            }
            result.update({key: getattr(self, key) for key in fields.get(self.strategy, [])})
            if self.strategy in {"semantic", "sentence_window"}:
                result["overlap"] = 0
        if self.contextual_mode != "none":
            result["contextual_mode"] = self.contextual_mode
            if self.contextual_mode == "structural" and self.contextual_template:
                result["contextual_template"] = self.contextual_template
            elif self.contextual_mode == "llm":
                for key in ("contextual_prompt", "contextual_provider_id", "contextual_model"):
                    val = getattr(self, key)
                    if val is not None:
                        result[key] = val
        return result


class RetrievalConfig(Contract):
    mode: Literal["bm25", "dense", "hybrid"] = "bm25"
    top_k: Annotated[int, Field(ge=1, le=100)] = 5
    context_tokens: PositiveInt = 2400
    filters: dict[str, str] = Field(default_factory=dict)
    candidate_k: Annotated[int, Field(ge=1, le=200)] = 20
    rrf_k: Annotated[int, Field(ge=1, le=1000)] = 60
    min_score: Annotated[float, Field(ge=-1, allow_inf_nan=False)] | None = None
    max_per_document: Annotated[int, Field(ge=1, le=100)] | None = None
    section_contains: Annotated[str, Field(min_length=1, max_length=200)] | None = None

    @model_validator(mode="after")
    def candidate_budget(self) -> RetrievalConfig:
        if self.mode == "hybrid" and self.candidate_k < self.top_k:
            raise ValueError("candidate_k deve essere almeno top_k per la ricerca ibrida")
        return self


class Hit(Contract):
    chunk: Chunk
    score: float
    components: dict[str, float | int | None] = Field(default_factory=dict)


class IndexSnapshot(Contract):
    schema_version: Literal[1] = 1
    id: str
    collection_id: str
    documents: tuple[Document, ...]
    chunks: tuple[Chunk, ...]
    chunk_config: ChunkConfig
    implementation: str = "bm25-okapi-v1"
    tokenizer_hash: str
    chunking_artifact: str | None = None


class Citation(Contract):
    label: str
    chunk_id: str
    source: SourceRange
    name: str
    page: int | None = None
    section: str | None = None
    metadata: dict[str, str] = Field(default_factory=dict)


class Answer(Contract):
    text: str
    abstained: bool
    citations: tuple[Citation, ...] = ()


class Question(Contract):
    id: str
    question: Annotated[str, Field(min_length=1)]
    language: str
    category: str
    split: Literal["dev", "test"]
    answerable: bool
    expected_answer: str
    evidence_sets: tuple[tuple[SourceRange, ...], ...] = ()

    @model_validator(mode="after")
    def evidence_matches(self) -> Question:
        if self.answerable and (not self.evidence_sets or any(not s for s in self.evidence_sets)):
            raise ValueError("Una domanda rispondibile richiede evidenze")
        if not self.answerable and self.evidence_sets:
            raise ValueError("Una domanda non rispondibile non ha evidenze attese")
        return self
