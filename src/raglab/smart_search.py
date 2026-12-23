"""Pure-Python Smart Search optimizer: Stratified Warmup + TPE + Local Coordinate Zoom."""

from __future__ import annotations

import json
import math
import random
from dataclasses import dataclass
from typing import Any, Literal

from raglab.pipeline import dense_descriptor

SMART_BUDGETS: dict[str, dict[str, int]] = {
    "fast": {"trials": 20, "stage1_questions": 5, "finalists": 4, "zoom_neighbors": 4},
    "balanced": {"trials": 45, "stage1_questions": 6, "finalists": 6, "zoom_neighbors": 6},
    "thorough": {"trials": 90, "stage1_questions": 8, "finalists": 8, "zoom_neighbors": 8},
}

_PASSTHROUGH_TYPES = {"hyde", "multi_query", "rewrite", "mmr", "rerank"}


@dataclass(frozen=True)
class SearchDimension:
    key: str
    node_id: str
    field: str
    kind: Literal["int", "float", "choice", "toggle"]
    values: tuple[Any, ...]
    label: str


def _canonicalize_config(
    config: dict[str, Any], disabled_nodes: set[str] | None = None
) -> dict[str, Any]:
    if not disabled_nodes:
        return config
    return {
        k: v
        for k, v in config.items()
        if k.split(".", 1)[0] not in disabled_nodes or k.endswith(".__enabled__")
    }


def _config_key(config: dict[str, Any], dimensions: list[SearchDimension] | None = None) -> str:
    disabled_nodes = {
        k[:-len(".__enabled__")]
        for k, v in config.items()
        if k.endswith(".__enabled__") and v is False
    }
    if disabled_nodes and dimensions:
        return json.dumps(_canonicalize_config(config, disabled_nodes), sort_keys=True, separators=(",", ":"))
    if disabled_nodes:
        return json.dumps(_canonicalize_config(config, disabled_nodes), sort_keys=True, separators=(",", ":"))
    return json.dumps(config, sort_keys=True, separators=(",", ":"))


def build_search_space(graph, base_index, store, embedding_config) -> dict[str, Any]:
    """Inspect active Flowgraph nodes and corpus indexes to construct the full search space."""
    normalized = graph.normalized()
    active_ids = set(normalized.validate_graph())
    active_nodes = [n for n in normalized.nodes if n.id in active_ids]

    first_index = next((n for n in active_nodes if n.type == "index_ref"), None)
    pinned_index_id = (
        str(first_index.parameters.get("index_id"))
        if first_index is not None and first_index.parameters.get("index_id")
        else None
    )
    pinned_index_mismatch = bool(pinned_index_id and pinned_index_id != base_index.id)
    effective_index = base_index
    if pinned_index_id and pinned_index_id != base_index.id:
        try:
            effective_index = store.load_index(pinned_index_id)
        except ValueError:
            effective_index = base_index

    has_non_bm25_stage = any(
        n.type in {"mmr", "graph_retrieve", "graph_agent", "hyde"} for n in active_nodes
    )
    all_bm25_retrieves = all(
        n.parameters.get("mode", "bm25") == "bm25" for n in active_nodes if n.type == "retrieve"
    )
    is_pure_bm25 = (not has_non_bm25_stage) and all_bm25_retrieves

    try:
        dense_descriptor(effective_index, store, embedding_config)
        dense_ready = True
    except ValueError:
        dense_ready = False

    dimensions: list[SearchDimension] = []

    def add_dim(
        node_id: str,
        field: str,
        kind: Literal["int", "float", "choice", "toggle"],
        values: list[Any],
        label: str,
    ) -> None:
        dedup = tuple(dict.fromkeys(values))
        if len(dedup) < 2:
            return
        dimensions.append(
            SearchDimension(
                key=f"{node_id}.{field}",
                node_id=node_id,
                field=field,
                kind=kind,
                values=dedup,
                label=label,
            )
        )

    first_retrieve = next((n for n in active_nodes if n.type == "retrieve"), None)
    if first_retrieve is not None:
        add_dim(
            first_retrieve.id,
            "top_k",
            "int",
            [2, 3, 4, 5, 6, 7, 8, 10, 12, 15],
            "Retrieval top-k",
        )
        add_dim(
            first_retrieve.id,
            "candidate_k",
            "int",
            [10, 15, 20, 30, 40, 50],
            "Search candidates",
        )
        if dense_ready:
            add_dim(
                first_retrieve.id,
                "mode",
                "choice",
                ["bm25", "dense", "hybrid"],
                "Retrieval mode",
            )
            add_dim(
                first_retrieve.id,
                "rrf_k",
                "int",
                [20, 40, 60, 80, 100],
                "RRF constant",
            )

    first_context = next((n for n in active_nodes if n.type == "context"), None)
    if first_context is not None:
        add_dim(
            first_context.id,
            "context_tokens",
            "int",
            [800, 1200, 1600, 2000, 2400, 3200, 4000],
            "Context token budget",
        )

    first_index = next((n for n in active_nodes if n.type == "index_ref"), None)
    if first_index is not None:
        can_rechunk_bm25 = (
            (not dense_ready)
            and is_pure_bm25
            and effective_index.chunk_config.strategy != "semantic"
            and getattr(effective_index.chunk_config, "contextual_mode", "none") != "llm"
        )
        if can_rechunk_bm25:
            add_dim(
                first_index.id,
                "chunking.max_tokens",
                "int",
                [128, 192, 256, 384, 512, 768],
                "Chunk size (BM25)",
            )
        else:
            compatible_ids: list[str] = [effective_index.id]
            for meta in store.list_indexes():
                if meta["collection_id"] != effective_index.collection_id or meta["id"] == effective_index.id:
                    continue
                snap = store.load_index(meta["id"])
                try:
                    dense_descriptor(snap, store, embedding_config)
                    compatible_ids.append(snap.id)
                except ValueError:
                    continue
            if len(compatible_ids) > 1:
                add_dim(
                    first_index.id,
                    "index_id",
                    "choice",
                    compatible_ids[:8],
                    "Pre-built index",
                )

    first_graph_ret = next((n for n in active_nodes if n.type == "graph_retrieve"), None)
    if first_graph_ret is not None:
        add_dim(first_graph_ret.id, "max_hops", "int", [1, 2, 3], "GraphRAG hops")
        add_dim(first_graph_ret.id, "top_k", "int", [5, 10, 15, 20], "GraphRAG top-k")
        add_dim(
            first_graph_ret.id,
            "graph_weight",
            "float",
            [0.2, 0.4, 0.6, 0.8],
            "Graph weight",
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
        add_dim(first_agent.id, "max_steps", "int", [1, 2, 3, 4, 6], "Agent max steps")
        add_dim(first_agent.id, "max_tool_calls", "int", [1, 2, 3, 5, 8], "Agent max tool calls")

    first_rerank = next((n for n in active_nodes if n.type == "rerank"), None)
    if first_rerank is not None:
        add_dim(first_rerank.id, "top_k", "int", [3, 5, 8, 10], "Rerank top-k")
        add_dim(
            first_rerank.id,
            "blend_alpha",
            "float",
            [0.0, 0.25, 0.5, 0.75, 1.0],
            "Rerank blend alpha",
        )

    first_mmr = next((n for n in active_nodes if n.type == "mmr"), None)
    if first_mmr is not None:
        add_dim(
            first_mmr.id,
            "lambda_mult",
            "float",
            [0.3, 0.5, 0.7, 0.85],
            "MMR diversity (lambda)",
        )

    for node in active_nodes:
        if node.type in _PASSTHROUGH_TYPES:
            add_dim(node.id, "__enabled__", "toggle", [True, False], f"{node.id} ON/OFF")

    space_size = 1
    for dim in dimensions:
        space_size *= len(dim.values)
        if space_size > 1_000_000:
            break

    return {
        "dimensions": dimensions,
        "dense_ready": dense_ready,
        "is_pure_bm25": is_pure_bm25,
        "space_size": space_size if dimensions else 0,
        "effective_index_id": effective_index.id,
        "pinned_index_id": pinned_index_id,
        "pinned_index_mismatch": pinned_index_mismatch,
    }


def extract_baseline_config(graph, dimensions: list[SearchDimension], base_index) -> dict[str, Any]:
    """Read the baseline values matching each SearchDimension from the current graph."""
    by_id = {n.id: n for n in graph.nodes}
    config: dict[str, Any] = {}
    for dim in dimensions:
        if dim.kind == "toggle":
            config[dim.key] = True
            continue
        node = by_id.get(dim.node_id)
        if node is None:
            config[dim.key] = dim.values[0]
            continue
        if dim.field == "chunking.max_tokens":
            val: Any = int(base_index.chunk_config.max_tokens)
        elif dim.field == "index_id":
            val = node.parameters.get("index_id") or base_index.id
        else:
            val = node.parameters.get(dim.field, dim.values[0])
        if val not in dim.values:
            if dim.kind in {"int", "float"} and isinstance(val, (int, float)):
                val = min(dim.values, key=lambda item: abs(float(item) - float(val)))
            else:
                val = dim.values[0]
        config[dim.key] = val
    return config


class SmartSearchOptimizer:
    """Deterministic Stratified Warmup + Pure-Python TPE + Local Coordinate Zoom."""

    def __init__(
        self,
        dimensions: list[SearchDimension],
        budget: int,
        *,
        seed: int = 42,
        gamma: float = 0.25,
        explore_prob: float = 0.18,
    ) -> None:
        self.dimensions = list(dimensions)
        self.budget = max(0, int(budget))
        self.gamma = gamma
        self.explore_prob = explore_prob
        self._rng = random.Random(seed)
        self._seen: set[str] = set()
        self._observations: list[tuple[dict[str, Any], float]] = []

        if self.dimensions and self.budget > 0:
            target_warmup = max(8, min(self.budget // 3, 2 * len(self.dimensions)))
            self.warmup_count = min(self.budget, target_warmup)
            self._warmup_queue: list[dict[str, Any]] = self._build_stratified_warmup(self.warmup_count)
        else:
            self.warmup_count = 0
            self._warmup_queue = []

    def mark_seen(self, config: dict[str, Any]) -> None:
        self._seen.add(_config_key(config))

    def tell(self, config: dict[str, Any], score: float) -> None:
        key = _config_key(config)
        self._seen.add(key)
        self._observations.append((dict(config), float(score)))

    def _build_stratified_warmup(self, count: int) -> list[dict[str, Any]]:
        """Latin-hypercube-style stratified sampling across every dimension."""
        if not self.dimensions or count <= 0:
            return []
        per_dim: list[list[Any]] = []
        for dim in self.dimensions:
            vals = list(dim.values)
            n_vals = len(vals)
            # Tile strata evenly across `count` slots then shuffle
            picks = [vals[int((i + self._rng.random()) * n_vals / count) % n_vals] for i in range(count)]
            self._rng.shuffle(picks)
            per_dim.append(picks)
        samples: list[dict[str, Any]] = []
        for i in range(count):
            cfg = {dim.key: per_dim[d_idx][i] for d_idx, dim in enumerate(self.dimensions)}
            samples.append(cfg)
        return samples

    def _random_sample(self) -> dict[str, Any]:
        return {dim.key: self._rng.choice(dim.values) for dim in self.dimensions}

    def _numeric_density(self, idx: int, obs_indices: list[int], n_vals: int) -> float:
        if not obs_indices:
            return 1.0 / max(1, n_vals)
        bandwidth = max(0.75, n_vals / max(2.0, math.sqrt(len(obs_indices)) * 2.0))
        denom = 0.0
        for oi in obs_indices:
            diff = (idx - oi) / bandwidth
            denom += math.exp(-0.5 * diff * diff)
        # Mild uniform prior to avoid zero probabilities
        return (denom / len(obs_indices) + 0.08 / max(1, n_vals)) / 1.08

    def _cat_density(self, val: Any, obs_vals: list[Any], n_vals: int) -> float:
        matches = sum(1 for item in obs_vals if item == val)
        return (matches + 1.0) / (len(obs_vals) + max(1, n_vals))

    def _sample_from_good(
        self, dim: SearchDimension, good_vals: list[Any]
    ) -> Any:
        if not good_vals:
            return self._rng.choice(dim.values)
        if dim.kind in {"int", "float"}:
            anchor = self._rng.choice(good_vals)
            try:
                anchor_idx = list(dim.values).index(anchor)
            except ValueError:
                return self._rng.choice(dim.values)
            spread = max(1, len(dim.values) // 4)
            step = int(round(self._rng.gauss(0, spread * 0.6)))
            target_idx = max(0, min(len(dim.values) - 1, anchor_idx + step))
            return dim.values[target_idx]
        # Categorical / toggle: draw from good distribution with small uniform mix
        if self._rng.random() < 0.2:
            return self._rng.choice(dim.values)
        return self._rng.choice(good_vals)

    def _tpe_suggest(self) -> dict[str, Any] | None:
        sorted_obs = sorted(self._observations, key=lambda pair: pair[1], reverse=True)
        n_good = max(2, int(math.ceil(len(sorted_obs) * self.gamma)))
        good = [cfg for cfg, _ in sorted_obs[:n_good]]
        bad = [cfg for cfg, _ in sorted_obs[n_good:]] or [cfg for cfg, _ in sorted_obs]

        best_candidate: dict[str, Any] | None = None
        best_ratio = float("-inf")
        for _ in range(32):
            cand: dict[str, Any] = {}
            log_ratio = 0.0
            for dim in self.dimensions:
                g_vals = [cfg[dim.key] for cfg in good if dim.key in cfg]
                b_vals = [cfg[dim.key] for cfg in bad if dim.key in cfg]
                chosen = self._sample_from_good(dim, g_vals)
                cand[dim.key] = chosen
                if dim.kind in {"int", "float"}:
                    vals_list = list(dim.values)
                    c_idx = vals_list.index(chosen)
                    g_idxs = [vals_list.index(v) for v in g_vals if v in vals_list]
                    b_idxs = [vals_list.index(v) for v in b_vals if v in vals_list]
                    p_good = self._numeric_density(c_idx, g_idxs, len(vals_list))
                    p_bad = self._numeric_density(c_idx, b_idxs, len(vals_list))
                else:
                    p_good = self._cat_density(chosen, g_vals, len(dim.values))
                    p_bad = self._cat_density(chosen, b_vals, len(dim.values))
                log_ratio += math.log(max(p_good, 1e-9) / max(p_bad, 1e-9))
            if _config_key(cand) in self._seen:
                continue
            if log_ratio > best_ratio:
                best_ratio = log_ratio
                best_candidate = cand
        return best_candidate

    def ask(self) -> dict[str, Any] | None:
        if not self.dimensions:
            return None
        while self._warmup_queue:
            cand = self._warmup_queue.pop(0)
            if _config_key(cand) not in self._seen:
                self.mark_seen(cand)
                return cand
        if len(self._observations) >= 4 and self._rng.random() >= self.explore_prob:
            tpe_cand = self._tpe_suggest()
            if tpe_cand is not None:
                self.mark_seen(tpe_cand)
                return tpe_cand
        for _ in range(64):
            cand = self._random_sample()
            if _config_key(cand) not in self._seen:
                self.mark_seen(cand)
                return cand
        return None

    def zoom_neighbors(self, best_config: dict[str, Any], max_neighbors: int = 6) -> list[dict[str, Any]]:
        """Generate unseen immediate numeric neighbors around best_config (coordinate zoom)."""
        neighbors: list[dict[str, Any]] = []
        for dim in self.dimensions:
            if dim.kind not in {"int", "float"} or dim.key not in best_config:
                continue
            vals_list = list(dim.values)
            try:
                cur_idx = vals_list.index(best_config[dim.key])
            except ValueError:
                continue
            for delta in (-1, 1):
                nxt_idx = cur_idx + delta
                if 0 <= nxt_idx < len(vals_list):
                    cand = dict(best_config)
                    cand[dim.key] = vals_list[nxt_idx]
                    key = _config_key(cand)
                    if key not in self._seen:
                        self._seen.add(key)
                        neighbors.append(cand)
                        if len(neighbors) >= max_neighbors:
                            return neighbors
        return neighbors
