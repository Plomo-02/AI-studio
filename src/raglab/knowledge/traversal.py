from __future__ import annotations

import heapq
import math
from collections import deque

from raglab.i18n import tr


def adjacency(graph, config, allowed_chunks):
    nodes = {
        n.id: n
        for n in graph.nodes
        if set(n.chunk_ids) & allowed_chunks and (not config.allowed_kinds or n.kind in config.allowed_kinds)
    }
    result = {key: [] for key in nodes}
    for edge in graph.edges:
        if (
            edge.source not in nodes
            or edge.target not in nodes
            or not set(edge.chunk_ids) & allowed_chunks
            or edge.weight < config.min_edge_weight
            or edge.confidence < config.min_confidence
            or (config.relation_types and edge.kind not in config.relation_types)
        ):
            continue
        if config.direction in {"out", "both"} or not edge.directed:
            result[edge.source].append((edge.target, edge))
        if config.direction in {"in", "both"} or not edge.directed:
            result[edge.target].append((edge.source, edge))
    for key in result:
        result[key].sort(key=lambda pair: (-pair[1].weight * pair[1].confidence, pair[0], pair[1].id))
        unique = {}
        for target, edge in result[key]:
            unique.setdefault(target, edge)
        result[key] = list(unique.items())[: config.max_neighbors]
    return nodes, result


def factor(edge, config):
    if config.edge_weighting == "uniform":
        return 1.0
    if config.edge_weighting == "confidence":
        return edge.confidence
    return edge.confidence * edge.weight / (1 + edge.weight)


def traverse(nodes, neighbors, seeds, config):
    # Le quattro strategie condividono limiti e provenienza, non l'ordine di espansione.
    seeds = [(key, score) for key, score in seeds if key in nodes][: config.max_visited_nodes]
    visited, traversed, parent, depth, scores = [], {}, {}, {}, {}
    examined_edges = {}
    fifo = deque((key, 0, score, None, None) for key, score in seeds)
    stack = list(reversed(list(fifo)))
    heap = [(-score, 0, key, None, None) for key, score in seeds]
    heapq.heapify(heap)
    truncated = False
    while heap if config.traversal == "weighted" else stack if config.traversal == "dfs" else fifo:
        if len(visited) >= config.max_visited_nodes:
            truncated = True
            break
        if config.traversal == "weighted":
            neg, hops, key, predecessor, edge_id = heapq.heappop(heap)
            score = -neg
        elif config.traversal == "dfs":
            key, hops, score, predecessor, edge_id = stack.pop()
        else:
            key, hops, score, predecessor, edge_id = fifo.popleft()
        if key in scores:
            continue
        visited.append(key)
        scores[key], depth[key], parent[key] = score, hops, predecessor
        if edge_id:
            traversed[edge_id] = (predecessor, key)
        if hops >= config.max_hops:
            continue
        additions = []
        for target, edge in neighbors.get(key, []):
            if edge.id not in examined_edges and len(examined_edges) >= config.max_visited_edges:
                truncated = True
                continue
            examined_edges[edge.id] = (key, target)
            if target in scores:
                continue
            penalty = (1 + math.log1p(len(neighbors.get(target, [])))) ** config.hub_penalty
            candidate = score * config.hop_decay * factor(edge, config) / penalty
            additions.append((target, hops + 1, candidate, key, edge.id))
        if config.traversal == "weighted":
            for target, hops, score, pred, edge in additions:
                heapq.heappush(heap, (-score, hops, target, pred, edge))
        elif config.traversal == "dfs":
            stack.extend(reversed(additions))
        else:
            fifo.extend(additions)
    pagerank = None
    if config.traversal == "pagerank" and visited:
        personalized = {key: max(0, score) for key, score in seeds if key in scores}
        if not sum(personalized.values()):
            personalized = dict.fromkeys(personalized, 1.0)
        total = sum(personalized.values()) or 1
        personalized = {key: personalized.get(key, 0) / total for key in visited}
        rank = dict(personalized)
        converged = False
        for _iteration in range(config.pagerank_iterations):
            next_rank = {key: (1 - config.pagerank_alpha) * personalized[key] for key in visited}
            dangling = 0
            for key in visited:
                outgoing = [
                    (target, max(factor(edge, config), 1e-12))
                    for target, edge in neighbors.get(key, [])
                    if target in rank and edge.id in examined_edges
                ]
                weight = sum(w for _, w in outgoing)
                if not weight:
                    dangling += rank[key]
                else:
                    for target, w in outgoing:
                        next_rank[target] += config.pagerank_alpha * rank[key] * w / weight
            for key in visited:
                next_rank[key] += config.pagerank_alpha * dangling * personalized[key]
            delta = sum(abs(next_rank[key] - rank[key]) for key in visited)
            rank = next_rank
            if delta < config.pagerank_tolerance:
                converged = True
                break
        scores = rank
        pagerank = {"iterations": _iteration + 1, "converged": converged, "delta": delta}
    paths = []
    for key in visited:
        path, cursor = [], key
        while cursor is not None:
            path.append(cursor)
            cursor = parent.get(cursor)
        paths.append(list(reversed(path)))
    return scores, {
        "algorithm": config.traversal,
        "visited_node_ids": visited,
        "visited_edge_ids": [key for key, (a, b) in examined_edges.items() if a in scores and b in scores],
        "examined_edges": len(examined_edges),
        "depths": depth,
        "paths": paths,
        "truncated": truncated,
        "pagerank": pagerank,
    }


def find_paths(nodes, neighbors, seeds, config):
    source = config.path_source or (seeds[0][0] if seeds else None)
    target = config.path_target or (seeds[1][0] if len(seeds) > 1 else None)
    if not source or not target:
        return {}, {
            "algorithm": "paths",
            "paths": [],
            "visited_node_ids": [],
            "visited_edge_ids": [],
            "truncated": False,
            "note": tr(
                "Servono due nodi di ingresso o estremi espliciti",
                "Two seed nodes or explicit endpoints are required",
            ),
        }
    if source not in nodes or target not in nodes:
        raise ValueError(
            tr(
                "Un estremo del percorso non è presente nel grafo filtrato",
                "A path endpoint is not present in the filtered graph",
            )
        )
    heap = [(0.0, (source,), ())]
    results, edge_paths, seen, examined = [], [], {source}, 0
    considered_edges, visited, limited = set(), [], False
    while heap and len(results) < config.max_paths and examined < config.path_search_budget:
        cost, path, edges = heapq.heappop(heap)
        examined += 1
        if path[-1] not in visited:
            visited.append(path[-1])
        if path[-1] == target:
            results.append(list(path))
            edge_paths.append(list(edges))
            continue
        if len(path) - 1 >= config.max_hops:
            continue
        for next_node, edge in neighbors.get(path[-1], []):
            if edge.id not in considered_edges and len(considered_edges) >= config.max_visited_edges:
                limited = True
                continue
            considered_edges.add(edge.id)
            if next_node in path:
                continue
            if len(seen) >= config.max_visited_nodes and next_node not in seen:
                limited = True
                continue
            seen.add(next_node)
            step = 1 if config.path_metric == "hops" else 1 / max(edge.weight * edge.confidence, 1e-9)
            heapq.heappush(heap, (cost + step, (*path, next_node), (*edges, edge.id)))
    scores = {}
    for rank, path in enumerate(results):
        for key in path:
            scores[key] = scores.get(key, 0) + 1 / (rank + 1)
    visited_edges = list(dict.fromkeys(edge for path in edge_paths for edge in path))
    return scores, {
        "algorithm": "paths",
        "paths": results,
        "edge_paths": edge_paths,
        "visited_node_ids": visited,
        "visited_edge_ids": visited_edges,
        "examined_states": examined,
        "truncated": limited or bool(heap and examined >= config.path_search_budget),
        "examined_edges": len(considered_edges),
        "source": source,
        "target": target,
    }
