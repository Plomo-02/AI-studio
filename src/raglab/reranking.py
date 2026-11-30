from __future__ import annotations

import math

import httpx

from raglab.generation import OPENROUTER_BASE_URL, GenerationError, LLMConfig, response_diagnostics
from raglab.http_client import pooled_client
from raglab.models import Hit


class OpenRouterReranker:
    def __init__(self, *, api_key=None, transport=None):
        self.api_key = api_key
        self.transport = transport

    def rank(self, question, hits, config):
        key = self.api_key or LLMConfig.from_env().api_key
        estimate = rerank_estimate(question, hits)
        if len(hits) > config.max_documents or estimate > config.max_input_bytes:
            raise ValueError("Reranking oltre il budget di documenti/byte del nodo; ridurre i candidati")
        diagnostics = {
            "gateway": "openrouter",
            "model": config.model,
            "requests_attempted": 0,
            "input_token_upper_bound_estimate": estimate,
            "cost": None,
            "usage": None,
        }
        payload = {
            "model": config.model,
            "query": question,
            "documents": [h.chunk.text for h in hits],
            "top_n": min(config.top_k, len(hits)),
            "provider": {"allow_fallbacks": False},
        }
        try:
            with pooled_client(transport=self.transport, timeout=60, follow_redirects=False) as client:
                diagnostics["requests_attempted"] = 1
                response = client.post(
                    OPENROUTER_BASE_URL + "/rerank",
                    json=payload,
                    headers={"Authorization": "Bearer " + key.get_secret_value()},
                )
                diagnostics["http_status"] = response.status_code
                response.raise_for_status()
                data = response.json()
        except httpx.HTTPStatusError:
            raise GenerationError(
                f"Reranking OpenRouter HTTP {diagnostics['http_status']}; nessun retry", diagnostics
            ) from None
        except (httpx.RequestError, ValueError):
            raise GenerationError("Risposta reranking OpenRouter non disponibile", diagnostics) from None
        if not isinstance(data, dict):
            raise GenerationError("Risposta reranking non valida", diagnostics)
        diagnostics.update(response_diagnostics(data))
        try:
            rows = data["results"]
            if not isinstance(rows, list) or len(rows) != min(config.top_k, len(hits)):
                raise ValueError
            indices = []
            for row in rows:
                i, score = row["index"], row["relevance_score"]
                if (
                    type(i) is not int
                    or not 0 <= i < len(hits)
                    or type(score) not in (int, float)
                    or not math.isfinite(score)
                ):
                    raise ValueError
                indices.append(i)
            if len(set(indices)) != len(indices):
                raise ValueError
            rows.sort(key=lambda row: (-row["relevance_score"], row["index"]))
            result = [
                Hit(
                    chunk=hits[row["index"]].chunk,
                    score=row["relevance_score"],
                    components={
                        **hits[row["index"]].components,
                        "input_score": hits[row["index"]].score,
                        "rerank": row["relevance_score"],
                        "rerank_rank": rank,
                    },
                )
                for rank, row in enumerate(rows, 1)
            ]
        except (ValueError, TypeError, KeyError):
            raise GenerationError(
                "Reranking: indici o score non validi; risultati rifiutati", diagnostics
            ) from None
        return result, diagnostics


def rerank_estimate(question, hits):
    return sum(len(h.chunk.text.encode("utf-8")) + len(question.encode("utf-8")) + 32 for h in hits)
