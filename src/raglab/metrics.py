from __future__ import annotations

import math

from raglab.evaluation import covered_fraction, evidence_metrics
from raglab.i18n import tr
from raglab.models import Hit, IndexSnapshot, Question, SourceRange


def retrieval_quality(
    question: Question | None, hits: list[Hit], index: IndexSnapshot | None, k: int | None = None
) -> dict:
    empty = {
        key: None
        for key in ("evidence_recall_at_5", "complete_evidence", "precision_at_k", "mrr_at_k", "ndcg_at_k")
    }
    if question is None or not question.answerable or index is None:
        return {
            **empty,
            "available": False,
            "reason": tr(
                "Servono evidenze annotate per una domanda rispondibile.",
                "Annotated evidence is required for an answerable question.",
            ),
        }
    k = k if k is not None else len(hits)
    hits = hits[:k]
    ranked = []
    for group in question.evidence_sets:
        relevant = {
            chunk.id
            for chunk in index.chunks
            if any(
                chunk.source.document_id == e.document_id
                and chunk.source.start < e.end
                and chunk.source.end > e.start
                for e in group
            )
        }
        gains = [int(h.chunk.id in relevant) for h in hits]
        dcg = sum(gain / math.log2(rank + 2) for rank, gain in enumerate(gains))
        ideal = sum(1 / math.log2(rank + 2) for rank in range(min(len(relevant), k)))
        ranked.append(
            {
                "precision_at_k": sum(gains) / k if k else 0.0,
                "mrr_at_k": next((1 / (i + 1) for i, gain in enumerate(gains) if gain), 0.0),
                "ndcg_at_k": dcg / ideal if ideal else 0.0,
            }
        )
    return {
        **evidence_metrics(question, hits),
        **{key: max(result[key] for result in ranked) for key in ranked[0]},
        "available": True,
        "k": k,
        "reason": None,
    }


def run_metrics(report: dict, index: IndexSnapshot | None, question: Question | None = None) -> dict:
    hits = [Hit.model_validate(hit) for hit in report.get("retrieved", [])]
    durations = {event["node_type"]: event["duration_ms"] for event in report.get("trace", [])}
    usage = report.get("usage") or {}
    citations = (report.get("answer") or {}).get("citations", [])
    context = {c["label"]: c for c in report.get("context_citations", [])}
    valid = sum(c == context.get(c["label"]) for c in citations)
    details = usage.get("completion_tokens_details") or {}
    k = next(
        (
            node["parameters"].get("top_k", 5)
            for node in report.get("graph", {}).get("nodes", [])
            if node["type"] in {"retrieve", "graph_retrieve"}
        ),
        5,
    )
    embedding = report.get("retrieval", {}).get("embedding", {})
    embedding_usage = embedding.get("usage") or {}
    generation_cost = report.get("cost") if report.get("llm_requests_attempted", 0) else 0.0
    embedding_cost = embedding.get("cost") if embedding.get("requests_attempted", 0) else 0.0
    total_cost = (
        generation_cost + embedding_cost
        if generation_cost is not None and embedding_cost is not None
        else None
    )
    ledger = report.get("pipeline")
    if ledger is not None:
        total_cost = ledger["cost_reported_usd"]
        cost_partial = bool(ledger.get("cost_partial"))
        has_unknown_cost = bool(ledger.get("has_unknown_cost"))
    else:
        has_unknown_cost = generation_cost is None or embedding_cost is None
        cost_partial = (generation_cost is not None) != (embedding_cost is not None)
    extra_calls = [
        c
        for c in (ledger or {}).get("calls", [])
        if c["kind"] in {"multi_query", "hyde", "rerank", "graph_agent", "rewrite", "memory_summary"}
        and c["requests_attempted"]
    ]
    known_extra = [c["cost"] for c in extra_calls if c["cost"] is not None]
    extra_cost = sum(known_extra) if known_extra else (0.0 if not extra_calls else None)
    k = report.get("quality_k", k)
    api_token_counts = []
    for call in (ledger or {}).get("calls", []):
        if not call["requests_attempted"]:
            continue
        call_usage = call.get("usage") or {}
        tokens = call_usage.get("total_tokens")
        if type(tokens) is not int and type(call_usage.get("prompt_tokens")) is int:
            tokens = call_usage["prompt_tokens"] + call_usage.get("completion_tokens", 0)
        api_token_counts.append(tokens if type(tokens) is int and tokens >= 0 else None)
    context_sources = [SourceRange.model_validate(c["source"]) for c in context.values()]
    context_recall = (
        max(
            sum(covered_fraction(e, context_sources) >= 0.8 for e in group) / len(group)
            for group in question.evidence_sets
        )
        if question and question.answerable
        else None
    )
    return {
        "total_ms": report.get("duration_ms"),
        "retrieval_ms": durations.get("graph_retrieve", durations.get("retrieve")),
        "context_ms": durations.get("context"),
        "generation_ms": durations.get("generate"),
        "retrieved_chunks": len(hits),
        "retrieved_documents": len({h.chunk.source.document_id for h in hits}),
        "context_chunks": len(context),
        "context_tokens_e5": report.get("context_tokens_e5"),
        "context_evidence_recall": context_recall,
        "prompt_tokens": usage.get("prompt_tokens"),
        "completion_tokens": usage.get("completion_tokens"),
        "total_tokens": usage.get("total_tokens"),
        "reasoning_tokens": details.get("reasoning_tokens"),
        "cost_usd": report.get("cost"),
        "query_cost_usd": total_cost,
        "cost_partial": cost_partial,
        "has_unknown_cost": has_unknown_cost,
        "cost_source": (ledger or {}).get("cost_source") or report.get("cost_source"),
        "cost_note": (ledger or {}).get("cost_note") or report.get("cost_note"),
        "retrieval_enhancement_cost_usd": extra_cost,
        "api_requests_attempted": (ledger or {}).get("requests_attempted"),
        "api_total_tokens": sum(api_token_counts)
        if ledger is not None and all(t is not None for t in api_token_counts)
        else None,
        "query_preparation_ms": sum(durations.get(n, 0) for n in ("multi_query", "hyde")),
        "postprocessing_ms": sum(durations.get(n, 0) for n in ("mmr", "rerank")),
        "embedding_cost_usd": embedding_cost,
        "embedding_tokens": embedding_usage.get("prompt_tokens"),
        "embedding_cache_hit": embedding.get("cache_hit"),
        "embedding_ms": embedding.get("duration_ms"),
        "citation_count": len(citations),
        "citation_validity": valid / len(citations) if citations else None,
        "abstained": (report.get("answer") or {}).get("abstained"),
        "quality": retrieval_quality(question, hits, index, k),
    }
