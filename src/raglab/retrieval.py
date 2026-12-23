from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter

import numpy as np

from raglab.i18n import tr
from raglab.models import Chunk, Hit, RetrievalConfig


def lexical_tokens(text: str) -> list[str]:
    """Unicode NFKC + casefold, parole/cifre/underscore; nessuno stemming o stopword."""
    return re.findall(r"\w+", unicodedata.normalize("NFKC", text).casefold())


def eligible_chunk(chunk: Chunk, config: RetrievalConfig) -> bool:
    return all(chunk.metadata.get(k) == v for k, v in config.filters.items()) and (
        not config.section_contains or config.section_contains.casefold() in (chunk.section or "").casefold()
    )


def select_hits(hits: list[Hit], config: RetrievalConfig) -> list[Hit]:
    selected, counts = [], Counter()
    for hit in hits:
        if config.min_score is not None and hit.score < config.min_score:
            continue
        doc = hit.chunk.source.document_id
        if config.max_per_document and counts[doc] >= config.max_per_document:
            continue
        selected.append(hit)
        counts[doc] += 1
        if len(selected) == config.top_k:
            break
    return selected


class BM25:
    def __init__(self, chunks: tuple[Chunk, ...]):
        self.chunks = chunks
        self.terms = [Counter(lexical_tokens(chunk.effective_retrieval_text)) for chunk in chunks]

    def search(self, query: str, config: RetrievalConfig, limit: int | None = None) -> list[Hit]:
        eligible = [i for i, chunk in enumerate(self.chunks) if eligible_chunk(chunk, config)]
        if not eligible:
            return []
        terms = set(lexical_tokens(query))
        lengths = {i: sum(self.terms[i].values()) for i in eligible}
        average = sum(lengths.values()) / len(eligible) or 1
        frequencies = {t: sum(t in self.terms[i] for i in eligible) for t in terms}
        hits = []
        for i in eligible:
            score = 0.0
            for term in terms:
                tf = self.terms[i][term]
                if tf:
                    df = frequencies[term]
                    idf = math.log(1 + (len(eligible) - df + 0.5) / (df + 0.5))
                    score += idf * tf * 2.5 / (tf + 1.5 * (0.25 + 0.75 * lengths[i] / average))
            if score > 0:
                hits.append(Hit(chunk=self.chunks[i], score=score, components={"bm25": score}))
        return sorted(hits, key=lambda h: (-h.score, h.chunk.id))[: limit or config.top_k]


def dense_search(
    chunks: tuple[Chunk, ...],
    matrix: np.ndarray,
    vector: np.ndarray,
    config: RetrievalConfig,
    limit: int | None = None,
) -> list[Hit]:
    if matrix.ndim != 2 or matrix.shape[0] != len(chunks) or vector.shape != (matrix.shape[1],):
        raise ValueError("Matrice vettoriale incompatibile con chunk o domanda")
    if not np.isfinite(matrix).all() or not np.isfinite(vector).all():
        raise ValueError(tr("Vettori non finiti", "Vectors contain non-finite values"))
    if not np.allclose(np.linalg.norm(matrix, axis=1), 1, atol=1e-5) or not np.isclose(
        np.linalg.norm(vector), 1, atol=1e-5
    ):
        raise ValueError(
            tr(
                "La ricerca coseno richiede vettori normalizzati",
                "Cosine search requires normalized vectors",
            )
        )
    eligible = [i for i, chunk in enumerate(chunks) if eligible_chunk(chunk, config)]
    if not eligible:
        return []
    scores = np.clip(matrix[eligible] @ vector, -1, 1)
    hits = [
        Hit(chunk=chunks[i], score=float(score), components={"cosine": float(score)})
        for i, score in zip(eligible, scores, strict=True)
    ]
    return sorted(hits, key=lambda h: (-h.score, h.chunk.id))[: limit or config.top_k]


def reciprocal_rank_fusion(
    lexical: list[Hit], semantic: list[Hit], *, top_k: int, rrf_k: int = 60
) -> list[Hit]:
    scores, chunks, components = {}, {}, {}
    for kind, ranking in (("bm25", lexical), ("cosine", semantic)):
        seen = set()
        for rank, hit in enumerate(ranking, 1):
            chunk_id = hit.chunk.id
            if chunk_id in seen:
                raise ValueError(
            tr(
                "Una classifica RRF contiene chunk duplicati",
                "An RRF ranking contains duplicate chunks",
            )
        )
            seen.add(chunk_id)
            chunks[chunk_id] = hit.chunk
            scores[chunk_id] = scores.get(chunk_id, 0) + 1 / (rrf_k + rank)
            components.setdefault(chunk_id, {}).update({kind: hit.score, f"{kind}_rank": rank})
    result = [
        Hit(chunk=chunks[key], score=value, components=components[key]) for key, value in scores.items()
    ]
    return sorted(result, key=lambda hit: (-hit.score, hit.chunk.id))[:top_k]


def retrieve(
    index,
    store,
    query: str,
    config: RetrievalConfig,
    embedder=None,
    *,
    embedding_text=None,
    allowed_chunk_ids=None,
):
    pool = max(config.top_k, config.candidate_k)
    chunks = tuple(c for c in index.chunks if allowed_chunk_ids is None or c.id in allowed_chunk_ids)
    if config.mode == "bm25":
        hits = BM25(chunks).search(query, config, pool)
        return select_hits(hits, config), {"mode": "bm25", "score_type": "bm25", "candidates": len(hits)}
    from raglab.embeddings import OpenRouterEmbedder, document_vector, query_vector, read_vectors
    from raglab.generation import ConfigurationError, GenerationError

    embedder = embedder or OpenRouterEmbedder()
    descriptor = store.load_vector_index(index.id, embedder.config.semantic_hash())
    if descriptor is None:
        raise ConfigurationError(
            tr(
                "Indice semantico non pronto: prepara gli embedding dal pannello di ricerca",
                "Semantic index is not ready: build embeddings from the Documents & Ingestion tab",
            )
        )
    if descriptor["chunk_ids"] != [c.id for c in index.chunks]:
        raise ValueError(
            tr(
                "L'indice semantico non corrisponde ai chunk della raccolta",
                "Semantic index does not match the collection chunks",
            )
        )
    metadata = {
        "mode": config.mode,
        "score_type": "cosine" if config.mode == "dense" else "rrf",
        "vector_index_id": descriptor["id"],
        "embedding_config": embedder.config.model_dump(),
    }
    if not any(eligible_chunk(chunk, config) for chunk in chunks):
        return [], {**metadata, "embedding": {"requests_attempted": 0, "cost": 0.0, "skipped": True}}
    try:
        vector, diagnostics = (
            document_vector(embedding_text, store, embedder)
            if embedding_text is not None
            else query_vector(query, store, embedder)
        )
    except GenerationError as error:
        error.diagnostics["operation"] = "query_embedding"
        raise
    matrix = read_vectors(store, descriptor["vectors_artifact"])
    if allowed_chunk_ids is not None:
        matrix = matrix[[i for i, chunk in enumerate(index.chunks) if chunk.id in allowed_chunk_ids]]
    if config.mode == "dense":
        hits = dense_search(chunks, matrix, vector, config, pool)
    else:
        lexical = BM25(chunks).search(query, config, config.candidate_k)
        semantic = dense_search(chunks, matrix, vector, config, config.candidate_k)
        hits = reciprocal_rank_fusion(lexical, semantic, top_k=2 * config.candidate_k, rrf_k=config.rrf_k)
        metadata.update(
            candidate_k=config.candidate_k,
            rrf_k=config.rrf_k,
            lexical_candidates=len(lexical),
            semantic_candidates=len(semantic),
        )
    return select_hits(hits, config), {**metadata, "embedding": diagnostics, "candidates": len(hits)}
