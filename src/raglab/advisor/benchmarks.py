"""Compare real graph topologies on dev; the final holdout is never passed to designers."""

import statistics

from raglab.advisor.compiler import materialize
from raglab.datasets import Item, load
from raglab.judging import judge_answer
from raglab.metrics import retrieval_quality, run_metrics
from raglab.models import Hit, RetrievalConfig
from raglab.pipeline import Ledger
from raglab.service import query

JUDGED = {"faithfulness", "answer_relevance", "answer_correctness"}


def benchmark_allowed(graph):
    active = set(graph.validate_graph())
    for node in graph.nodes:
        if node.id not in active:
            continue
        if node.type == "mcp_tools" or (node.type == "tools" and node.parameters.get("custom_tools")):
            return False
    return True


def trial(context, graph, item, split, candidate_id):
    def perform():
        context.check()
        result = query(
            item.question,
            context.index,
            context.store,
            context.counter,
            RetrievalConfig(),
            graph=graph,
            generate=context.body.objective in JUDGED,
            generator=context.generator,
            task_generator=context.task_generator,
            embedder=context.embedder,
            reranker=context.reranker,
            max_api_calls=context.body.max_query_calls,
            max_estimated_tokens=context.body.max_query_tokens,
        )
        snapshot = context.store.load_index(result["index_id"])
        reference = item.reference()
        metrics = run_metrics(result, snapshot, reference)
        quality = retrieval_quality(
            reference, [Hit.model_validate(h) for h in result.get("retrieved", [])], snapshot, 5
        )
        score = (
            metrics.get("context_evidence_recall")
            if context.body.objective == "context_evidence_recall"
            else quality.get(context.body.objective)
        )
        judgment = None
        if context.body.objective in JUDGED and result["status"] == "completed":
            ledger = Ledger(
                context.store, result["run_id"] + "-advisor-judge", 1, context.body.max_query_tokens
            )
            ledger.begin("judge")
            if not item.answerable and not item.expected_answer:
                item_reference = item.model_copy(
                    update={"expected_answer": "Astenersi: risposta non nei documenti"}
                )
            else:
                item_reference = item
            judgment, _ = ledger.call(
                "judge",
                len(str(result.get("context", "")).encode()) + 6000,
                lambda: ((value := judge_answer(result, item_reference, context.judge_generator)), value),
            )
            if judgment["status"] == "completed":
                score = judgment["grades"][context.body.objective]["score"]
        cost = metrics.get("query_cost_usd")
        if judgment:
            cost = cost + judgment["cost"] if cost is not None and judgment.get("cost") is not None else None
        return {
            "question_id": item.id,
            "split": split,
            "candidate_id": candidate_id,
            "run_id": result["run_id"],
            "score": score,
            "quality": quality,
            "context_evidence_recall": metrics.get("context_evidence_recall"),
            "duration_ms": result["duration_ms"],
            "cost_usd": cost,
            "status": result["status"],
            "error": result.get("error"),
        }

    return context.repo.operation(
        context.identifier,
        ["trial", graph.semantic_hash(), item.model_dump(mode="json"), split, context.body.objective],
        perform,
    )


def summarize(rows, objective):
    scores = [r["score"] for r in rows if r.get("score") is not None and not r.get("error")]
    costs = [r.get("cost_usd") for r in rows]
    return {
        "measured": bool(rows) and len(scores) == len(rows),
        "score": statistics.mean(scores) if scores and len(scores) == len(rows) else None,
        "questions": len(rows),
        "scored_questions": len(scores),
        "objective": objective,
        "mean_ms": statistics.mean(r["duration_ms"] for r in rows) if rows else None,
        "cost_usd": sum(costs) if costs and all(c is not None for c in costs) else None,
    }


def questions(context, split):
    if not context.body.dataset_id:
        return []
    dataset = load(context.store, context.body.dataset_id, context.index)
    rows = [Item.model_validate(q) for q in dataset["questions"] if q["split"] == split]
    if context.body.objective not in JUDGED:
        rows = [q for q in rows if q.answerable and q.evidence_sets]
    if context.body.objective == "answer_correctness" and any(
        q.answerable and not q.expected_answer for q in rows
    ):
        raise ValueError("La correttezza richiede risposte di riferimento per tutte le domande selezionate")
    return rows[: context.body.max_dev_questions]


def compare(context, candidates):
    if not context.body.evaluate:
        return {"status": "not_requested", "reason": "Confronto dev non richiesto", "candidates": []}
    items = questions(context, "dev")
    if not items:
        return {
            "status": "unavailable",
            "reason": "Servono domande dev adatte alla metrica",
            "candidates": [],
        }
    results = []
    for candidate in [{"id": "baseline", "graph": context.baseline.model_dump(mode="json")}, *candidates]:
        context.check()
        identifier = candidate["id"]
        try:
            if identifier == "baseline":
                graph = context.baseline
            else:
                graph, _, plan = materialize(candidate, context, prepare=context.body.prepare_resources)
                if plan.get("can_run") is False:
                    raise ValueError("Risorse non pronte")
            if not benchmark_allowed(graph):
                raise ValueError("Benchmark con tool operativi esterni non abilitato: usare servizi di prova")
            # Re-parsing may change document IDs, unlike re-chunking. Never reuse invalid gold labels.
            if context.body.dataset_id:
                for node in graph.nodes:
                    if node.type == "index_ref":
                        load(
                            context.store,
                            context.body.dataset_id,
                            context.store.load_index(node.parameters.get("index_id") or context.index.id),
                        )
            rows = [trial(context, graph, item, "dev", identifier) for item in items]
            results.append({"id": identifier, "rows": rows, **summarize(rows, context.body.objective)})
        except ValueError as error:
            from raglab.generation import ConfigurationError

            if isinstance(error, ConfigurationError):
                raise
            results.append({"id": identifier, "measured": False, "score": None, "error": str(error)})
        context.repo.event(
            context.identifier,
            "benchmark_candidate",
            candidate_id=identifier,
            measured=results[-1]["measured"],
            score=results[-1].get("score"),
        )
    eligible = []
    for row in results:
        if not row.get("measured") or row["id"] == "baseline":
            continue
        if context.body.latency_limit_ms and row["mean_ms"] > context.body.latency_limit_ms:
            continue
        if context.body.query_cost_limit_usd:
            if (
                row["cost_usd"] is None
                or row["cost_usd"] / row["questions"] > context.body.query_cost_limit_usd
            ):
                continue
        eligible.append(row)
    winner = max(eligible, key=lambda r: (r["score"], -r["mean_ms"])) if eligible else None
    baseline = next((r for r in results if r["id"] == "baseline"), {})
    improvement = (
        winner["score"] - baseline["score"] if winner and baseline.get("score") is not None else None
    )
    return {
        "status": "completed",
        "candidates": results,
        "winner_id": winner["id"] if winner else None,
        "improvement": improvement,
        "improvement_confirmed": improvement is not None and improvement >= context.body.minimum_improvement,
        "coverage": {"dev_used": len(items), "limit": context.body.max_dev_questions},
        "note": "Migliore tra i candidati misurati; le domande test non scelgono la configurazione",
    }


def holdout(context, candidate):
    if not context.body.evaluate:
        return {"status": "not_requested"}
    items = questions(context, "test")
    if not items:
        return {"status": "unavailable", "reason": "Nessuna domanda test adatta alla metrica"}
    graph, _, _ = materialize(candidate, context, prepare=context.body.prepare_resources)
    if not benchmark_allowed(graph) or not benchmark_allowed(context.baseline):
        return {"status": "unavailable", "reason": "Tool operativi non autorizzati nei benchmark"}
    rows = [trial(context, graph, item, "test", candidate["id"]) for item in items]
    baseline = [trial(context, context.baseline, item, "test", "baseline") for item in items]
    return {
        "status": "completed",
        "candidate_id": candidate["id"],
        "rows": rows,
        "candidate": summarize(rows, context.body.objective),
        "baseline": summarize(baseline, context.body.objective),
        "note": "Verifica finale separata; risultati esclusi dai cicli di progettazione",
    }
