from __future__ import annotations

from typing import Annotated, Literal

from pydantic import Field, field_validator

from raglab.models import Contract

ModelName = Annotated[str, Field(min_length=1, max_length=150, pattern=r"^\S+$")]
ProviderId = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]


class ContextConfig(Contract):
    """Limit evidence admitted to the prompt; retrieval happens upstream."""

    context_tokens: int = Field(default=2400, gt=0)
    evidence_top_k: int | None = Field(default=None, ge=1, le=100)


class ProviderOverrideInput(Contract):
    provider_id: ProviderId | None = None


def split_provider_override(params: dict | None) -> tuple[str | None, dict]:
    """Estrae e valida `provider_id` senza aggiungerlo ai modelli verificati dall'advisor."""
    if not isinstance(params, dict) or "provider_id" not in params:
        return None, dict(params or {})
    rest = dict(params)
    raw_provider = rest.pop("provider_id")
    provider_id = ProviderOverrideInput.model_validate({"provider_id": raw_provider}).provider_id
    return provider_id, rest


class MultiQueryConfig(Contract):
    count: int = Field(default=2, ge=1, le=4)
    include_original: bool = True
    language: Literal["auto", "en", "it"] = "en"
    model: ModelName | None = None


class HyDEConfig(Contract):
    max_words: int = Field(default=120, ge=40, le=250)
    language: Literal["auto", "en", "it"] = "en"
    model: ModelName | None = None
    provider_id: ProviderId | None = None


class MMRConfig(Contract):
    top_k: int = Field(default=5, ge=1, le=20)
    lambda_mult: float = Field(default=0.7, ge=0, le=1)


class RerankConfig(Contract):
    mode: Literal["api_rerank", "llm_rerank", "cross_encoder_local"] = "api_rerank"
    top_k: int = Field(default=5, ge=1, le=20)
    model: ModelName | None = "qwen/qwen3-reranker-8b"
    provider_id: ProviderId | None = None
    score_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    instruction: str | None = Field(default=None, max_length=1500)
    text_field: Literal["canonical", "retrieval"] = "canonical"
    blend_alpha: float = Field(default=1.0, ge=0.0, le=1.0)
    max_documents: int = Field(default=50, ge=1, le=100)
    max_input_bytes: int = Field(default=60000, ge=1000, le=200000)

    @field_validator("instruction")
    @classmethod
    def _clean_instruction(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None


class GenerateConfig(Contract):
    model: ModelName | None = None
    max_output_tokens: int = Field(default=768, ge=128, le=4096)
    prompt: str = Field(default="", max_length=12000)
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    require_sources: Literal["auto", "true", "false"] = "auto"


class MemoryConfig(Contract):
    strategy: Literal[
        "none", "buffer", "window", "token_window", "summary", "summary_window", "retrieval", "hybrid"
    ] = "window"
    window_turns: int = Field(default=6, ge=1, le=50)
    buffer_overflow: Literal["error", "trim_oldest"] = "error"
    lookback_turns: int = Field(default=40, ge=1, le=200)
    max_history_tokens: int = Field(default=1600, ge=128, le=6000)
    max_history_bytes: int = Field(default=5000, ge=500, le=24000)
    max_turn_tokens: int = Field(default=600, ge=64, le=4000)
    include_assistant: bool = True
    exclude_abstentions: bool = True
    max_age_days: int | None = Field(default=None, ge=1, le=3650)
    retrieval_mode: Literal["bm25", "dense", "hybrid"] = "bm25"
    retrieval_top_k: int = Field(default=4, ge=1, le=20)
    recent_turns: int = Field(default=2, ge=1, le=20)
    rrf_k: int = Field(default=60, ge=1, le=1000)
    embedding_text_chars: int = Field(default=1000, ge=100, le=3000)
    max_embedding_calls: int = Field(default=8, ge=1, le=50)
    model: ModelName | None = None
    provider_id: ProviderId | None = None
    summary_trigger_turns: int = Field(default=6, ge=1, le=50)
    summary_batch_turns: int = Field(default=12, ge=1, le=50)
    summary_output_tokens: int = Field(default=512, ge=128, le=1536)
    summary_context_tokens: int = Field(default=600, ge=64, le=2000)
    summary_input_bytes: int = Field(default=6500, ge=1500, le=16000)
    cache_revision: str = Field(default="v1", min_length=1, max_length=80)


class RewriteConfig(Contract):
    model: ModelName | None = None
    provider_id: ProviderId | None = None
    mode: Literal["contextual", "always"] = "contextual"
    language: Literal["auto", "en", "it"] = "auto"
    max_words: int = Field(default=120, ge=20, le=300)
    max_output_tokens: int = Field(default=768, ge=256, le=1536)
    on_error: Literal["stop", "original"] = "stop"
    on_ambiguity: Literal["stop", "original"] = "stop"
    memory: MemoryConfig | None = None


class SearchInput(Contract):
    query: str = Field(min_length=1, max_length=4000)
    embedding_text: str | None = Field(default=None, min_length=1, max_length=6000)


class QueryBundle(Contract):
    original: str
    resolved: str | None = None
    searches: tuple[SearchInput, ...] = Field(min_length=1, max_length=5)

    @property
    def effective(self):
        return self.resolved or self.original


PARAMETERS = {
    "rewrite": RewriteConfig,
    "multi_query": MultiQueryConfig,
    "hyde": HyDEConfig,
    "mmr": MMRConfig,
    "rerank": RerankConfig,
    "generate": GenerateConfig,
}
