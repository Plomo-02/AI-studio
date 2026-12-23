from __future__ import annotations

import math
from collections import Counter

import numpy as np

from raglab.embeddings import document_vector, query_vector, read_vectors
from raglab.i18n import tr
from raglab.knowledge.models import GraphRetrievalConfig
from raglab.knowledge.traversal import adjacency, find_paths, traverse
from raglab.knowledge.vectors import descriptor_for, vector_items
from raglab.models import Hit
from raglab.retrieval import BM25, eligible_chunk, lexical_tokens, retrieve, select_hits


def lexical_scores(query, texts, labels):
    terms = set(lexical_tokens(query))
    counters = [Counter(lexical_tokens(text)) for text in texts]
    average = sum(sum(c.values()) for c in counters) / max(1, len(counters)) or 1
    frequencies = {term: sum(term in c for c in counters) for term in terms}
    result = []
    normalized = " " + " ".join(lexical_tokens(query)) + " "
    for counts, label in zip(counters, labels, strict=True):
        score, length = 0.0, sum(counts.values())
        for term in terms:
            tf = counts[term]
            if tf:
                idf = math.log(1 + (len(counters) - frequencies[term] + 0.5) / (frequencies[term] + 0.5))
                score += idf * tf * 2.5 / (tf + 1.5 * (0.25 + 0.75 * length / average))
        phrase = " ".join(lexical_tokens(label))
        if phrase and " " + phrase + " " in normalized:
            score += 3
        result.append(score)
    return result


def ranked_scores(keys, lexical, dense, mode, rrf_k):
    if mode == "lexical":
        return {key: score for key, score in zip(keys, lexical, strict=True) if score > 0}
    if mode == "dense":
        return dict(zip(keys, dense, strict=True))
    result = {}
    for scores, require_positive in ((lexical, True), (dense, False)):
        ordered = sorted(zip(keys, scores, strict=True), key=lambda pair: (-pair[1], pair[0]))
        for rank, (key, score) in enumerate(ordered, 1):
            if require_positive and score <= 0:
                continue
            result[key] = result.get(key, 0) + 1 / (rrf_k + rank)
    return result


def normalized_scores(values):
    maximum = max(values.values(), default=0)
    return {key: max(0, score) / maximum if maximum > 0 else 0 for key, score in values.items()}


def knowledge_requirements(config):
    manual_paths = config.search_mode == "paths" and bool(config.path_source and config.path_target)
    return {
        "graph_vectors": config.seed_mode != "lexical" and not manual_paths,
        "chunk_vectors": config.chunk_mode in {"dense", "hybrid"},
    }


def validate_knowledge_query(graph, index, config):
    if graph.index_id != index.id or not set(graph.chunk_ids) <= {c.id for c in index.chunks}:
        raise ValueError(
            tr(
                "Il grafo di conoscenza non corrisponde all'indice e al chunking della run",
                "Knowledge graph does not match the run's index and chunking configuration",
            )
        )
    ids = {n.id for n in graph.nodes}
    if any(key and key not in ids for key in (config.path_source, config.path_target)):
        raise ValueError(
            tr(
                "Un estremo del percorso non esiste nella versione del grafo selezionata",
                "A path endpoint does not exist in the selected graph version",
            )
        )
    if config.path_source and config.path_source == config.path_target:
        raise ValueError(
            tr(
                "Scegli due estremi distinti per la ricerca dei percorsi",
                "Select two distinct endpoints for path search",
            )
        )
    if config.search_mode in {"community", "hybrid"} and config.community_level not in {
        c.level for c in graph.communities
    }:
        raise ValueError(
            tr("Livello di comunità non presente nel grafo", "Community level not found in graph")
        )


def graph_retrieve(
    index,
    store,
    query,
    config: GraphRetrievalConfig,
    embedder=None,
    *,
    embedding_text=None,
    knowledge_graph=None,
):
    graph = knowledge_graph or store.load_knowledge_graph(config.knowledge_graph_id, index_id=index.id)
    validate_knowledge_query(graph, index, config)
    scope = set(graph.chunk_ids)
    base_config = config.chunk_config()
    allowed = {c.id for c in index.chunks if c.id in scope and eligible_chunk(c, base_config)}
    metadata = {
        "mode": "graph",
        "score_type": "graph",
        "knowledge_graph_id": graph.id,
        "search_mode": config.search_mode,
        "traversal": config.traversal,
    }
    if not allowed:
        return [], {
            **metadata,
            "graph": {
                "seeds": [],
                "visited_node_ids": [],
                "visited_edge_ids": [],
                "paths": [],
                "communities": [],
                "note": tr("Nessuna fonte soddisfa i filtri", "No sources match the filters"),
            },
        }
    nodes, neighbors = adjacency(graph, config, allowed)
    candidates = [
        n
        for n in nodes.values()
        if (not config.seed_kinds or n.kind in config.seed_kinds)
        and (not config.seed_entity_types or n.entity_type in config.seed_entity_types)
    ]
    communities = [
        c for c in graph.communities if c.level == config.community_level and set(c.chunk_ids) & allowed
    ]
    item_keys = ["node:" + n.id for n in candidates] + ["community:" + c.id for c in communities]
    labels = [n.label for n in candidates] + [c.label for c in communities]
    texts = [n.label + " " + " ".join(n.aliases) + " " + n.description for n in candidates] + [
        c.summary for c in communities
    ]
    lexical = lexical_scores(query, texts, labels)
    requirements = knowledge_requirements(config)
    embedding_diagnostics = None
    dense = []
    if requirements["graph_vectors"]:
        descriptor = descriptor_for(graph, store, embedder.config)
        vector, embedding_diagnostics = (
            document_vector(embedding_text, store, embedder)
            if embedding_text is not None
            else query_vector(query, store, embedder)
        )
        matrix = read_vectors(store, descriptor["vectors_artifact"])
        if (
            matrix.shape != (len(vector_items(graph)), embedder.config.dimensions)
            or not np.isfinite(matrix).all()
            or not np.allclose(np.linalg.norm(matrix, axis=1), 1, atol=1e-5)
        ):
            raise ValueError("Vettori GraphRAG non validi o incompatibili")
        positions = {key: i for i, key in enumerate(descriptor["item_ids"])}
        dense = np.clip(matrix[[positions[key] for key in item_keys]] @ vector, -1, 1).tolist()
        metadata["embedding_config"] = embedder.config.model_dump(mode="json")
    mode = config.seed_mode if requirements["graph_vectors"] else "lexical"
    scores = ranked_scores(item_keys, lexical, dense, mode, config.rrf_k)
    seed_scores = {n.id: scores["node:" + n.id] for n in candidates if "node:" + n.id in scores}
    seeds = sorted(seed_scores.items(), key=lambda pair: (-pair[1], pair[0]))[: config.seed_k]
    seed_scores = normalized_scores(dict(seeds))
    seeds = list(seed_scores.items())
    selected_communities = []
    if config.search_mode in {"community", "hybrid"}:
        query_scores = normalized_scores({c.id: scores.get("community:" + c.id, 0) for c in communities})
        coverage = normalized_scores({c.id: len(set(c.chunk_ids) & allowed) for c in communities})
        ranked = sorted(
            communities,
            key=lambda c: (
                -(
                    config.community_query_weight * query_scores.get(c.id, 0)
                    + (1 - config.community_query_weight) * coverage[c.id]
                ),
                c.id,
            ),
        )
        selected_communities = ranked[: config.community_k]
        if config.search_mode == "community":
            seeds = []
        for rank, community in enumerate(selected_communities, 1):
            members = sorted(
                (key for key in community.node_ids if key in nodes),
                key=lambda key: (-seed_scores.get(key, 0), -len(neighbors.get(key, [])), key),
            )
            seeds.extend((key, 1 / rank) for key in members[: config.seed_k])
    merged = {}
    for key, score in seeds:
        merged[key] = max(score, merged.get(key, 0))
    seeds = sorted(merged.items(), key=lambda pair: (-pair[1], pair[0]))[: config.max_visited_nodes]
    if config.community_only and selected_communities:
        selected_nodes = {key for c in selected_communities for key in c.node_ids}
        nodes = {key: n for key, n in nodes.items() if key in selected_nodes}
        neighbors = {
            key: [(target, edge) for target, edge in values if target in selected_nodes]
            for key, values in neighbors.items()
            if key in selected_nodes
        }
    if config.search_mode == "paths":
        node_scores, traversal = find_paths(nodes, neighbors, seeds, config)
    else:
        node_scores, traversal = traverse(nodes, neighbors, seeds, config)
    chunks = {c.id: c for c in index.chunks}
    raw, node_support = Counter(), Counter()
    eligible_chunks = tuple(c for c in index.chunks if c.id in allowed)
    lexical_hits = BM25(eligible_chunks).search(query, base_config, limit=len(eligible_chunks))
    chunk_lexical = {h.chunk.id: h.score for h in lexical_hits}
    for key, score in node_scores.items():
        source_chunks = sorted(
            (identifier for identifier in nodes[key].chunk_ids if identifier in allowed),
            key=lambda identifier: (-chunk_lexical.get(identifier, 0), identifier),
        )
        for identifier in source_chunks[: config.max_chunks_per_node]:
            raw[identifier] += max(0, score)
            node_support[identifier] += 1
    for rank, community in enumerate(selected_communities, 1):
        for identifier in [key for key in community.chunk_ids if key in allowed][
            : config.max_chunks_per_node
        ]:
            raw[identifier] += 1 / rank
    graph_scores = normalized_scores(dict(raw))
    text_scores = normalized_scores({key: chunk_lexical.get(key, 0) for key in raw})
    hits = [
        Hit(
            chunk=chunks[key],
            score=(1 - config.chunk_text_weight) * graph_scores[key]
            + config.chunk_text_weight * text_scores[key],
            components={
                "graph_raw": raw[key],
                "graph_affinity": graph_scores[key],
                "graph_nodes": node_support[key],
                "chunk_bm25": chunk_lexical.get(key, 0),
            },
        )
        for key in raw
    ]
    hits.sort(key=lambda hit: (-hit.score, hit.chunk.id))
    hits = hits[: max(config.top_k, config.candidate_k)]
    if config.chunk_mode != "none":
        chunk_hits, chunk_metadata = retrieve(
            index,
            store,
            query,
            base_config.model_copy(
                update={"top_k": max(config.top_k, config.candidate_k), "min_score": None}
            ),
            embedder,
            embedding_text=embedding_text,
            allowed_chunk_ids=allowed if config.chunk_scope == "graph" else None,
        )
        pooled, by_id, components = Counter(), {}, {}
        for ranking, weight, name in (
            (hits, config.graph_weight, "graph"),
            (chunk_hits, 1 - config.graph_weight, "chunks"),
        ):
            for rank, hit in enumerate(ranking, 1):
                key = hit.chunk.id
                by_id[key] = hit.chunk
                pooled[key] += weight / (config.rrf_k + rank)
                components.setdefault(key, dict(hit.components)).update(
                    {f"{name}_rank": rank, f"{name}_score": hit.score}
                )
        hits = sorted(
            [Hit(chunk=by_id[key], score=value, components=components[key]) for key, value in pooled.items()],
            key=lambda h: (-h.score, h.chunk.id),
        )
        metadata.update(score_type="graph_rrf", chunk_retrieval=chunk_metadata)
        if embedding_diagnostics is None:
            embedding_diagnostics = chunk_metadata.get("embedding")
    if embedding_diagnostics is not None:
        metadata["embedding"] = embedding_diagnostics
    metadata["graph"] = {
        **traversal,
        "seeds": [
            {"id": key, "label": nodes[key].label, "score": score} for key, score in seeds if key in nodes
        ],
        "communities": [
            {"id": c.id, "label": c.label, "level": c.level, "summary_kind": c.summary_kind}
            for c in selected_communities
        ],
        "graph_nodes": len(graph.nodes),
        "graph_edges": len(graph.edges),
        "eligible_chunks": len(allowed),
        "candidate_chunks": len(raw),
    }
    return select_hits(hits, config), metadata
