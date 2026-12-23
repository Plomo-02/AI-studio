"""Bounded, reproducible grid search on dev questions, with an untouched test split."""

import copy
import itertools
import json
import math
import statistics
import threading
from contextvars import copy_context
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import Field

from raglab.budgets import RequestBudget, current_budget
from raglab.datasets import Item
from raglab.datasets import load as load_dataset
from raglab.embeddings import resolve_embedding_config
from raglab.generation import ConfigurationError
from raglab.graph_revisions import GraphDependencies, effective_revision_signature, resolve_graph_dependencies
from raglab.graph_studio import execution_plan
from raglab.graphs import Graph, node_requires_llm
from raglab.i18n import get_locale, tr
from raglab.judging import JUDGE_VERSION, judge_answer
from raglab.metrics import retrieval_quality, run_metrics
from raglab.models import ChunkConfig, Contract, Hit, RetrievalConfig, digest
from raglab.pipeline import Ledger, dense_descriptor
from raglab.pipeline_models import ModelName, ProviderId
from raglab.progress import ExecutionCancelledError, checkpoint, current, emit
from raglab.providers import (
    DEFAULT_GENERATION_MODEL,
    load_roles,
    resolve_client_config,
    resolve_provider_profile,
)
from raglab.service import query
from raglab.smart_search import (
    SMART_BUDGETS,
    SmartSearchOptimizer,
    build_search_space,
    extract_baseline_config,
)
from raglab.storage import write_json

OBJECTIVES = {
    "evidence_recall_at_5": "Evidence Recall@5",
    "ndcg_at_k": "nDCG al k di valutazione",
    "mrr_at_k": "MRR al k di valutazione",
    "precision_at_k": "Precision al k di valutazione",
    "context_evidence_recall": "Copertura evidenze nel contesto",
    "faithfulness": "Faithfulness · giudice LLM",
    "answer_relevance": "Pertinenza risposta · giudice LLM",
    "answer_correctness": "Correttezza risposta · giudice LLM",
}
OBJECTIVES_EN = {
    "evidence_recall_at_5": "Evidence Recall@5",
    "ndcg_at_k": "nDCG at evaluation k",
    "mrr_at_k": "MRR at evaluation k",
    "precision_at_k": "Precision at evaluation k",
    "context_evidence_recall": "Context evidence coverage",
    "faithfulness": "Faithfulness · LLM judge",
    "answer_relevance": "Answer relevance · LLM judge",
    "answer_correctness": "Answer correctness · LLM judge",
}


def get_objectives(locale: str | None = None) -> dict[str, str]:
    """Return localized experiment objective labels."""
    from raglab.i18n import normalize_locale

    resolved = normalize_locale(locale) if locale is not None else get_locale()
    return dict(OBJECTIVES if resolved == "it" else OBJECTIVES_EN)


def _is_budget_error(error: str | None) -> bool:
    if not error:
        return False
    lowered = error.lower()
    return "budget complessivo" in lowered or "experiment budget" in lowered
JUDGED = {"faithfulness", "answer_relevance", "answer_correctness"}
PASSTHROUGH_PORTS: dict[str, tuple[str, str]] = {
    "hyde": ("query", "query"),
    "multi_query": ("query", "query"),
    "rewrite": ("query", "query"),
    "mmr": ("evidence", "evidence"),
    "rerank": ("evidence", "evidence"),
}


class Axis(Contract):
    node_id: str = Field(min_length=1, max_length=80)
    field: str = Field(pattern=r"^[a-zA-Z_][a-zA-Z0-9_]*(\.[a-zA-Z_][a-zA-Z0-9_]*)*$", max_length=120)
    values: list[Any] = Field(min_length=1, max_length=8)


class StructuralToggle(Contract):
    node_id: str = Field(min_length=1, max_length=80)
    values: list[bool] = Field(default_factory=lambda: [True, False], min_length=1, max_length=2)


class SavedGraphCandidate(Contract):
    id: str | None = Field(default=None, max_length=120)
    name: str = Field(min_length=1, max_length=120)
    graph: Graph


class ApplyVariantRequest(Contract):
    graph: Graph
    variant_id: str | None = Field(default=None, min_length=1, max_length=80)


class SuggestRequest(Contract):
    graph: Graph
    index_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    preset: Literal["fast", "balanced", "thorough"] = "balanced"


class Constraints(Contract):
    max_mean_ms: float | None = Field(default=None, gt=0)
    max_cost_usd: float | None = Field(default=None, ge=0)
    max_error_rate: float = Field(default=0.0, ge=0.0, le=1.0)


class SearchRequest(Contract):
    name: str = Field(default="", max_length=100)
    mode: Literal["single_graph", "multi_graph", "smart_search"] = "single_graph"
    smart_budget: Literal["fast", "balanced", "thorough"] = "balanced"
    index_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    dataset_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    graph: Graph
    axes: list[Axis] = Field(default_factory=list, max_length=6)
    structural_toggles: list[StructuralToggle] = Field(default_factory=list, max_length=5)
    candidate_graphs: list[SavedGraphCandidate] = Field(default_factory=list, max_length=5)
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
    evaluation_k: int = Field(default=5, ge=1, le=20)
    max_variants: int = Field(default=32, ge=1, le=128)
    max_runs: int = Field(default=300, ge=1, le=2000)
    max_api_calls: int = Field(default=100, ge=0, le=2000)
    max_estimated_tokens: int = Field(default=1000000, ge=1000, le=10000000)
    per_query_calls: int = Field(default=12, ge=1, le=30)
    validate_test: bool = True
    judge_provider_id: ProviderId | None = None
    judge_model: ModelName | None = None
    ignore_cache: bool = False
    exhaustive: bool = False
    stage2_top_k: int = Field(default=5, ge=1, le=20)
    constraints: Constraints = Field(default_factory=Constraints)


PRUNING_VARIANTS_THRESHOLD = 12
PRUNING_RUNS_THRESHOLD = 120
_PREGEN_NODE_TYPES = {
    "index_ref",
    "retrieve",
    "mmr",
    "rerank",
    "context",
    "graph_retrieve",
    "hyde",
    "multi_query",
    "rewrite",
}


def bypass_node(raw_graph: dict, node_id: str) -> dict:
    """Remove a pass-through node and rewire its primary incoming edge(s) to outgoing target(s)."""
    updated = copy.deepcopy(raw_graph)
    nodes = list(updated.get("nodes", []))
    target = next((n for n in nodes if n.get("id") == node_id), None)
    if target is None:
        return updated
    ports = PASSTHROUGH_PORTS.get(target.get("type", ""))
    if ports is None:
        raise ValueError(
            tr(
                f"Il nodo {node_id} ({target.get('type')}) non supporta il bypass ON/OFF",
                f"Node {node_id} ({target.get('type')}) does not support ON/OFF bypass",
            )
        )
    in_port, out_port = ports
    edges = list(updated.get("edges", []))
    incoming = [e for e in edges if e.get("target") == node_id and e.get("target_port") == in_port]
    outgoing = [e for e in edges if e.get("source") == node_id and e.get("source_port") == out_port]
    rewired = [
        {
            "source": inc["source"],
            "source_port": inc["source_port"],
            "target": out["target"],
            "target_port": out["target_port"],
        }
        for inc in incoming
        for out in outgoing
    ]
    kept = [e for e in edges if e.get("source") != node_id and e.get("target") != node_id]
    deduped, seen_edges = [], set()
    for edge in [*kept, *rewired]:
        key = (edge["source"], edge["source_port"], edge["target"], edge["target_port"])
        if key not in seen_edges:
            seen_edges.add(key)
            deduped.append(edge)
    updated["nodes"] = [n for n in nodes if n.get("id") != node_id]
    updated["edges"] = deduped
    if updated.get("result_node") == node_id and len(incoming) == 1:
        updated["result_node"] = incoming[0]["source"]
    layout = updated.get("layout")
    if isinstance(layout, dict):
        layout.pop(node_id, None)
    return updated


def set_path(target, path, value):
    keys = path.split(".")
    for key in keys[:-1]:
        if target.get(key) is None:
            target[key] = {}
        if not isinstance(target[key], dict):
            raise ValueError(
                tr("Il parametro non è un oggetto: ", "Parameter is not an object: ") + path
            )
        target = target[key]
    target[keys[-1]] = value


def _graph_variant_fingerprint(graph: Graph, chunks: dict, store) -> str:
    material = {"graph": graph.semantic_hash(), "chunks": chunks}
    if store is not None:
        if signature := effective_revision_signature(graph, store):
            material["effective_dependencies"] = signature
    return digest(material)


def _multi_graph_variants(body, store):
    if body.axes or body.structural_toggles:
        raise ValueError(
            tr(
                "Il confronto multi-grafo valuta i grafi salvati così come sono, senza assi",
                "Multi-graph comparison evaluates saved graphs as-is, without parameter axes",
            )
        )
    if len(body.candidate_graphs) < 2:
        raise ValueError(
            tr(
                "Seleziona almeno 2 grafi salvati da confrontare",
                "Select at least 2 saved graphs to compare",
            )
        )
    if len(body.candidate_graphs) > body.max_variants:
        raise ValueError(
            tr(
                f"Il confronto include {len(body.candidate_graphs)} grafi: aumenta il limite varianti",
                f"Comparison includes {len(body.candidate_graphs)} graphs: increase the variant limit",
            )
        )
    result, seen = [], set()
    for i, item in enumerate(body.candidate_graphs):
        normalized = item.graph.normalized()
        if normalized.kind != "query":
            raise ValueError(
                tr(
                    f"Il grafo '{item.name}' non è un grafo query",
                    f"Graph '{item.name}' is not a query graph",
                )
            )
        candidate_id = "baseline" if i == 0 else f"g-{i}"
        candidate = {
            "id": candidate_id,
            "label": item.name,
            "source_graph_id": item.id,
            "graph": normalized.model_dump(mode="json"),
            "changes": [{"node_id": "graph", "field": "topology", "value": item.name}],
            "chunking": {},
        }
        try:
            normalized.validate_graph(locale=get_locale())
            fingerprint = _graph_variant_fingerprint(normalized, {}, store)
            if fingerprint in seen and i > 0:
                candidate["error"] = tr(
                    "Grafo identico a una configurazione già presente nel confronto",
                    "Graph is identical to another configuration in the comparison",
                )
            seen.add(fingerprint)
        except ValueError as error:
            candidate["error"] = str(error)
        result.append(candidate)
    return result


def _materialize_smart_candidate(
    variant_id: str,
    label: str,
    base_graph: Graph,
    config: dict[str, Any],
    dimensions: list[Any],
    base_index,
    *,
    phase: str = "tpe",
) -> dict[str, Any]:
    raw = base_graph.normalized().model_dump(mode="json")
    nodes_by_id = {n["id"]: n for n in raw["nodes"]}
    changes: list[dict[str, Any]] = []
    chunking_overrides: dict[str, dict[str, Any]] = {}
    disabled_ids: list[str] = []
    for dim in dimensions:
        if dim.kind == "toggle" and config.get(dim.key) is False:
            disabled_ids.append(dim.node_id)
    disabled_set = set(disabled_ids)

    for dim in dimensions:
        val = config.get(dim.key)
        if dim.kind == "toggle":
            if val is False:
                changes.append({"node_id": dim.node_id, "field": "__enabled__", "value": False})
            continue
        if dim.node_id in disabled_set:
            continue
        node = nodes_by_id.get(dim.node_id)
        if node is None:
            continue
        if dim.field == "chunking.max_tokens":
            base_cfg = base_index.chunk_config.model_dump(mode="json")
            next_max = int(val)
            base_cfg["max_tokens"] = next_max
            base_cfg["overlap"] = min(int(base_cfg.get("overlap", 48)), max(0, next_max - 1))
            base_cfg["parent_tokens"] = max(int(base_cfg.get("parent_tokens", 1536)), next_max)
            base_cfg["semantic_min_tokens"] = min(int(base_cfg.get("semantic_min_tokens", 64)), next_max)
            chunking_overrides[dim.node_id] = base_cfg
            changes.append({"node_id": dim.node_id, "field": dim.field, "value": val})
        else:
            set_path(node["parameters"], dim.field, val)
            changes.append({"node_id": dim.node_id, "field": dim.field, "value": val})

    for node in raw["nodes"]:
        if node["type"] == "retrieve":
            top_k = node["parameters"].get("top_k")
            cand_k = node["parameters"].get("candidate_k")
            if isinstance(top_k, (int, float)) and isinstance(cand_k, (int, float)) and cand_k < top_k:
                node["parameters"]["candidate_k"] = int(top_k)
                changes.append(
                    {"node_id": node["id"], "field": "candidate_k", "value": int(top_k)}
                )

    error = None
    for node_id in disabled_ids:
        try:
            raw = bypass_node(raw, node_id)
        except ValueError as err:
            error = str(err)
            break

    if error is None:
        try:
            Graph.model_validate(raw).validate_graph()
        except Exception as err:
            error = str(err)

    return {
        "id": variant_id,
        "label": label,
        "graph": raw,
        "changes": changes,
        "chunking": chunking_overrides,
        "phase": phase,
        "error": error,
    }


def _run_smart_search(
    *,
    body: SearchRequest,
    baseline_candidate: dict[str, Any],
    dev: list[Item],
    store,
    embedding_config,
    report: dict[str, Any],
    trial,
    prepare_chunking,
    update,
) -> None:
    base_index = store.load_index(body.index_id)
    space = build_search_space(body.graph, base_index, store, embedding_config)
    effective_index = (
        store.load_index(space["effective_index_id"])
        if space.get("effective_index_id") and space["effective_index_id"] != base_index.id
        else base_index
    )
    dimensions = space["dimensions"]
    budget_cfg = SMART_BUDGETS[body.smart_budget]
    stage1_questions = list(dev[: max(1, min(budget_cfg["stage1_questions"], len(dev)))])
    stage1_q_ids = {q.id for q in stage1_questions}
    remaining_questions = [q for q in dev if q.id not in stage1_q_ids]
    effective_trials = min(budget_cfg["trials"], max(0, space["space_size"] - 1))
    finalists_limit = min(budget_cfg["finalists"], 1 + effective_trials)

    optimizer = SmartSearchOptimizer(dimensions, budget=effective_trials, seed=42)
    baseline_cfg = extract_baseline_config(body.graph, dimensions, effective_index)
    optimizer.mark_seen(baseline_cfg)
    config_by_id: dict[str, dict[str, Any]] = {"baseline": baseline_cfg}
    candidate_by_id: dict[str, dict[str, Any]] = {"baseline": baseline_candidate}

    def eval_subset(candidate: dict[str, Any], subset: list[Item], *, stage: int):
        record = {
            **copy.deepcopy(candidate),
            "rows": [],
            "stage": stage,
            "pruned": False,
        }
        report["variants"].append(record)
        if candidate.get("error"):
            record["summary"] = aggregate([], body.objective, len(subset))
            update(report)
            return record
        try:
            prepare_chunking(candidate, record)
            for question in subset:
                row = trial(
                    candidate,
                    question,
                    "dev",
                    trial_objective=body.objective,
                    trial_generate=body.objective in JUDGED,
                )
                record["rows"].append(row)
                record["summary"] = aggregate(record["rows"], body.objective, len(subset))
                update(report)
                checkpoint()
                if _is_budget_error(row.get("error")):
                    raise ConfigurationError(row["error"])
        except ConfigurationError:
            raise
        except ExecutionCancelledError:
            raise
        except (ValueError, OSError, RuntimeError) as error:
            record["error"] = str(error)
        record["summary"] = aggregate(record["rows"], body.objective, len(subset))
        update(report)
        return record

    base_rec = eval_subset(baseline_candidate, stage1_questions, stage=1)
    if base_rec["summary"]["score"] is not None:
        optimizer.tell(baseline_cfg, base_rec["summary"]["score"])

    for step_idx in range(1, effective_trials + 1):
        checkpoint()
        cfg = optimizer.ask()
        if cfg is None:
            break
        phase_name = "warmup" if step_idx <= optimizer.warmup_count else "tpe"
        variant_id = f"s-{step_idx}"
        label = f"Warmup {step_idx}" if phase_name == "warmup" else f"TPE {step_idx}"
        cand = _materialize_smart_candidate(
            variant_id, label, body.graph, cfg, dimensions, effective_index, phase=phase_name
        )
        config_by_id[variant_id] = cfg
        candidate_by_id[variant_id] = cand
        rec = eval_subset(cand, stage1_questions, stage=1)
        if rec["summary"]["score"] is not None:
            optimizer.tell(cfg, rec["summary"]["score"])

    s1_ranked = sorted(
        [
            v
            for v in report["variants"]
            if not v.get("error") and v["summary"]["score"] is not None
        ],
        key=lambda v: (
            not v["summary"].get("complete", False),
            v["summary"].get("error_rate", 1.0),
            -v["summary"]["score"],
            v["id"] != "baseline",
            v["id"],
        ),
    )
    finalist_ids = [v["id"] for v in s1_ranked[:finalists_limit]]
    baseline_rec = next((v for v in report["variants"] if v["id"] == "baseline"), None)
    if (
        baseline_rec is not None
        and not baseline_rec.get("error")
        and baseline_rec["summary"]["score"] is not None
        and "baseline" not in finalist_ids
    ):
        finalist_ids.append("baseline")
    finalist_set = set(finalist_ids)

    for record in report["variants"]:
        if record["id"] not in finalist_set:
            if not record.get("error"):
                record["pruned"] = True
                record["prune_reason"] = tr(
                    "Scartata nel Successive Halving (Fase 1)",
                    "Pruned during Successive Halving (Stage 1)",
                )
                record["stage1_score"] = record["summary"]["score"]
            update(report)
            continue
        record["stage"] = 2
        record["pruned"] = False
        record["stage1_score"] = record["summary"]["score"]
        if remaining_questions:
            cand = candidate_by_id[record["id"]]
            try:
                for question in remaining_questions:
                    row = trial(
                        cand,
                        question,
                        "dev",
                        trial_objective=body.objective,
                        trial_generate=body.objective in JUDGED,
                    )
                    record["rows"].append(row)
                    record["summary"] = aggregate(record["rows"], body.objective, len(dev))
                    update(report)
                    checkpoint()
                    if _is_budget_error(row.get("error")):
                        raise ConfigurationError(row["error"])
            except ConfigurationError:
                raise
            except (ValueError, OSError, RuntimeError) as error:
                record["error"] = str(error)
        record["summary"] = aggregate(record["rows"], body.objective, len(dev))
        update(report)

    promoted = [
        v for v in report["variants"]
        if v.get("stage") == 2 and not v.get("error") and v["summary"]["score"] is not None
    ]
    if promoted and budget_cfg["zoom_neighbors"] > 0:
        best_promoted = max(promoted, key=lambda v: (v["summary"]["score"], v["id"] == "baseline"))
        best_cfg = config_by_id.get(best_promoted["id"])
        if best_cfg:
            neighbors = optimizer.zoom_neighbors(best_cfg, max_neighbors=budget_cfg["zoom_neighbors"])
            for z_idx, z_cfg in enumerate(neighbors, 1):
                checkpoint()
                z_id = f"z-{z_idx}"
                z_cand = _materialize_smart_candidate(
                    z_id, f"Zoom {z_idx}", body.graph, z_cfg, dimensions, base_index, phase="zoom"
                )
                config_by_id[z_id] = z_cfg
                candidate_by_id[z_id] = z_cand
                eval_subset(z_cand, list(dev), stage=2)


def _count_grid_combinations(
    axes_list: list[dict], toggles_list: list[dict]
) -> tuple[int, list[tuple[bool, ...]]]:
    t_vals = [list(dict.fromkeys(bool(v) for v in t["values"])) for t in toggles_list]
    t_combos = list(itertools.product(*t_vals)) if toggles_list else [()]
    total = 0
    for combo in t_combos:
        off_nodes = {t["node_id"] for t, on in zip(toggles_list, combo, strict=True) if not on}
        active_axes = [a for a in axes_list if a["node_id"] not in off_nodes]
        total += math.prod(len(a["values"]) for a in active_axes) if active_axes else 1
    return total, t_combos


def suggest_search(body: SuggestRequest, store, embedding_config) -> dict:
    """Inspect FlowGraph nodes + corpus indexes and suggest Auto-Tune preset configuration."""
    graph = body.graph.normalized()
    if graph.kind != "query":
        raise ValueError(
            tr(
                "I suggerimenti Auto-Tune richiedono un grafo query",
                "Auto-Tune suggestions require a query graph",
            )
        )
    active = set(graph.validate_graph(locale=get_locale()))
    active_nodes = [n for n in graph.nodes if n.id in active]
    base = store.load_index(body.index_id)

    has_non_bm25_stage = any(
        n.type in {"mmr", "graph_retrieve", "graph_agent", "hyde"} for n in active_nodes
    )
    all_bm25_retrieves = all(
        n.parameters.get("mode", "bm25") == "bm25" for n in active_nodes if n.type == "retrieve"
    )
    is_pure_bm25 = (not has_non_bm25_stage) and all_bm25_retrieves

    try:
        dense_descriptor(base, store, embedding_config)
        dense_ready = True
    except ValueError:
        dense_ready = False

    compatible_indexes: list[dict] = []
    for meta in store.list_indexes():
        if meta["collection_id"] != base.collection_id:
            continue
        snap = store.load_index(meta["id"])
        if not is_pure_bm25 and snap.id != base.id:
            try:
                dense_descriptor(snap, store, embedding_config)
            except ValueError:
                continue
        cfg = snap.chunk_config
        compatible_indexes.append(
            {
                "id": snap.id,
                "label": f"{cfg.strategy} · {cfg.max_tokens} tok ({snap.id[:6]})",
                "chunks": len(snap.chunks),
                "strategy": cfg.strategy,
                "max_tokens": cfg.max_tokens,
            }
        )
    if not any(item["id"] == base.id for item in compatible_indexes):
        cfg = base.chunk_config
        compatible_indexes.insert(
            0,
            {
                "id": base.id,
                "label": f"{cfg.strategy} · {cfg.max_tokens} tok ({base.id[:6]})",
                "chunks": len(base.chunks),
                "strategy": cfg.strategy,
                "max_tokens": cfg.max_tokens,
            },
        )
    compatible_indexes = compatible_indexes[:8]

    preset_limits = {
        "fast": {"max_variants": 12, "stage2_top_k": 5, "exhaustive": True, "validate_test": True},
        "balanced": {"max_variants": 36, "stage2_top_k": 5, "exhaustive": False, "validate_test": True},
        "thorough": {"max_variants": 96, "stage2_top_k": 8, "exhaustive": False, "validate_test": True},
    }[body.preset]

    axes_list: list[dict] = []
    seen_axes: set[tuple[str, str]] = set()

    def add_axis(node_id: str, field: str, label: str, values: list[Any], options: list[Any]):
        if (node_id, field) in seen_axes or len(axes_list) >= 6:
            return
        dedup_vals = list(dict.fromkeys(values))[:8]
        dedup_opts = list(dict.fromkeys([*dedup_vals, *options]))[:8]
        if not dedup_vals:
            return
        seen_axes.add((node_id, field))
        axes_list.append(
            {
                "node_id": node_id,
                "field": field,
                "label": label,
                "values": dedup_vals,
                "options": dedup_opts,
            }
        )

    first_retrieve = next((n for n in active_nodes if n.type == "retrieve"), None)
    if first_retrieve is not None:
        current_k = int(first_retrieve.parameters.get("top_k") or 5)
        k_vals = [3, 5, 8] if body.preset in {"fast", "balanced"} else [2, 4, 6, 10]
        if current_k not in k_vals and len(k_vals) < 4:
            k_vals = sorted({*k_vals, current_k})
        add_axis(first_retrieve.id, "top_k", "Retrieval top-k", k_vals, [2, 3, 4, 5, 6, 8, 10, 12])
        if dense_ready:
            add_axis(
                first_retrieve.id,
                "mode",
                tr("Modalità retrieval", "Retrieval mode"),
                ["bm25", "hybrid"],
                ["bm25", "dense", "hybrid"],
            )
        if body.preset == "thorough" and first_retrieve.parameters.get("mode") == "hybrid":
            add_axis(
                first_retrieve.id,
                "rrf_k",
                tr("Fusione ibrida (RRF k)", "Hybrid fusion (RRF k)"),
                [30, 60],
                [20, 30, 60, 100],
            )
        if body.preset == "thorough":
            add_axis(first_retrieve.id, "candidate_k", "Candidate pool", [15, 25], [10, 15, 20, 25, 40])

    first_rerank = next((n for n in active_nodes if n.type == "rerank"), None)
    if first_rerank is not None:
        add_axis(first_rerank.id, "top_k", "Rerank top-k", [3, 5], [2, 3, 5, 8, 10])

    first_mmr = next((n for n in active_nodes if n.type == "mmr"), None)
    if first_mmr is not None and (body.preset in {"balanced", "thorough"} or not axes_list):
        lam_vals = [0.5, 0.7] if body.preset == "fast" else [0.3, 0.6, 0.8]
        add_axis(
            first_mmr.id,
            "lambda_mult",
            tr("MMR diversificazione", "MMR diversification"),
            lam_vals,
            [0.2, 0.3, 0.5, 0.6, 0.7, 0.8, 0.9],
        )

    first_graph_ret = next((n for n in active_nodes if n.type == "graph_retrieve"), None)
    if first_graph_ret is not None:
        add_axis(first_graph_ret.id, "max_hops", "GraphRAG hop", [1, 2], [1, 2, 3])
        if body.preset == "thorough":
            add_axis(
                first_graph_ret.id,
                "graph_weight",
                tr("Peso grafo", "Graph weight"),
                [0.3, 0.5, 0.7],
                [0.2, 0.3, 0.5, 0.7, 0.9],
            )

    first_agent = next(
        (
            n
            for n in active_nodes
            if n.type in {"agent", "react_agent", "self_rag", "reflection_agent", "agent_loop"}
        ),
        None,
    )
    if first_agent is not None:
        add_axis(
            first_agent.id,
            "max_steps",
            tr("Passi max agente", "Max agent steps"),
            [2, 4],
            [1, 2, 3, 4, 5, 6],
        )

    first_index = next((n for n in active_nodes if n.type == "index_ref"), None)
    if first_index is not None:
        if (
            is_pure_bm25
            and not dense_ready
            and body.preset in {"balanced", "thorough"}
            and base.chunk_config.strategy != "semantic"
            and getattr(base.chunk_config, "contextual_mode", "none") != "llm"
        ):
            cur_tok = base.chunk_config.max_tokens
            tok_vals = sorted({max(8, cur_tok // 2), cur_tok, min(2048, cur_tok * 2)})
            add_axis(
                first_index.id,
                "chunking.max_tokens",
                tr("Dimensione chunk (solo BM25)", "Chunk size (BM25 only)"),
                tok_vals,
                sorted({*tok_vals, 128, 256, 384, 512, 768}),
            )
        elif not is_pure_bm25 and len(compatible_indexes) >= 2:
            idx_ids = [item["id"] for item in compatible_indexes]
            add_axis(
                first_index.id,
                "index_id",
                tr("Versioni indice compatibili", "Compatible index versions"),
                idx_ids[:3],
                idx_ids,
            )

    first_context = next((n for n in active_nodes if n.type == "context"), None)
    if first_context is not None:
        ctx_vals = [1200, 2400] if body.preset != "thorough" else [1200, 2400, 3600]
        add_axis(
            first_context.id,
            "context_tokens",
            tr("Budget token contesto", "Context token budget"),
            ctx_vals,
            [800, 1200, 1600, 2400, 3200, 3600],
        )

    toggles_list: list[dict] = []
    if body.preset in {"balanced", "thorough"}:
        max_toggles = 3 if body.preset == "balanced" else 5
        for node in active_nodes:
            if node.type in PASSTHROUGH_PORTS and len(toggles_list) < max_toggles:
                toggles_list.append({"node_id": node.id, "node_type": node.type, "values": [True, False]})

    max_variants = preset_limits["max_variants"]
    while _count_grid_combinations(axes_list, toggles_list)[0] + 1 > max_variants:
        trimmed = False
        for axis in reversed(axes_list):
            if len(axis["values"]) > 2:
                axis["values"] = axis["values"][: len(axis["values"]) - 1]
                trimmed = True
                break
        if trimmed:
            continue
        if len(axes_list) > 1:
            axes_list.pop()
        elif toggles_list:
            toggles_list.pop()
        else:
            break

    estimated_variants = min(max_variants, _count_grid_combinations(axes_list, toggles_list)[0] + 1)
    return {
        "preset": body.preset,
        "is_pure_bm25": is_pure_bm25,
        "dense_ready": dense_ready,
        "compatible_indexes": compatible_indexes,
        "axes": axes_list,
        "structural_toggles": toggles_list,
        "limits": preset_limits,
        "estimated_variants": estimated_variants,
    }


def variants(body, base, store):
    if body.mode == "multi_graph":
        return _multi_graph_variants(body, store)
    if body.candidate_graphs:
        raise ValueError(
            tr(
                "I grafi candidati appartengono solo alla modalità Confronta grafi salvati",
                "Candidate graphs only apply in Compare saved graphs mode",
            )
        )
    if not body.axes and not body.structural_toggles:
        raise ValueError(
            tr(
                "Specifica almeno un parametro o un toggle strutturale da confrontare",
                "Specify at least one parameter or structural toggle to compare",
            )
        )
    graph = body.graph.normalized()
    active = set(graph.validate_graph(locale=get_locale()))
    if graph.kind != "query":
        raise ValueError(
            tr("La ricerca parametri richiede un grafo query", "Parameter search requires a query graph")
        )
    if len({(a.node_id, a.field) for a in body.axes}) != len(body.axes):
        raise ValueError(
            tr(
                "Lo stesso parametro non può comparire due volte nella griglia",
                "The same parameter cannot appear twice in the grid",
            )
        )
    if len({t.node_id for t in body.structural_toggles}) != len(body.structural_toggles):
        raise ValueError(
            tr(
                "Lo stesso nodo non può comparire due volte nei toggle strutturali",
                "The same node cannot appear twice in structural toggles",
            )
        )
    by_id = {n.id: n for n in graph.nodes}
    for toggle in body.structural_toggles:
        if toggle.node_id not in active:
            raise ValueError(
                tr("Scegli un nodo collegato al risultato: ", "Choose a node connected to the result: ")
                + toggle.node_id
            )
        if by_id[toggle.node_id].type not in PASSTHROUGH_PORTS:
            raise ValueError(
                tr(
                    f"Il nodo {toggle.node_id} non supporta il toggle ON/OFF",
                    f"Node {toggle.node_id} does not support ON/OFF toggling",
                )
            )
    for axis in body.axes:
        if axis.node_id not in active:
            raise ValueError(
                tr("Scegli un nodo collegato al risultato: ", "Choose a node connected to the result: ")
                + axis.node_id
            )
        if axis.field.startswith("chunking.") and by_id[axis.node_id].type != "index_ref":
            raise ValueError(
                tr(
                    "I parametri chunking appartengono a un nodo Indice",
                    "Chunking parameters belong to an Index node",
                )
            )
        json.dumps(axis.values, allow_nan=False)

    size, toggle_combos = _count_grid_combinations(
        [{"node_id": a.node_id, "values": a.values} for a in body.axes],
        [{"node_id": t.node_id, "values": t.values} for t in body.structural_toggles],
    )
    if size + 1 > body.max_variants:
        raise ValueError(
            tr(
                f"La griglia contiene {size} combinazioni più la baseline: "
                "aumenta il limite varianti o riduci i valori",
                f"Grid contains {size} combinations plus baseline: "
                "increase the variant limit or reduce values",
            )
        )
    result = [
        {
            "id": "baseline",
            "label": tr("Configurazione attuale", "Current configuration"),
            "graph": graph.model_dump(mode="json"),
            "changes": [],
            "chunking": {},
        }
    ]
    seen = {_graph_variant_fingerprint(graph, {}, store)}
    combo_index = 0
    for t_vals in toggle_combos:
        off_nodes = {
            t.node_id for t, on in zip(body.structural_toggles, t_vals, strict=True) if not on
        }
        active_axes = [a for a in body.axes if a.node_id not in off_nodes]
        axis_combos = itertools.product(*(a.values for a in active_axes)) if active_axes else [()]
        toggle_changes = [
            {"node_id": t.node_id, "field": "__enabled__", "value": on}
            for t, on in zip(body.structural_toggles, t_vals, strict=True)
        ]
        for values in axis_combos:
            combo_index += 1
            raw, chunks = graph.model_dump(mode="json"), {}
            changes = list(toggle_changes)
            for axis, value in zip(active_axes, values, strict=True):
                node = next(n for n in raw["nodes"] if n["id"] == axis.node_id)
                changes.append({"node_id": axis.node_id, "field": axis.field, "value": value})
                if axis.field.startswith("chunking."):
                    selected = store.load_index(node["parameters"].get("index_id") or base.id)
                    config = chunks.setdefault(
                        axis.node_id, selected.chunk_config.model_dump(mode="json")
                    )
                    set_path(config, axis.field[len("chunking.") :], value)
                else:
                    set_path(node["parameters"], axis.field, value)
            candidate_error = None
            try:
                for off_id in off_nodes:
                    raw = bypass_node(raw, off_id)
                configured = Graph.model_validate(raw)
                configured.validate_graph(locale=get_locale())
                for config in chunks.values():
                    parsed = ChunkConfig.model_validate(config)
                    if parsed.strategy == "semantic":
                        raise ValueError(
                            tr(
                                "Per confrontare chunking semantico usa versioni di indice già preparate, "
                                "variando index_id",
                                "To compare semantic chunking, use prebuilt index versions "
                                "by varying index_id",
                            )
                        )
                fingerprint = _graph_variant_fingerprint(configured, chunks, store)
                if fingerprint in seen:
                    continue
                seen.add(fingerprint)
            except ValueError as error:
                candidate_error = str(error)
            candidate = {
                "id": f"v-{combo_index}",
                "label": tr(f"Combinazione {combo_index}", f"Combination {combo_index}"),
                "graph": raw,
                "changes": changes,
                "chunking": chunks,
            }
            if candidate_error:
                candidate["error"] = candidate_error
            result.append(candidate)
    return result


def _estimate_candidate_contextual_calls(
    candidate, base, store, task_generator, counter
) -> tuple[int, str | None]:
    if not candidate.get("chunking"):
        return 0, None
    from raglab.chunking import chunk_document
    from raglab.contextual_chunking import contextual_plan

    total_calls = 0
    for node_id, raw_cfg in candidate["chunking"].items():
        cfg = ChunkConfig.model_validate(raw_cfg)
        if cfg.contextual_mode != "llm":
            continue
        node = next(n for n in candidate["graph"]["nodes"] if n["id"] == node_id)
        selected = store.load_index(node["parameters"].get("index_id") or base.id)
        base_split_matches = (
            cfg.model_copy(update={"contextual_mode": "none"}).effective_parameters()
            == selected.chunk_config.model_copy(update={"contextual_mode": "none"}).effective_parameters()
        )
        if base_split_matches or counter is None:
            chunks = selected.chunks
        else:
            chunks = [c for doc in selected.documents for c in chunk_document(doc, cfg, counter)]
        ctx_plan = contextual_plan(selected.documents, chunks, cfg, store, generator=task_generator)
        total_calls += ctx_plan["calls"]
        if not ctx_plan["within_budget"]:
            return (
                total_calls,
                tr(
                    f"Contextual chunking oltre contextual_max_calls={ctx_plan['max_calls']} "
                    f"({ctx_plan['calls']} chiamate richieste)",
                    f"Contextual chunking exceeds contextual_max_calls={ctx_plan['max_calls']} "
                    f"({ctx_plan['calls']} calls required)",
                ),
            )
    return total_calls, None


def _resolved_provider_signature(
    graph_raw: dict,
    store,
    embedding_config,
    objective: str,
    generate_flag: bool,
    judge_info: dict | None,
    *,
    generator=None,
    task_generator=None,
    judge_generator=None,
    embedder=None,
    reranker=None,
) -> dict:
    """Build deterministic signature of effective providers/models so cache invalidates cleanly."""
    eff_emb = embedder.config if embedder is not None else embedding_config
    sig: dict[str, Any] = {
        "embedding": {
            "provider_id": getattr(eff_emb, "provider_id", None),
            "base_url": getattr(eff_emb, "base_url", None),
            "model": getattr(eff_emb, "model", None),
            "dimensions": getattr(eff_emb, "dimensions", None),
        },
        "nodes": {},
    }
    graph_obj = Graph.model_validate(graph_raw)
    uses_chat = generate_flag or any(
        node_requires_llm(n, generate=generate_flag) for n in graph_obj.nodes
    )
    if uses_chat:
        if generator is not None:
            cfg = getattr(generator, "config", None)
            sig["generation"] = {
                "provider_id": getattr(cfg, "provider_id", "injected"),
                "base_url": getattr(cfg, "base_url", None),
                "model": getattr(cfg, "model", None),
            }
        else:
            try:
                cfg = resolve_client_config(store, role="generation")
                sig["generation"] = {
                    "provider_id": cfg.provider_id,
                    "base_url": cfg.base_url,
                    "model": cfg.model,
                }
            except ConfigurationError:
                sig["generation"] = {"unconfigured": True}
    if task_generator is not None:
        tcfg = getattr(task_generator, "config", None)
        sig["task"] = {
            "provider_id": getattr(tcfg, "provider_id", "injected"),
            "base_url": getattr(tcfg, "base_url", None),
            "model": getattr(tcfg, "model", None),
        }
    for node in graph_raw.get("nodes", []):
        params = node.get("parameters") or {}
        node_pid = params.get("provider_id")
        node_model = params.get("model")
        node_type = node.get("type")
        role: Literal["generation", "rerank"] = "rerank" if node_type == "rerank" else "generation"
        if node_type == "rerank" and params.get("mode") == "llm_rerank":
            role = "generation"
        if node_pid is not None or node_model is not None or node_type == "rerank":
            if node_type == "rerank" and reranker is not None:
                rcfg = getattr(reranker, "config", None)
                sig["nodes"][node["id"]] = {
                    "provider_id": getattr(rcfg, "provider_id", "injected"),
                    "model": getattr(rcfg, "model", node_model),
                }
            elif node_type == "rerank" and params.get("mode") == "cross_encoder_local":
                sig["nodes"][node["id"]] = {"mode": "cross_encoder_local", "model": node_model}
            else:
                try:
                    rcfg = resolve_client_config(store, role=role, provider_id=node_pid, model=node_model)
                    sig["nodes"][node["id"]] = {
                        "provider_id": rcfg.provider_id,
                        "base_url": rcfg.base_url,
                        "model": rcfg.model,
                    }
                except ConfigurationError:
                    sig["nodes"][node["id"]] = {"provider_id": node_pid, "model": node_model}
    if objective in JUDGED:
        if judge_generator is not None and not (judge_info or {}).get("provider_id"):
            jcfg = getattr(judge_generator, "config", None)
            sig["judge"] = {
                "provider_id": getattr(jcfg, "provider_id", "injected"),
                "base_url": getattr(jcfg, "base_url", None),
                "model": getattr(jcfg, "model", None),
                "rubric": JUDGE_VERSION,
            }
        else:
            j_pid = (judge_info or {}).get("provider_id")
            j_model = (judge_info or {}).get("model")
            try:
                jcfg = resolve_client_config(store, role="generation", provider_id=j_pid, model=j_model)
                sig["judge"] = {
                    "provider_id": jcfg.provider_id,
                    "base_url": jcfg.base_url,
                    "model": jcfg.model,
                    "rubric": JUDGE_VERSION,
                }
            except ConfigurationError:
                sig["judge"] = {"provider_id": j_pid, "model": j_model, "rubric": JUDGE_VERSION}
    return sig


def _trial_cache_key(
    graph_raw: dict,
    index_id: str,
    question: Item,
    generate_flag: bool,
    objective: str,
    evaluation_k: int,
    provider_signature: dict,
    *,
    store=None,
    dependencies: GraphDependencies | None = None,
) -> str:
    graph = Graph.model_validate(graph_raw)
    material = {
        "v": 2,
        "graph_hash": graph.semantic_hash(),
        "index_id": index_id,
        "question_id": question.id,
        "question_hash": digest(question.model_dump(mode="json")),
        "generate": generate_flag,
        "objective": objective,
        "evaluation_k": evaluation_k,
        "provider_signature": provider_signature,
    }
    if store is not None:
        if revision_signature := effective_revision_signature(graph, store, dependencies):
            material["node_revisions"] = revision_signature
    return digest(material)


def _read_cached_trial(store, key: str) -> dict | None:
    path = store.root / "experiment-cache" / f"{key}.json"
    if not path.is_file():
        return None
    try:
        cached = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    if not isinstance(cached, dict) or cached.get("status") != "completed" or cached.get("score") is None:
        return None
    return cached


def _write_cached_trial(store, key: str, row: dict) -> None:
    if row.get("status") != "completed" or row.get("score") is None:
        return
    cache_dir = store.root / "experiment-cache"
    cache_dir.mkdir(exist_ok=True)
    write_json(cache_dir / f"{key}.json", row)


def _select_stage1_questions(dev: list[Item]) -> list[Item]:
    if len(dev) <= 5:
        return list(dev)
    k = min(len(dev), 10, max(5, round(len(dev) * 0.3)))
    return [dev[int(i * len(dev) / k)] for i in range(k)]


def _is_pre_generation_only_sweep(body: SearchRequest, stage1_questions: list[Item]) -> bool:
    if body.objective not in JUDGED or body.mode != "single_graph":
        return False
    if not stage1_questions or not all(q.answerable and q.evidence_sets for q in stage1_questions):
        return False
    by_id = {n.id: n for n in body.graph.nodes}
    for axis in body.axes:
        node = by_id.get(axis.node_id)
        if node is None or node.type not in _PREGEN_NODE_TYPES:
            return False
        if not axis.field.startswith("chunking.") and axis.field.endswith(("model", "provider_id", "prompt")):
            return False
    for toggle in body.structural_toggles:
        node = by_id.get(toggle.node_id)
        if node is None or node.type not in PASSTHROUGH_PORTS:
            return False
    return True


def _resolve_judge_info(body, store, *, judge_generator=None) -> dict[str, str | None] | None:
    """Validate optional judge provider/model overrides and resolve effective judge metadata."""
    if (
        judge_generator is not None
        and body.judge_provider_id is None
        and body.judge_model is None
        and body.objective in JUDGED
    ):
        cfg = getattr(judge_generator, "config", None)
        return {
            "provider_id": getattr(cfg, "provider_id", None),
            "model": getattr(cfg, "model", None),
        }
    if body.judge_provider_id is None and body.objective not in JUDGED:
        return None
    profile = resolve_provider_profile(store, role="generation", provider_id=body.judge_provider_id)
    if not profile.capabilities.chat:
        raise ValueError(
            tr(
                f"Il profilo AI «{profile.name}» non supporta la capacità Chat richiesta dal giudice",
                f"AI profile «{profile.name}» does not support the Chat capability required by the judge",
            )
        )
    if body.objective not in JUDGED:
        return None
    try:
        cfg = resolve_client_config(
            store,
            role="generation",
            provider_id=body.judge_provider_id,
            model=body.judge_model,
        )
        return {"provider_id": cfg.provider_id, "model": cfg.model}
    except ConfigurationError:
        if body.judge_provider_id is not None:
            raise
        roles = load_roles(store)
        return {
            "provider_id": profile.id,
            "model": body.judge_model or roles.generation_model or DEFAULT_GENERATION_MODEL,
        }


def _stage1_rank_eligible(records, objective, stage1_expected):
    eligible = []
    for record in records:
        s1_summary = record.get("stage1_summary") or aggregate(
            record.get("rows", []), objective, stage1_expected
        )
        if not record.get("error") and s1_summary["complete"]:
            eligible.append((record, s1_summary))
    eligible.sort(
        key=lambda item: (
            -item[1]["score"],
            item[1]["cost_usd"] if item[1]["cost_usd"] is not None else math.inf,
            item[0]["id"] != "baseline",
            item[0]["id"],
        )
    )
    return [item[0] for item in eligible]


def _pruning_plan_for(body, candidates, dev):
    should_prune = (
        not body.exhaustive
        and len(dev) > 5
        and (
            len(candidates) > PRUNING_VARIANTS_THRESHOLD
            or len(candidates) * len(dev) > PRUNING_RUNS_THRESHOLD
        )
    )
    if not should_prune:
        return {
            "active": False,
            "stage1_questions": len(dev),
            "total_dev_questions": len(dev),
            "finalists_limit": len(candidates),
            "pregen_screening": False,
            "stage1_objective": body.objective,
            "reason": None,
        }, []
    stage1_questions = _select_stage1_questions(dev)
    pregen = _is_pre_generation_only_sweep(body, stage1_questions)
    return (
        {
            "active": True,
            "stage1_questions": len(stage1_questions),
            "total_dev_questions": len(dev),
            "finalists_limit": body.stage2_top_k,
            "pregen_screening": pregen,
            "stage1_objective": "evidence_recall_at_5" if pregen else body.objective,
            "reason": tr(
                f"Potatura a 2 fasi attiva: {len(candidates)} varianti × {len(dev)} dev "
                f"(Fase 1 su {len(stage1_questions)} domande, Fase 2 su baseline + top {body.stage2_top_k}).",
                f"2-stage pruning active: {len(candidates)} variants × {len(dev)} dev "
                f"(Stage 1 on {len(stage1_questions)} questions, "
                f"Stage 2 on baseline + top {body.stage2_top_k}).",
            ),
        },
        stage1_questions,
    )


def plan(
    body,
    store,
    embedding_config,
    task_generator=None,
    *,
    counter=None,
    judge_generator=None,
    generator=None,
    embedder=None,
    reranker=None,
):
    judge_info = _resolve_judge_info(body, store, judge_generator=judge_generator)
    base = store.load_index(body.index_id)
    dataset = load_dataset(store, body.dataset_id, base)
    rows = [Item.model_validate(q) for q in dataset["questions"]]
    dev = [q for q in rows if q.split == "dev"]
    test = [q for q in rows if q.split == "test"]
    if body.objective == "faithfulness":
        dev = [q for q in dev if q.answerable]
        test = [q for q in test if q.answerable]
    if body.objective not in JUDGED:
        dev = [q for q in dev if q.answerable and q.evidence_sets]
        test = [q for q in test if q.answerable and q.evidence_sets]
    if not dev:
        raise ValueError(
            tr(
                "Servono domande dev; per metriche retrieval occorrono domande rispondibili "
                "con evidenze annotate",
                "Dev questions are required; retrieval metrics require answerable questions "
                "with annotated evidence",
            )
        )
    if body.objective == "answer_correctness" and any(
        not q.expected_answer and q.answerable for q in [*dev, *test]
    ):
        raise ValueError(
            tr(
                "La correttezza richiede una risposta di riferimento per ogni domanda rispondibile",
                "Correctness requires a reference answer for every answerable question",
            )
        )
    if body.mode == "smart_search":
        if body.graph.kind != "query":
            raise ValueError(
                tr("Gli esperimenti richiedono un grafo di tipo query", "Experiments require a query graph")
            )
        space = build_search_space(body.graph, base, store, embedding_config)
        dimensions = space["dimensions"]
        effective_base = (
            store.load_index(space["effective_index_id"])
            if space.get("effective_index_id") and space["effective_index_id"] != base.id
            else base
        )
        budget_cfg = SMART_BUDGETS[body.smart_budget]
        stage1_q = min(budget_cfg["stage1_questions"], len(dev))
        effective_trials = min(budget_cfg["trials"], max(0, space["space_size"] - 1))
        warmup_count = (
            min(effective_trials, max(8, min(effective_trials // 3, 2 * len(dimensions))))
            if dimensions and effective_trials > 0
            else 0
        )
        finalists = min(budget_cfg["finalists"], 1 + effective_trials)
        zoom_neighbors = budget_cfg["zoom_neighbors"] if dimensions else 0
        estimated_runs = (
            (1 + effective_trials) * stage1_q
            + finalists * max(0, len(dev) - stage1_q)
            + zoom_neighbors * len(dev)
            + (2 * len(test) if body.validate_test and test else 0)
        )
        baseline_candidate = {
            "id": "baseline",
            "label": tr("Configurazione attuale", "Current configuration"),
            "graph": body.graph.normalized().model_dump(mode="json"),
            "changes": [],
            "chunking": {},
            "phase": "baseline",
            "error": None,
        }
        warnings: list[str] = []
        if not dimensions:
            warnings.append(
                tr(
                    "Nessun parametro ottimizzabile trovato sui nodi attivi del canvas.",
                    "No tunable parameters found on active canvas nodes.",
                )
            )
        if space.get("pinned_index_mismatch"):
            warnings.append(
                tr(
                    f"Il nodo Indice è fissato a {str(space['pinned_index_id'])[:8]}, "
                    f"diverso dall'indice attivo {base.id[:8]}.",
                    f"Index node is pinned to {str(space['pinned_index_id'])[:8]}, "
                    f"different from active index {base.id[:8]}.",
                )
            )
        if len(dev) < 8:
            warnings.append(
                tr(
                    "Poche domande dev (<8): i risultati potrebbero essere instabili.",
                    "Few dev questions (<8): results may be unstable.",
                )
            )
        if not test:
            warnings.append(
                tr(
                    "Nessuna domanda test separata: la verifica holdout sarà saltata.",
                    "No held-out test questions: holdout verification will be skipped.",
                )
            )
        base_calls_per_q = 0
        baseline_error: str | None = None
        try:
            estimate = execution_plan(
                body.graph,
                effective_base,
                store,
                embedding_config,
                generate=body.objective in JUDGED,
                max_api_calls=body.per_query_calls,
                task_generator=task_generator,
                locale=get_locale(),
            )
            if not estimate["can_run"]:
                baseline_error = "; ".join(
                    estimate.get("warnings") or [tr("Grafo non eseguibile", "Graph cannot be executed")]
                )
            else:
                base_calls_per_q = int(estimate.get("max_api_calls_estimate") or 0)
        except (ValueError, ConfigurationError) as err:
            baseline_error = str(err)
        if baseline_error:
            warnings.append(baseline_error)
        if body.objective in JUDGED:
            base_calls_per_q = base_calls_per_q + 1
        max_api_calls_est = estimated_runs * base_calls_per_q
        runs_exceeded = estimated_runs > body.max_runs
        if runs_exceeded:
            warnings.append(
                tr(
                    f"Sono previste fino a {estimated_runs} run (limite {body.max_runs}): "
                    "scegli un budget più leggero o aumenta max_runs.",
                    f"Up to {estimated_runs} runs estimated (limit {body.max_runs}): "
                    "pick a lighter budget or increase max_runs.",
                )
            )
        overview = {
            "mode": "smart_search",
            "dataset_id": dataset["id"],
            "dataset_name": dataset["name"],
            "objective": body.objective,
            "evaluation_k": body.evaluation_k,
            "variant_count": 1 + effective_trials + zoom_neighbors,
            "dev_questions": len(dev),
            "test_questions": len(test),
            "ignored_questions": len(rows) - len(dev) - len(test),
            "max_runs": estimated_runs,
            "max_api_calls_estimate": max_api_calls_est,
            "estimated_cache_hits": 0,
            "pruning": {
                "active": len(dev) > stage1_q,
                "stage1_questions": stage1_q,
                "total_dev_questions": len(dev),
                "finalists_limit": finalists,
                "pregen_screening": False,
                "stage1_objective": body.objective,
                "reason": tr(
                    f"Ricerca automatica (Warmup {warmup_count} + TPE + Halving → "
                    f"{finalists} finalisti + Zoom ±{zoom_neighbors})",
                    f"Smart search (Warmup {warmup_count} + TPE + Halving → "
                    f"{finalists} finalists + Zoom ±{zoom_neighbors})",
                ),
            },
            "smart_search": {
                "budget": body.smart_budget,
                "trials": effective_trials,
                "warmup_count": warmup_count,
                "stage1_questions": stage1_q,
                "finalists": finalists,
                "zoom_neighbors": zoom_neighbors,
                "space_size": space["space_size"],
                "dense_ready": space["dense_ready"],
                "is_pure_bm25": space["is_pure_bm25"],
                "effective_index_id": space["effective_index_id"],
                "pinned_index_mismatch": space["pinned_index_mismatch"],
                "dimensions": [
                    {"key": d.key, "label": d.label, "kind": d.kind, "choices": len(d.values)}
                    for d in dimensions
                ],
            },
            "judge": judge_info,
            "warnings": warnings,
            "can_run": bool(dev and dimensions and not baseline_error and not runs_exceeded),
            "variants": [
                {
                    "id": "baseline",
                    "changes": [],
                    "error": baseline_error,
                    "max_calls_per_question": base_calls_per_q,
                    "max_calls_pregen_per_question": 0,
                    "contextual_calls": 0,
                    "prepares_chunking": False,
                }
            ],
        }
        return overview, [baseline_candidate], dev, test

    candidates = variants(body, base, store)
    calls, details = 0, []
    for candidate in candidates:
        estimate = None
        pregen_est = None
        contextual_calls = 0
        if not candidate.get("error"):
            try:
                estimate = execution_plan(
                    Graph.model_validate(candidate["graph"]),
                    base,
                    store,
                    embedding_config,
                    generate=body.objective in JUDGED,
                    max_api_calls=body.per_query_calls,
                    task_generator=task_generator,
                    locale=get_locale(),
                )
                if body.objective in JUDGED:
                    pregen_est = execution_plan(
                        Graph.model_validate(candidate["graph"]),
                        base,
                        store,
                        embedding_config,
                        generate=False,
                        max_api_calls=body.per_query_calls,
                        task_generator=task_generator,
                        locale=get_locale(),
                    )
                if not estimate["can_run"]:
                    candidate["error"] = "; ".join(estimate["warnings"])
                contextual_calls, ctx_error = _estimate_candidate_contextual_calls(
                    candidate, base, store, task_generator, counter
                )
                calls += contextual_calls
                if ctx_error and not candidate.get("error"):
                    candidate["error"] = ctx_error
            except ValueError as error:
                candidate["error"] = str(error)
        per_q_full = (
            estimate["max_api_calls_estimate"] + int(body.objective in JUDGED) if estimate else None
        )
        per_q_pregen = pregen_est["max_api_calls_estimate"] if pregen_est else per_q_full
        details.append(
            {
                "id": candidate["id"],
                "changes": candidate["changes"],
                "error": candidate.get("error"),
                "max_calls_per_question": per_q_full,
                "max_calls_pregen_per_question": per_q_pregen,
                "contextual_calls": contextual_calls,
                "prepares_chunking": bool(candidate["chunking"]),
            }
        )

    pruning, stage1_questions = _pruning_plan_for(body, candidates, dev)
    if pruning["active"]:
        s1_count = pruning["stage1_questions"]
        s2_candidates = min(len(candidates), body.stage2_top_k + 1)
        if pruning["pregen_screening"]:
            calls += sum((d["max_calls_pregen_per_question"] or 0) * s1_count for d in details)
            max_per_q = max((d["max_calls_per_question"] or 0 for d in details), default=0)
            calls += max_per_q * len(dev) * s2_candidates
            runs = (
                len(candidates) * s1_count
                + s2_candidates * len(dev)
                + (2 * len(test) if body.validate_test and test else 0)
            )
        else:
            calls += sum((d["max_calls_per_question"] or 0) * s1_count for d in details)
            max_per_q = max((d["max_calls_per_question"] or 0 for d in details), default=0)
            calls += max_per_q * max(0, len(dev) - s1_count) * s2_candidates
            runs = (
                len(candidates) * s1_count
                + s2_candidates * max(0, len(dev) - s1_count)
                + (2 * len(test) if body.validate_test and test else 0)
            )
    else:
        calls += sum((d["max_calls_per_question"] or 0) * len(dev) for d in details)
        runs = len(candidates) * len(dev) + (2 * len(test) if body.validate_test else 0)

    if body.validate_test and test:
        calls += max((d["max_calls_per_question"] or 0 for d in details), default=0) * len(test) * 2
    if runs > body.max_runs:
        raise ValueError(
            tr(
                f"Sono previste fino a {runs} run: aumenta il limite o riduci griglia e dataset",
                f"Up to {runs} runs estimated: increase the limit or reduce the grid and dataset",
            )
        )

    est_cache_hits = 0
    if not body.ignore_cache:
        check_questions = stage1_questions if pruning["active"] else dev
        check_obj = pruning["stage1_objective"]
        check_gen = False if pruning["pregen_screening"] else (body.objective in JUDGED)
        for candidate in candidates:
            if candidate.get("error") or candidate.get("chunking"):
                continue
            sig = _resolved_provider_signature(
                candidate["graph"],
                store,
                embedding_config,
                check_obj,
                check_gen,
                judge_info,
                generator=generator,
                task_generator=task_generator,
                judge_generator=judge_generator,
                embedder=embedder,
                reranker=reranker,
            )
            for question in check_questions:
                key = _trial_cache_key(
                    candidate["graph"],
                    body.index_id,
                    question,
                    check_gen,
                    check_obj,
                    body.evaluation_k,
                    sig,
                    store=store,
                )
                if _read_cached_trial(store, key) is not None:
                    est_cache_hits += 1

    warnings = []
    if len(dev) < 10:
        warnings.append(
            tr(
                "Poche domande dev: il risultato può dipendere molto dagli esempi scelti.",
                "Few dev questions: results may depend heavily on the selected examples.",
            )
        )
    if not test:
        warnings.append(
            tr(
                "Nessuna domanda test separata: la raccomandazione è misurata solo sul dataset dev.",
                "No held-out test questions: the recommendation is measured on the dev set only.",
            )
        )
    if any(d["prepares_chunking"] for d in details):
        warnings.append(
            tr(
                "Le nuove versioni di chunking sono preparate senza attivarle. Ricerca densa e "
                "GraphRAG richiedono i relativi indici già pronti.",
                "New chunking versions are built without activating them. Dense search and "
                "GraphRAG require their corresponding indexes to be ready.",
            )
        )
    if calls > body.max_api_calls:
        warnings.append(
            tr(
                "Il limite di richieste può fermare la ricerca prima di provare tutte le combinazioni.",
                "The request limit may stop the search before testing all combinations.",
            )
        )
    return (
        {
            "dataset_id": dataset["id"],
            "dataset_name": dataset["name"],
            "dev_questions": len(dev),
            "test_questions": len(test),
            "ignored_questions": len(rows) - len(dev) - len(test),
            "variants": details,
            "variant_count": len(candidates),
            "max_runs": runs,
            "max_api_calls_estimate": calls,
            "estimated_cache_hits": est_cache_hits,
            "pruning": pruning,
            "objective": body.objective,
            "judge": judge_info,
            "warnings": warnings,
            "can_run": any(not c.get("error") for c in candidates),
        },
        candidates,
        dev,
        test,
    )


def aggregate(rows, objective, expected):
    valid = [r for r in rows if r.get("status") == "completed" and r.get("score") is not None]
    failed = max(0, expected - len(valid)) if expected > 0 else (len(rows) - len(valid))
    complete = len(valid) == expected
    costs = [r.get("cost_usd") for r in rows]
    total_cost = sum(costs) if rows and all(c is not None for c in costs) else None
    return {
        "complete": complete,
        "scored_questions": len(valid),
        "failed_questions": failed,
        "expected_questions": expected,
        "error_rate": (failed / expected) if expected > 0 else 0.0,
        "score": statistics.mean(r["score"] for r in valid) if valid else None,
        "mean_ms": statistics.mean(r["duration_ms"] for r in rows) if rows else None,
        "cost_usd": total_cost,
        "mean_cost_usd": (total_cost / len(rows)) if total_cost is not None and rows else None,
        "objective": objective,
    }


def _evaluate_constraints(summary: dict, constraints: Constraints) -> list[str]:
    violations: list[str] = []
    if constraints.max_mean_ms is not None:
        mean_ms = summary.get("mean_ms")
        if mean_ms is None or mean_ms > constraints.max_mean_ms:
            violations.append("max_mean_ms")
    if constraints.max_cost_usd is not None:
        mean_cost = summary.get("mean_cost_usd")
        if mean_cost is None or mean_cost > constraints.max_cost_usd:
            violations.append("max_cost_usd")
    error_rate = summary.get("error_rate", 0.0)
    if error_rate > constraints.max_error_rate:
        violations.append("max_error_rate")
    return violations


def compute_pareto_frontier(variants_list: list[dict]) -> None:
    """Annotate every variant with `pareto: bool` across (score desc, mean_ms asc, mean_cost_usd asc)."""
    candidates = []
    for variant in variants_list:
        variant["pareto"] = False
        summary = variant.get("summary") or {}
        if (
            not variant.get("pruned")
            and not variant.get("error")
            and summary.get("score") is not None
            and summary.get("mean_ms") is not None
        ):
            candidates.append(variant)
    for a in candidates:
        sa = a["summary"]["score"]
        ma = a["summary"]["mean_ms"]
        ca = a["summary"].get("mean_cost_usd")
        dominated = False
        for b in candidates:
            if b is a:
                continue
            sb = b["summary"]["score"]
            mb = b["summary"]["mean_ms"]
            cb = b["summary"].get("mean_cost_usd")
            if sb < sa or mb > ma:
                continue
            cost_ok = (cb is None and ca is None) or (cb is not None and (ca is None or cb <= ca))
            if not cost_ok:
                continue
            strictly_better = (
                sb > sa or mb < ma or (cb is not None and (ca is None or cb < ca))
            )
            if strictly_better:
                dominated = True
                break
        a["pareto"] = not dominated


def search(
    body,
    store,
    counter,
    embedding_config,
    *,
    generator=None,
    task_generator=None,
    judge_generator=None,
    embedder=None,
    reranker=None,
    update=lambda report: None,
):
    overview, candidates, dev, test = plan(
        body,
        store,
        embedding_config,
        task_generator,
        counter=counter,
        judge_generator=judge_generator,
        generator=generator,
        embedder=embedder,
        reranker=reranker,
    )
    original_active = store.active_index_id()
    pruning = overview["pruning"]
    report = {
        "name": body.name,
        "created_at": datetime.now(UTC).isoformat(),
        "status": "running",
        "request": body.model_dump(mode="json"),
        "plan": overview,
        "judge": overview.get("judge"),
        "pruning": pruning,
        "cache_hits": 0,
        "cache_misses": 0,
        "variants": [],
        "best": None,
        "no_winner_reason": None,
        "constraint_summary": None,
        "holdout": [],
        "warnings": list(overview["warnings"]),
    }
    budget = RequestBudget(body.max_api_calls, body.max_estimated_tokens)
    budget_token = current_budget.set(budget)

    def trial(candidate, question, split, *, trial_objective=None, trial_generate=None):
        checkpoint()
        emit("trial_started", variant_id=candidate["id"], question_id=question.id, split=split)
        effective_objective = trial_objective or body.objective
        effective_generate = (
            (effective_objective in JUDGED) if trial_generate is None else bool(trial_generate)
        )
        sig = _resolved_provider_signature(
            candidate["graph"],
            store,
            embedding_config,
            effective_objective,
            effective_generate,
            report.get("judge"),
            generator=generator,
            task_generator=task_generator,
            judge_generator=judge_generator,
            embedder=embedder,
            reranker=reranker,
        )
        graph = Graph.model_validate(candidate["graph"])
        dependencies = resolve_graph_dependencies(graph, store)
        cache_key = _trial_cache_key(
            candidate["graph"],
            body.index_id,
            question,
            effective_generate,
            effective_objective,
            body.evaluation_k,
            sig,
            store=store,
            dependencies=dependencies,
        )
        if not body.ignore_cache:
            cached = _read_cached_trial(store, cache_key)
            if cached is not None:
                report["cache_hits"] += 1
                row = {
                    **cached,
                    "split": split,
                    "cached": True,
                }
                emit(
                    "trial_finished",
                    variant_id=candidate["id"],
                    question_id=question.id,
                    status=row["status"],
                    score=row["score"],
                )
                return row

        report["cache_misses"] += 1
        index = store.load_index(body.index_id)
        result = query(
            question.question,
            index,
            store,
            counter,
            RetrievalConfig(),
            graph=graph,
            generate=effective_generate,
            generator=generator,
            task_generator=task_generator,
            embedder=embedder,
            reranker=reranker,
            max_api_calls=body.per_query_calls,
            max_estimated_tokens=min(body.max_estimated_tokens, 500000),
            dependencies=dependencies,
        )
        snapshot = store.load_index(result["index_id"])
        metrics = run_metrics(result, snapshot, question.reference())
        quality = retrieval_quality(
            question.reference(),
            [Hit.model_validate(h) for h in result["retrieved"]],
            snapshot,
            body.evaluation_k,
        )
        score = (
            metrics.get(effective_objective)
            if effective_objective == "context_evidence_recall"
            else quality.get(effective_objective)
        )
        judgment = None
        if effective_objective in JUDGED and effective_generate and result["status"] == "completed":
            judge_ledger = Ledger(store, result["run_id"] + "-judge", 1, body.max_estimated_tokens)
            judge_ledger.begin("evaluation_judge")
            reference = question if question.expected_answer or not question.answerable else None
            if reference is not None and not reference.answerable and not reference.expected_answer:
                reference = reference.model_copy(
                    update={
                        "expected_answer": "La domanda non è rispondibile dai documenti: "
                        "la risposta corretta deve astenersi."
                    }
                )
            effective_judge = (
                None
                if (body.judge_provider_id is not None or body.judge_model is not None)
                else judge_generator
            )
            judgment, _ = judge_ledger.call(
                "evaluation_judge",
                len(json.dumps(result.get("context", "")).encode())
                + len(json.dumps(result["answer"]).encode())
                + 4000,
                lambda: (
                    (
                        value := judge_answer(
                            result,
                            reference,
                            effective_judge,
                            store=store,
                            provider_id=body.judge_provider_id,
                            model=body.judge_model,
                        )
                    ),
                    value,
                ),
            )
            store.save_judgment(result["run_id"], judgment)
            if judgment["status"] == "completed":
                score = judgment["grades"][effective_objective]["score"]
        reference = question.reference()
        store.save_web_metadata(
            result["run_id"],
            {"metrics": metrics, "benchmark": reference.model_dump(mode="json") if reference else None},
        )
        cost = metrics["query_cost_usd"]
        if judgment is not None:
            cost = cost + judgment["cost"] if cost is not None and judgment.get("cost") is not None else None
        row = {
            "question_id": question.id,
            "run_id": result["run_id"],
            "split": split,
            "cached": False,
            "status": "completed"
            if result["status"] in {"completed", "retrieval_only"} and score is not None
            else "failed",
            "score": score,
            "quality": quality,
            "context_evidence_recall": metrics["context_evidence_recall"],
            "duration_ms": result["duration_ms"],
            "cost_usd": cost,
            "error": result.get("error") or (judgment or {}).get("error"),
        }
        if row["score"] is None and not row["error"]:
            row["error"] = tr(
                "La metrica scelta non è valutabile per questa risposta",
                "The selected metric cannot be evaluated for this answer",
            )
        _write_cached_trial(store, cache_key, row)
        emit(
            "trial_finished",
            variant_id=candidate["id"],
            question_id=question.id,
            status=row["status"],
            score=score,
        )
        return row

    def prepare_chunking(candidate, record):
        raw = copy.deepcopy(candidate["graph"])
        for identifier, config in candidate["chunking"].items():
            from raglab.chunking_service import chunk_job

            node = next(n for n in raw["nodes"] if n["id"] == identifier)
            selected = store.load_index(node["parameters"].get("index_id") or body.index_id)
            snapshot, _ = chunk_job(
                selected,
                ChunkConfig.model_validate(config),
                counter,
                store,
                cancel_check=checkpoint,
                generator=task_generator or generator,
            )
            node["parameters"]["index_id"] = snapshot.id
        candidate["graph"] = raw
        record["graph"] = raw
        store.activate_index(original_active)

    try:
        if body.mode == "smart_search":
            _run_smart_search(
                body=body,
                baseline_candidate=candidates[0],
                dev=dev,
                store=store,
                embedding_config=embedding_config,
                report=report,
                trial=trial,
                prepare_chunking=prepare_chunking,
                update=update,
            )
            candidates = []
            pruning = {**pruning, "active": False}
        stage1_questions = _select_stage1_questions(dev) if pruning["active"] else list(dev)
        stage1_objective = pruning["stage1_objective"]
        stage1_generate = False if pruning["pregen_screening"] else (body.objective in JUDGED)

        for candidate in candidates:
            checkpoint()
            record = {
                **copy.deepcopy(candidate),
                "rows": [],
                "stage": 1,
                "pruned": False,
            }
            report["variants"].append(record)
            if candidate.get("error"):
                record["summary"] = aggregate([], body.objective, len(dev))
                update(report)
                continue
            try:
                prepare_chunking(candidate, record)
                for question in stage1_questions:
                    row = trial(
                        candidate,
                        question,
                        "dev",
                        trial_objective=stage1_objective,
                        trial_generate=stage1_generate,
                    )
                    record["rows"].append(row)
                    s1_summary = aggregate(record["rows"], stage1_objective, len(stage1_questions))
                    record["stage1_summary"] = s1_summary
                    record["stage1_score"] = s1_summary["score"]
                    record["summary"] = (
                        aggregate(record["rows"], body.objective, len(dev))
                        if not pruning["pregen_screening"]
                        else aggregate([], body.objective, len(dev))
                    )
                    update(report)
                    checkpoint()
                    if _is_budget_error(row.get("error")):
                        raise ConfigurationError(row["error"])
            except ConfigurationError:
                raise
            except (ValueError, OSError, RuntimeError) as error:
                record["error"] = str(error)
            s1_summary = aggregate(record["rows"], stage1_objective, len(stage1_questions))
            record["stage1_summary"] = s1_summary
            record["stage1_score"] = s1_summary["score"]
            record["summary"] = (
                aggregate(record["rows"], body.objective, len(dev))
                if not pruning["pregen_screening"]
                else aggregate([], body.objective, len(dev))
            )
            update(report)

        if pruning["active"]:
            stage1_ranked = _stage1_rank_eligible(
                report["variants"], stage1_objective, len(stage1_questions)
            )
            finalist_ids = []
            baseline_rec = next(
                (r for r in report["variants"] if r["id"] == "baseline" and not r.get("error")), None
            )
            if baseline_rec is not None:
                finalist_ids.append("baseline")
            for rec in stage1_ranked:
                if rec["id"] != "baseline" and len(finalist_ids) < (
                    body.stage2_top_k + (1 if baseline_rec is not None else 0)
                ):
                    finalist_ids.append(rec["id"])
            finalist_set = set(finalist_ids)
            stage1_q_ids = {q.id for q in stage1_questions}

            for record in report["variants"]:
                if record["id"] not in finalist_set:
                    if not record.get("error"):
                        record["pruned"] = True
                        record["prune_reason"] = tr(
                            "Scartata nella potatura a 2 fasi (Fase 1)",
                            "Pruned during 2-stage pruning (Stage 1)",
                        )
                    update(report)
                    continue
                checkpoint()
                record["stage"] = 2
                record["pruned"] = False
                if pruning["pregen_screening"]:
                    record["rows"] = []
                    remaining_questions = list(dev)
                else:
                    remaining_questions = [q for q in dev if q.id not in stage1_q_ids]
                candidate = next(c for c in candidates if c["id"] == record["id"])
                try:
                    for question in remaining_questions:
                        row = trial(
                            candidate,
                            question,
                            "dev",
                            trial_objective=body.objective,
                            trial_generate=body.objective in JUDGED,
                        )
                        record["rows"].append(row)
                        record["summary"] = aggregate(record["rows"], body.objective, len(dev))
                        update(report)
                        checkpoint()
                        if row.get("error") and "Budget complessivo" in row["error"]:
                            raise ConfigurationError(row["error"])
                except ConfigurationError:
                    raise
                except (ValueError, OSError, RuntimeError) as error:
                    record["error"] = str(error)
                record["summary"] = aggregate(record["rows"], body.objective, len(dev))
                update(report)
        else:
            for record in report["variants"]:
                if not record.get("error") and not record.get("pruned"):
                    record["stage"] = 2

        compute_pareto_frontier(report["variants"])
        evaluated = [
            v for v in report["variants"] if not v.get("pruned") and not v.get("error")
        ]
        ranked = [v for v in evaluated if v["summary"]["score"] is not None]
        ranked.sort(
            key=lambda v: (
                -v["summary"]["score"],
                v["summary"]["mean_cost_usd"]
                if v["summary"]["mean_cost_usd"] is not None
                else math.inf,
                v["id"] != "baseline",
                v["id"],
            )
        )
        for position, candidate in enumerate(ranked, 1):
            candidate["rank"] = position

        excluded_by = {"max_mean_ms": 0, "max_cost_usd": 0, "max_error_rate": 0}
        for candidate in evaluated:
            violations = _evaluate_constraints(candidate["summary"], body.constraints)
            if candidate["summary"]["score"] is None and "max_error_rate" not in violations:
                violations.append("max_error_rate")
            candidate["constraint_violations"] = violations
            candidate["constraints_passed"] = (
                len(violations) == 0 and candidate["summary"]["score"] is not None
            )
            for key in violations:
                excluded_by[key] += 1
        eligible = [candidate for candidate in ranked if candidate.get("constraints_passed")]

        constraints_active = (
            body.constraints.max_mean_ms is not None
            or body.constraints.max_cost_usd is not None
            or body.constraints.max_error_rate > 0.0
            or excluded_by["max_error_rate"] > 0
        )
        report["constraint_summary"] = {
            "active": constraints_active,
            "evaluated": len(evaluated),
            "passed": len(eligible),
            "excluded_by": excluded_by,
        }

        if eligible:
            winner = eligible[0]
            baseline = next((v for v in eligible if v["id"] == "baseline"), None)
            all_baseline = next((v for v in ranked if v["id"] == "baseline"), None)
            ref_baseline = baseline or all_baseline
            report["best"] = {
                "variant_id": winner["id"],
                "graph": winner["graph"],
                "changes": winner["changes"],
                "score": winner["summary"]["score"],
                "baseline_score": ref_baseline["summary"]["score"] if ref_baseline else None,
                "improvement": winner["summary"]["score"] - ref_baseline["summary"]["score"]
                if ref_baseline
                else None,
                "basis": "dev",
                "reason": tr(
                    "Migliore media sulla metrica scelta tra le varianti conformi ai vincoli; "
                    "a parità preferisce il costo noto minore e la configurazione attuale.",
                    "Best average score on the selected metric among constraint-compliant variants; "
                    "ties favor lower known cost and the current configuration.",
                ),
            }
            if body.validate_test and test:
                for candidate in [
                    winner,
                    *([all_baseline] if all_baseline and all_baseline["id"] != winner["id"] else []),
                ]:
                    holdout_record = {
                        "variant_id": candidate["id"],
                        "rows": [],
                        "summary": aggregate([], body.objective, len(test)),
                    }
                    report["holdout"].append(holdout_record)
                    for question in test:
                        checkpoint()
                        row = trial(candidate, question, "test")
                        holdout_record["rows"].append(row)
                        holdout_record["summary"] = aggregate(
                            holdout_record["rows"], body.objective, len(test)
                        )
                        update(report)
                        checkpoint()
                        if _is_budget_error(row.get("error")):
                            raise ConfigurationError(row["error"])
        elif evaluated:
            reasons = []
            if excluded_by["max_mean_ms"]:
                reasons.append(
                    tr(
                        f"latenza media > {body.constraints.max_mean_ms} ms ({excluded_by['max_mean_ms']})",
                        f"avg latency > {body.constraints.max_mean_ms} ms ({excluded_by['max_mean_ms']})",
                    )
                )
            if excluded_by["max_cost_usd"]:
                reasons.append(
                    tr(
                        f"costo medio > ${body.constraints.max_cost_usd} o sconosciuto "
                        f"({excluded_by['max_cost_usd']})",
                        f"avg cost > ${body.constraints.max_cost_usd} or unknown "
                        f"({excluded_by['max_cost_usd']})",
                    )
                )
            if excluded_by["max_error_rate"]:
                reasons.append(
                    f"error rate > {body.constraints.max_error_rate} ({excluded_by['max_error_rate']})"
                )
            report["no_winner_reason"] = (
                tr(
                    "Nessuna configurazione rispetta tutti i vincoli impostati: ",
                    "No configuration satisfies all constraints: ",
                )
                + ", ".join(
                    reasons or [tr("nessuna variante valutata valida", "no valid evaluated variant")]
                )
                + tr(
                    ". Puoi comunque applicare manualmente una variante Pareto dalla tabella.",
                    ". You can still apply a Pareto variant manually from the table.",
                )
            )
        report["status"] = "completed"
    except ExecutionCancelledError as error:
        report["status"] = "cancelled"
        report["error"] = str(error)
        report["best"] = None
    except ConfigurationError as error:
        report["status"] = "budget_exhausted" if "budget" in str(error).lower() else "failed"
        report["error"] = str(error)
        report["best"] = None
    except Exception as error:
        report.update(status="failed", error=str(error), best=None)
    finally:
        if original_active:
            try:
                store.activate_index(original_active)
            except ValueError:
                pass
        report["budget"] = budget.summary()
        current_budget.reset(budget_token)
        update(report)
    return report


def install(
    app,
    store,
    locks,
    get_counter,
    *,
    generator=None,
    task_generator=None,
    judge_generator=None,
    embedder=None,
    reranker=None,
    jobs=None,
):
    boot_id = jobs.boot_id if jobs is not None else uuid4().hex
    exp_jobs, jobs_lock = {}, threading.Lock()
    directory = store.root / "experiments"
    directory.mkdir(exist_ok=True)
    for path in directory.glob("*.json"):
        try:
            previous = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            continue
        if (
            isinstance(previous, dict)
            and previous.get("status") == "running"
            and previous.get("owner_boot_id") != boot_id
        ):
            write_json(
                path,
                {
                    **previous,
                    "status": "interrupted",
                    "best": None,
                    "error": tr(
                        "Il server è stato riavviato: le prove completate sono conservate.",
                        "Server restarted: completed trials are preserved.",
                    ),
                },
            )

    def config():
        return embedder.config if embedder else resolve_embedding_config(store)

    @app.post("/api/experiments/plan")
    def preflight(body: SearchRequest):
        try:
            return plan(
                body,
                store,
                config(),
                task_generator,
                counter=get_counter(),
                judge_generator=judge_generator,
                generator=generator,
                embedder=embedder,
                reranker=reranker,
            )[0]
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/api/experiments/suggest")
    def suggest(body: SuggestRequest):
        try:
            return suggest_search(body, store, config())
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.get("/api/experiments")
    def history():
        records = []
        for path in directory.glob("*.json"):
            try:
                records.append(detail(path.stem))
            except (HTTPException, OSError, ValueError, UnicodeDecodeError):
                continue
        return [
            {
                "id": r["id"],
                "name": r["name"],
                "status": r["status"],
                "created_at": r["created_at"],
                "best": r.get("best", {}).get("score") if r.get("best") else None,
            }
            for r in sorted(records, key=lambda r: r["created_at"], reverse=True)[:30]
        ]

    @app.get("/api/experiments/{identifier}")
    def detail(identifier: str):
        if len(identifier) != 32 or any(c not in "0123456789abcdef" for c in identifier):
            raise HTTPException(404, tr("Esperimento non trovato", "Experiment not found"))
        with jobs_lock:
            job = exp_jobs.get(identifier)
        if job is not None:
            with job["lock"]:
                snapshot = copy.deepcopy(job["report"])
                if not job.get("finished"):
                    snapshot["status"] = "running"
                return snapshot
        path = directory / f"{identifier}.json"
        if not path.is_file():
            raise HTTPException(
                404,
                tr("Esperimento non presente in questo account", "Experiment not found in this workspace"),
            )
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            raise HTTPException(
                404, tr("Esperimento corrotto o illeggibile", "Experiment corrupted or unreadable")
            ) from None

    @app.post("/api/experiments")
    def start(body: SearchRequest):
        if not body.name.strip():
            body = body.model_copy(
                update={"name": tr("Confronto parametri", "Parameter comparison")}
            )
        try:
            overview = plan(
                body,
                store,
                config(),
                task_generator,
                counter=get_counter(),
                judge_generator=judge_generator,
                generator=generator,
                embedder=embedder,
                reranker=reranker,
            )[0]
            if not overview["can_run"]:
                raise ValueError(
                    tr("Nessuna configurazione eseguibile nella griglia", "No runnable configuration in grid")
                )
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        if locks.has_prefix("execution:") or not locks.try_acquire("experiment"):
            raise HTTPException(
                409,
                tr(
                    "Attendi il completamento dell’esecuzione in corso",
                    "Wait for the current execution to finish",
                ),
            )
        identifier = uuid4().hex
        logs = store.root / "execution-events"
        logs.mkdir(exist_ok=True)
        job = {
            "id": identifier,
            "events": [],
            "lock": threading.Lock(),
            "cancel": threading.Event(),
            "path": logs / f"{identifier}.jsonl",
            "finished": False,
        }
        path = directory / f"{identifier}.json"
        initial = {
            "id": identifier,
            "name": body.name,
            "status": "running",
            "owner_boot_id": boot_id,
            "created_at": datetime.now(UTC).isoformat(),
            "variants": [],
            "plan": overview,
            "judge": overview.get("judge"),
            "pruning": overview.get("pruning"),
            "cache_hits": 0,
            "cache_misses": 0,
        }
        job["report"] = initial
        with jobs_lock:
            exp_jobs[identifier] = job
        try:
            write_json(path, initial)
        except Exception:
            with jobs_lock:
                exp_jobs.pop(identifier, None)
            locks.release("experiment")
            raise

        def persist(value):
            snapshot = copy.deepcopy({**value, "id": identifier, "owner_boot_id": boot_id})
            write_json(path, snapshot)
            with job["lock"]:
                job["report"] = snapshot

        context = copy_context()

        def run():
            token = current.set(job)
            try:
                search(
                    body,
                    store,
                    get_counter(),
                    config(),
                    generator=generator,
                    task_generator=task_generator,
                    judge_generator=judge_generator,
                    embedder=embedder,
                    reranker=reranker,
                    update=persist,
                )
            except Exception as error:
                value = detail(identifier)
                persist({**value, "status": "failed", "error": str(error)})
            finally:
                current.reset(token)
                with job["lock"]:
                    job["finished"] = True
                locks.release("experiment")
                with jobs_lock:
                    for old in list(exp_jobs)[:-20]:
                        if exp_jobs[old].get("finished"):
                            del exp_jobs[old]

        threading.Thread(target=lambda: context.run(run), daemon=True).start()
        return {"id": identifier}

    @app.post("/api/experiments/{identifier}/cancel")
    def cancel(identifier: str):
        with jobs_lock:
            job = exp_jobs.get(identifier)
        if job is None or job.get("finished"):
            raise HTTPException(
                409,
                tr(
                    "Esperimento già terminato o server riavviato",
                    "Experiment already finished or server restarted",
                ),
            )
        job["cancel"].set()
        return {"cancel_requested": True}

    @app.post("/api/experiments/{identifier}/recommendation")
    def recommendation(identifier: str, graph: Graph):
        report = detail(identifier)
        if report["status"] != "completed" or not report.get("best"):
            raise HTTPException(
                409,
                tr("Non è disponibile una raccomandazione completa", "No complete recommendation available"),
            )
        original = Graph.model_validate(report["request"]["graph"])
        if original.semantic_hash() != graph.semantic_hash():
            raise HTTPException(
                409,
                tr(
                    "Il grafo è cambiato dopo l’esperimento: esegui un nuovo confronto prima di "
                    "applicare la proposta",
                    "Graph changed after the experiment: run a new comparison before applying the proposal",
                ),
            )
        best = Graph.model_validate(report["best"]["graph"])
        return best.model_copy(update={"layout": graph.layout}).model_dump(mode="json")

    @app.post("/api/experiments/{identifier}/apply")
    def apply_variant(identifier: str, body: ApplyVariantRequest):
        report = detail(identifier)
        if report.get("status") not in {"completed", "cancelled", "budget_exhausted", "interrupted"}:
            raise HTTPException(
                409,
                tr(
                    "Attendi la conclusione dell'esperimento prima di applicare",
                    "Wait for the experiment to finish before applying",
                ),
            )
        variants_list = report.get("variants") or []
        exp_mode = report.get("request", {}).get("mode", "single_graph")
        if body.variant_id is None:
            if report.get("status") != "completed" or not report.get("best"):
                raise HTTPException(
                    409,
                    tr(
                        "Non è disponibile un vincitore automatico da applicare",
                        "No automatic winner available to apply",
                    ),
                )
            target_id = report["best"]["variant_id"]
            chosen = next((v for v in variants_list if v.get("id") == target_id), None)
            target_graph = Graph.model_validate(report["best"]["graph"])
            label = chosen.get("label", target_id) if chosen else target_id
        else:
            chosen = next((v for v in variants_list if v.get("id") == body.variant_id), None)
            if chosen is None:
                raise HTTPException(
                    404, tr("Variante non trovata nell'esperimento", "Variant not found in experiment")
                )
            summary = chosen.get("summary") or {}
            if chosen.get("error") or not (
                summary.get("complete") or summary.get("scored_questions", 0) > 0
            ):
                raise HTTPException(
                    409,
                    tr(
                        "La variante selezionata non è completata o contiene errori",
                        "Selected variant is incomplete or has errors",
                    ),
                )
            target_id = chosen["id"]
            target_graph = Graph.model_validate(chosen["graph"])
            label = chosen.get("label", target_id)
        req_block = report.get("request")
        if exp_mode == "multi_graph" and variants_list:
            original_raw = report["variants"][0]["graph"]
        elif isinstance(req_block, dict) and req_block.get("graph"):
            original_raw = req_block["graph"]
        else:
            raise HTTPException(
                409,
                tr(
                    "L'esperimento non contiene il grafo originale (interrotto prima dell'avvio).",
                    "Experiment does not contain the original graph (interrupted before starting).",
                ),
            )
        original = Graph.model_validate(original_raw)
        drifted = original.semantic_hash() != body.graph.semantic_hash()
        if exp_mode == "multi_graph":
            final_layout = dict(target_graph.layout or {})
        else:
            target_node_ids = {n.id for n in target_graph.nodes}
            final_layout = {
                node_id: pos
                for node_id, pos in body.graph.layout.items()
                if node_id in target_node_ids
            }
            for node_id, pos in (target_graph.layout or {}).items():
                if node_id in target_node_ids and node_id not in final_layout:
                    final_layout[node_id] = pos
        final_graph = target_graph.model_copy(update={"layout": final_layout})
        return {
            "variant_id": target_id,
            "label": label,
            "mode": exp_mode,
            "drifted": drifted,
            "graph": final_graph.model_dump(mode="json"),
        }
