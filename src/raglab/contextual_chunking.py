"""Composable contextual chunking (structural & LLM) with persistent cache, budget, and cancellation."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from raglab.budgets import current_budget
from raglab.i18n import tr
from raglab.models import Chunk, ChunkConfig, Document, digest
from raglab.progress import checkpoint
from raglab.storage import Store, write_json

CONTEXTUAL_PROMPT_VERSION = "contextual-llm-v1"
DEFAULT_CONTEXTUAL_PROMPT = (
    "Fornisci un breve contesto situazionale (1-2 frasi concise) per collocare questo chunk "
    "all'interno del documento completo ai fini del recupero informativo. "
    "Rispondi solo con JSON {\"context\": \"...\"}, senza ripetere il chunk."
)
_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


def _structural_variables(document: Document, chunk: Chunk) -> dict[str, str]:
    """Extract safe placeholder variables from a document and chunk metadata."""
    title = (document.metadata.get("title") or "").strip() or document.name
    section = (chunk.section or "").strip()
    sheet = (chunk.metadata.get("sheet") or "").strip()
    slide = (chunk.metadata.get("slide") or "").strip()
    page = str(chunk.page) if chunk.page is not None else ""
    if slide:
        location = f"slide {slide}"
    elif sheet:
        location = f"foglio {sheet}"
    elif page:
        location = f"pag. {page}"
    else:
        location = ""
    return {
        "document": title,
        "filename": document.name,
        "title": title,
        "section": section,
        "breadcrumbs": section,
        "heading": section,
        "page": page,
        "sheet": sheet,
        "slide": slide,
        "format": document.format,
        "location": location,
    }


def structural_prefix(document: Document, chunk: Chunk, template: str | None = None) -> str:
    """Build a deterministic zero-cost contextual prefix for a chunk."""
    variables = _structural_variables(document, chunk)
    if template and template.strip():
        rendered = _PLACEHOLDER_RE.sub(
            lambda m: variables[m.group(1)] if m.group(1) in variables else m.group(0),
            template,
        )
        return rendered.strip()

    parts = [f"Documento: {variables['filename']}"]
    if variables["title"] != variables["filename"]:
        parts.append(f"Titolo: {variables['title']}")
    if variables["section"]:
        parts.append(f"Sezione: {variables['section']}")
    if variables["sheet"]:
        if f"sheet: {variables['sheet']}".casefold() not in variables["section"].casefold():
            parts.append(f"Foglio: {variables['sheet']}")
    if variables["slide"]:
        if f"slide: {variables['slide']}".casefold() not in variables["section"].casefold():
            parts.append(f"Slide: {variables['slide']}")
    elif variables["page"]:
        parts.append(f"Pagina: {variables['page']}")
    return f"[{' | '.join(parts)}]"


def _combine_context(prefix: str, text: str) -> str:
    cleaned = prefix.strip()
    return f"{cleaned}\n\n{text}" if cleaned else text


def _effective_prompt(config: ChunkConfig) -> str:
    return (config.contextual_prompt or "").strip() or DEFAULT_CONTEXTUAL_PROMPT


def _resolve_provider_identity(
    store: Store | None, config: ChunkConfig, generator: Any = None
) -> tuple[str, str, str]:
    """Resolve (provider_id, model, provider_kind) without requiring live credentials."""
    from raglab.generation import DEFAULT_MODEL
    from raglab.providers import BUILTIN_OPENROUTER_ID, load_roles, resolve_provider_profile

    provider_id = config.contextual_provider_id
    model = config.contextual_model
    provider_kind = "openrouter"

    if store is not None:
        roles = load_roles(store)
        profile = resolve_provider_profile(store, role="generation", provider_id=provider_id)
        provider_id = profile.id
        provider_kind = profile.kind
        if not model:
            if profile.id == getattr(generator, "provider_id", None) and getattr(generator, "model", None):
                model = str(generator.model)
            elif getattr(getattr(generator, "config", None), "model", None):
                model = str(generator.config.model)
            elif roles.generation_model:
                model = roles.generation_model
            elif profile.kind == "openrouter":
                model = DEFAULT_MODEL
            else:
                model = next(
                    (
                        str(item["id"])
                        for item in profile.models_cache
                        if isinstance(item, dict) and item.get("id")
                    ),
                    "default",
                )
    else:
        provider_id = provider_id or BUILTIN_OPENROUTER_ID
        model = model or getattr(getattr(generator, "config", None), "model", None) or DEFAULT_MODEL

    return provider_id, model, provider_kind


def contextual_cache_key(
    document: Document,
    chunk: Chunk,
    config: ChunkConfig,
    *,
    provider_id: str,
    model: str,
) -> str:
    """Compute stable disk cache key for contextual enrichment."""
    return digest(
        {
            "doc_hash": document.canonical_hash,
            "chunk_span": [chunk.source.start, chunk.source.end],
            "mode": config.contextual_mode,
            "provider_id": provider_id,
            "model": model,
            "prompt_version": CONTEXTUAL_PROMPT_VERSION,
            "prompt_hash": digest(_effective_prompt(config)),
            "template_hash": digest(config.contextual_template or ""),
        }
    )


def _cache_path(store: Store, key: str) -> Path:
    return store.root / "contextual-cache" / f"{key}.json"


def _read_cached_context(store: Store | None, key: str) -> str | None:
    if store is None:
        return None
    path = _cache_path(store, key)
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    context = payload.get("context") if isinstance(payload, dict) else None
    return context if isinstance(context, str) else None


def _write_cached_context(
    store: Store | None,
    key: str,
    *,
    document: Document,
    chunk: Chunk,
    config: ChunkConfig,
    provider_id: str,
    model: str,
    context_text: str,
) -> None:
    if store is None:
        return
    write_json(
        _cache_path(store, key),
        {
            "key": key,
            "document_id": document.id,
            "doc_hash": document.canonical_hash,
            "span": [chunk.source.start, chunk.source.end],
            "mode": config.contextual_mode,
            "provider_id": provider_id,
            "model": model,
            "prompt_version": CONTEXTUAL_PROMPT_VERSION,
            "context": context_text,
            "created_at": datetime.now(UTC).isoformat(),
        },
    )


def _document_excerpt(document: Document, chunk: Chunk, *, max_chars: int = 8000) -> str:
    """Return full document text or a bounded window centered on the chunk."""
    text = document.text
    if len(text) <= max_chars:
        return text
    half = max_chars // 2
    center = (chunk.source.start + chunk.source.end) // 2
    start = max(0, center - half)
    end = min(len(text), start + max_chars)
    start = max(0, end - max_chars)
    return text[start:end]


def _extract_context_text(raw: str) -> str:
    text = raw.strip()
    if text.startswith("{"):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                for field in ("context", "contextual_prefix", "situating_context", "summary"):
                    val = parsed.get(field)
                    if isinstance(val, str):
                        return val.strip()
        except ValueError:
            pass
    return text


def contextual_plan(
    documents: Sequence[Document],
    chunks: Sequence[Chunk],
    config: ChunkConfig,
    store: Store | None,
    *,
    budget: dict[str, Any] | None = None,
    generator: Any = None,
) -> dict[str, Any]:
    """Compute pre-execution contextual chunking plan (cache hits, uncached calls, budget check)."""
    total = len(chunks)
    if config.contextual_mode == "none":
        return {
            "mode": "none",
            "calls": 0,
            "units": 0,
            "cached_units": 0,
            "uncached_units": 0,
            "max_calls": config.contextual_max_calls,
            "token_upper_bound_estimate": 0,
            "cost_upper_bound_estimate_usd": 0.0,
            "within_budget": True,
        }
    if config.contextual_mode == "structural":
        return {
            "mode": "structural",
            "calls": 0,
            "units": total,
            "cached_units": total,
            "uncached_units": 0,
            "max_calls": config.contextual_max_calls,
            "token_upper_bound_estimate": 0,
            "cost_upper_bound_estimate_usd": 0.0,
            "within_budget": True,
        }

    docs_by_id = {d.id: d for d in documents}
    provider_id, model, provider_kind = _resolve_provider_identity(store, config, generator)
    prompt = _effective_prompt(config)
    prompt_bytes = len(prompt.encode("utf-8"))

    cached_units = 0
    uncached_units = 0
    token_estimate = 0
    for chunk in chunks:
        doc = docs_by_id.get(chunk.source.document_id)
        if doc is None:
            raise ValueError(
                tr(
                    f"Documento mancante per chunk {chunk.id}",
                    f"Missing document for chunk {chunk.id}",
                )
            )
        key = contextual_cache_key(doc, chunk, config, provider_id=provider_id, model=model)
        if _read_cached_context(store, key) is not None:
            cached_units += 1
        else:
            uncached_units += 1
            excerpt = _document_excerpt(doc, chunk)
            token_estimate += (
                prompt_bytes
                + len(excerpt.encode("utf-8"))
                + len(chunk.text.encode("utf-8"))
                + 256
            )

    cap = config.contextual_max_calls
    if budget and budget.get("contextual_max_calls") is not None:
        cap = min(cap, int(budget["contextual_max_calls"]))

    return {
        "mode": "llm",
        "provider_id": provider_id,
        "provider_kind": provider_kind,
        "model": model,
        "calls": uncached_units,
        "units": total,
        "cached_units": cached_units,
        "uncached_units": uncached_units,
        "max_calls": cap,
        "token_upper_bound_estimate": token_estimate,
        "cost_upper_bound_estimate_usd": 0.0 if provider_kind != "openrouter" else None,
        "within_budget": uncached_units <= cap,
    }


def contextualize_chunks(
    documents: Sequence[Document],
    chunks: Sequence[Chunk],
    config: ChunkConfig,
    store: Store | None,
    *,
    audit: dict[str, Any] | None = None,
    budget: dict[str, Any] | None = None,
    generator: Any = None,
    check_cancelled: Callable[[], None] | None = None,
    on_progress: Callable[[int, int], None] | None = None,
) -> list[Chunk]:
    """Enrich chunks with `retrieval_text` while leaving `Chunk.text` and `SourceRange` intact."""
    if config.contextual_mode == "none" or not chunks:
        return list(chunks)

    docs_by_id = {d.id: d for d in documents}
    if config.contextual_mode == "structural":
        enriched: list[Chunk] = []
        total = len(chunks)
        for idx, chunk in enumerate(chunks, 1):
            checkpoint()
            if check_cancelled is not None:
                check_cancelled()
            doc = docs_by_id.get(chunk.source.document_id)
            if doc is None:
                raise ValueError(f"Documento mancante per chunk {chunk.id}")
            prefix = structural_prefix(doc, chunk, config.contextual_template)
            enriched.append(chunk.model_copy(update={"retrieval_text": _combine_context(prefix, chunk.text)}))
            if on_progress is not None:
                on_progress(idx, total)
        if audit is not None:
            audit["contextual"] = {
                "mode": "structural",
                "units": total,
                "cached_units": total,
                "uncached_units": 0,
                "calls_made": 0,
                "cost_reported_usd": 0.0,
            }
        return enriched

    plan = contextual_plan(documents, chunks, config, store, budget=budget, generator=generator)
    if not plan["within_budget"]:
        raise ValueError(
            tr(
                f"Piano contextual chunking oltre il limite: {plan['uncached_units']} chiamate richieste, "
                f"budget contextual_max_calls={plan['max_calls']}",
                f"Contextual chunking plan exceeds limit: {plan['uncached_units']} calls required, "
                f"budget contextual_max_calls={plan['max_calls']}",
            )
        )

    provider_id = plan["provider_id"]
    model = plan["model"]
    provider_kind = plan["provider_kind"]
    prompt = _effective_prompt(config)

    active_generator = generator
    calls_made = 0
    enriched = []
    total = len(chunks)
    request_budget = current_budget.get()

    for idx, chunk in enumerate(chunks, 1):
        checkpoint()
        if check_cancelled is not None:
            check_cancelled()
        doc = docs_by_id.get(chunk.source.document_id)
        if doc is None:
            raise ValueError(
                tr(
                    f"Documento mancante per chunk {chunk.id}",
                    f"Missing document for chunk {chunk.id}",
                )
            )

        key = contextual_cache_key(doc, chunk, config, provider_id=provider_id, model=model)
        cached = _read_cached_context(store, key)
        if cached is not None:
            enriched.append(chunk.model_copy(update={"retrieval_text": _combine_context(cached, chunk.text)}))
            if on_progress is not None:
                on_progress(idx, total)
            continue

        if calls_made >= plan["max_calls"]:
            raise ValueError(
                tr(
                    f"Limite contextual_max_calls={plan['max_calls']} raggiunto durante l'arricchimento",
                    f"Limit contextual_max_calls={plan['max_calls']} reached during enrichment",
                )
            )

        if active_generator is None:
            from raglab.generation import OpenRouterGenerator
            from raglab.providers import resolve_client_config

            client_cfg = resolve_client_config(
                store,
                role="generation",
                provider_id=config.contextual_provider_id,
                model=config.contextual_model,
            )
            active_generator = OpenRouterGenerator(client_cfg)

        excerpt = _document_excerpt(doc, chunk)
        payload = {
            "document_name": doc.name,
            "section": chunk.section,
            "page": chunk.page,
            "document_excerpt": excerpt,
            "chunk_text": chunk.text,
        }
        estimate_bytes = (
            len(prompt.encode("utf-8"))
            + len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
            + 256
        )
        if request_budget is not None:
            request_budget.reserve(estimate_bytes)

        raw_content, diagnostics = active_generator.complete_json(prompt, payload)
        calls_made += 1
        diag = dict(diagnostics or {})
        diag.setdefault("kind", "contextual_chunking")
        diag.setdefault("provider_profile_id", provider_id)
        diag.setdefault("provider_kind", provider_kind)
        if provider_kind != "openrouter" and diag.get("cost") is None:
            diag.update(
                cost=0.0,
                cost_currency="USD",
                cost_source="local",
                cost_note="Locale ($0.00)",
            )
        if audit is not None:
            audit.setdefault("calls", []).append(diag)

        context_text = _extract_context_text(raw_content)
        _write_cached_context(
            store,
            key,
            document=doc,
            chunk=chunk,
            config=config,
            provider_id=provider_id,
            model=model,
            context_text=context_text,
        )
        enriched.append(
            chunk.model_copy(update={"retrieval_text": _combine_context(context_text, chunk.text)})
        )
        if on_progress is not None:
            on_progress(idx, total)

    if audit is not None:
        ctx_calls = [c for c in audit.get("calls", []) if c.get("kind") == "contextual_chunking"]
        audit["contextual"] = {
            "mode": "llm",
            "provider_id": provider_id,
            "provider_kind": provider_kind,
            "model": model,
            "units": total,
            "cached_units": plan["cached_units"],
            "uncached_units": plan["uncached_units"],
            "calls_made": calls_made,
            "cost_reported_usd": (
                sum(c["cost"] for c in ctx_calls)
                if ctx_calls and all(c.get("cost") is not None for c in ctx_calls)
                else (0.0 if not ctx_calls else None)
            ),
        }
    return enriched
