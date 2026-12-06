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
from raglab.graph_studio import execution_plan
from raglab.graphs import Graph
from raglab.judging import judge_answer
from raglab.metrics import retrieval_quality, run_metrics
from raglab.models import ChunkConfig, Contract, Hit, RetrievalConfig, digest
from raglab.pipeline import Ledger
from raglab.pipeline_models import ModelName, ProviderId
from raglab.progress import ExecutionCancelledError, checkpoint, current, emit
from raglab.providers import (
    DEFAULT_GENERATION_MODEL,
    load_roles,
    resolve_client_config,
    resolve_provider_profile,
)
from raglab.service import query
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
JUDGED = {"faithfulness", "answer_relevance", "answer_correctness"}


class Axis(Contract):
    node_id: str = Field(min_length=1, max_length=80)
    field: str = Field(pattern=r"^[a-zA-Z_][a-zA-Z0-9_]*(\.[a-zA-Z_][a-zA-Z0-9_]*)*$", max_length=120)
    values: list[Any] = Field(min_length=1, max_length=8)


class SearchRequest(Contract):
    name: str = Field(default="Confronto parametri", min_length=1, max_length=100)
    index_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    dataset_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    graph: Graph
    axes: list[Axis] = Field(min_length=1, max_length=6)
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


def set_path(target, path, value):
    keys = path.split(".")
    for key in keys[:-1]:
        if target.get(key) is None:
            target[key] = {}
        if not isinstance(target[key], dict):
            raise ValueError("Il parametro non è un oggetto: " + path)
        target = target[key]
    target[keys[-1]] = value


def variants(body, base, store):
    graph = body.graph.normalized()
    active = set(graph.validate_graph())
    if graph.kind != "query":
        raise ValueError("La ricerca parametri richiede un grafo query")
    if len({(a.node_id, a.field) for a in body.axes}) != len(body.axes):
        raise ValueError("Lo stesso parametro non può comparire due volte nella griglia")
    size = math.prod(len(a.values) for a in body.axes)
    if size + 1 > body.max_variants:
        raise ValueError(
            f"La griglia contiene {size} combinazioni più la baseline: "
            "aumenta il limite varianti o riduci i valori"
        )
    by_id = {n.id: n for n in graph.nodes}
    for axis in body.axes:
        if axis.node_id not in active:
            raise ValueError("Scegli un nodo collegato al risultato: " + axis.node_id)
        if axis.field.startswith("chunking.") and by_id[axis.node_id].type != "index_ref":
            raise ValueError("I parametri chunking appartengono a un nodo Indice")
        json.dumps(axis.values, allow_nan=False)
    result = [
        {
            "id": "baseline",
            "label": "Configurazione attuale",
            "graph": graph.model_dump(mode="json"),
            "changes": [],
            "chunking": {},
        }
    ]
    seen = {digest({"graph": graph.semantic_hash(), "chunks": {}})}
    for i, values in enumerate(itertools.product(*(a.values for a in body.axes))):
        raw, chunks, changes = graph.model_dump(mode="json"), {}, []
        for axis, value in zip(body.axes, values, strict=True):
            node = next(n for n in raw["nodes"] if n["id"] == axis.node_id)
            changes.append({"node_id": axis.node_id, "field": axis.field, "value": value})
            if axis.field.startswith("chunking."):
                selected = store.load_index(node["parameters"].get("index_id") or base.id)
                config = chunks.setdefault(axis.node_id, selected.chunk_config.model_dump(mode="json"))
                set_path(config, axis.field[len("chunking.") :], value)
            else:
                set_path(node["parameters"], axis.field, value)
        candidate = {
            "id": f"v-{i + 1}",
            "label": f"Combinazione {i + 1}",
            "graph": raw,
            "changes": changes,
            "chunking": chunks,
        }
        try:
            configured = Graph.model_validate(raw)
            for config in chunks.values():
                parsed = ChunkConfig.model_validate(config)
                if parsed.strategy == "semantic":
                    raise ValueError(
                        "Per confrontare chunking semantico usa versioni di indice già preparate, "
                        "variando index_id"
                    )
            fingerprint = digest({"graph": configured.semantic_hash(), "chunks": chunks})
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
        except ValueError as error:
            candidate["error"] = str(error)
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
                f"Contextual chunking oltre contextual_max_calls={ctx_plan['max_calls']} "
                f"({ctx_plan['calls']} chiamate richieste)",
            )
    return total_calls, None


def _resolve_judge_info(body, store, *, judge_generator=None) -> dict[str, str | None] | None:
    """Validate optional judge provider/model overrides and resolve effective judge metadata."""
    if body.judge_provider_id is not None:
        profile = resolve_provider_profile(store, role="generation", provider_id=body.judge_provider_id)
        if not profile.capabilities.chat:
            raise ValueError(
                f"Il profilo AI «{profile.name}» non supporta la capacità Chat richiesta dal giudice"
            )
    if body.objective not in JUDGED:
        return None
    if judge_generator is not None and body.judge_provider_id is None and body.judge_model is None:
        cfg = getattr(judge_generator, "config", None)
        return {
            "provider_id": getattr(cfg, "provider_id", None),
            "model": getattr(cfg, "model", None),
        }
    profile = resolve_provider_profile(store, role="generation", provider_id=body.judge_provider_id)
    if not profile.capabilities.chat:
        raise ValueError(
            f"Il profilo AI «{profile.name}» non supporta la capacità Chat richiesta dal giudice"
        )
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


def plan(body, store, embedding_config, task_generator=None, *, counter=None, judge_generator=None):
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
            "Servono domande dev; per metriche retrieval occorrono domande rispondibili con evidenze annotate"
        )
    if body.objective == "answer_correctness" and any(
        not q.expected_answer and q.answerable for q in [*dev, *test]
    ):
        raise ValueError("La correttezza richiede una risposta di riferimento per ogni domanda rispondibile")
    candidates = variants(body, base, store)
    calls, details = 0, []
    for candidate in candidates:
        estimate = None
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
                )
                if not estimate["can_run"]:
                    candidate["error"] = "; ".join(estimate["warnings"])
                calls += (estimate["max_api_calls_estimate"] + int(body.objective in JUDGED)) * len(dev)
                contextual_calls, ctx_error = _estimate_candidate_contextual_calls(
                    candidate, base, store, task_generator, counter
                )
                calls += contextual_calls
                if ctx_error and not candidate.get("error"):
                    candidate["error"] = ctx_error
            except ValueError as error:
                candidate["error"] = str(error)
        details.append(
            {
                "id": candidate["id"],
                "changes": candidate["changes"],
                "error": candidate.get("error"),
                "max_calls_per_question": estimate["max_api_calls_estimate"] + int(body.objective in JUDGED)
                if estimate
                else None,
                "contextual_calls": contextual_calls,
                "prepares_chunking": bool(candidate["chunking"]),
            }
        )
    if body.validate_test and test:
        calls += max((d["max_calls_per_question"] or 0 for d in details), default=0) * len(test) * 2
    runs = len(candidates) * len(dev) + (2 * len(test) if body.validate_test else 0)
    if runs > body.max_runs:
        raise ValueError(f"Sono previste fino a {runs} run: aumenta il limite o riduci griglia e dataset")
    warnings = []
    if len(dev) < 10:
        warnings.append("Poche domande dev: il risultato può dipendere molto dagli esempi scelti.")
    if not test:
        warnings.append("Nessuna domanda test separata: la raccomandazione è misurata solo sul dataset dev.")
    if any(d["prepares_chunking"] for d in details):
        warnings.append(
            "Le nuove versioni di chunking sono preparate senza attivarle. Ricerca densa e "
            "GraphRAG richiedono i relativi indici già pronti."
        )
    if calls > body.max_api_calls:
        warnings.append(
            "Il limite di richieste può fermare la ricerca prima di provare tutte le combinazioni."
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
    complete = len(valid) == expected
    costs = [r.get("cost_usd") for r in rows]
    return {
        "complete": complete,
        "scored_questions": len(valid),
        "expected_questions": expected,
        "score": statistics.mean(r["score"] for r in valid) if complete else None,
        "mean_ms": statistics.mean(r["duration_ms"] for r in rows) if rows else None,
        "cost_usd": sum(costs) if all(c is not None for c in costs) else None,
        "objective": objective,
    }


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
    )
    original_active = store.load_index().id
    report = {
        "name": body.name,
        "created_at": datetime.now(UTC).isoformat(),
        "status": "running",
        "request": body.model_dump(mode="json"),
        "plan": overview,
        "judge": overview.get("judge"),
        "variants": [],
        "best": None,
        "holdout": [],
        "warnings": list(overview["warnings"]),
    }
    budget = RequestBudget(body.max_api_calls, body.max_estimated_tokens)
    budget_token = current_budget.set(budget)

    def trial(candidate, question, split):
        checkpoint()
        emit("trial_started", variant_id=candidate["id"], question_id=question.id, split=split)
        index = store.load_index(body.index_id)
        result = query(
            question.question,
            index,
            store,
            counter,
            RetrievalConfig(),
            graph=Graph.model_validate(candidate["graph"]),
            generate=body.objective in JUDGED,
            generator=generator,
            task_generator=task_generator,
            embedder=embedder,
            reranker=reranker,
            max_api_calls=body.per_query_calls,
            max_estimated_tokens=min(body.max_estimated_tokens, 500000),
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
            metrics.get(body.objective)
            if body.objective == "context_evidence_recall"
            else quality.get(body.objective)
        )
        judgment = None
        if body.objective in JUDGED and result["status"] == "completed":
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
                score = judgment["grades"][body.objective]["score"]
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
            row["error"] = "La metrica scelta non è valutabile per questa risposta"
        emit(
            "trial_finished",
            variant_id=candidate["id"],
            question_id=question.id,
            status=row["status"],
            score=score,
        )
        return row

    try:
        for candidate in candidates:
            checkpoint()
            record = {**copy.deepcopy(candidate), "rows": []}
            report["variants"].append(record)
            if candidate.get("error"):
                record["summary"] = aggregate([], body.objective, len(dev))
                update(report)
                continue
            try:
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
                for question in dev:
                    row = trial(candidate, question, "dev")
                    record["rows"].append(row)
                    record["summary"] = aggregate(record["rows"], body.objective, len(dev))
                    update(report)
                    checkpoint()
                    if row.get("error") and "Budget complessivo" in row["error"]:
                        raise ConfigurationError(row["error"])
            except ConfigurationError:
                raise
            except (ValueError, OSError) as error:
                record["error"] = str(error)
            record["summary"] = aggregate(record["rows"], body.objective, len(dev))
            update(report)
        ranked = [v for v in report["variants"] if v["summary"]["complete"]]
        ranked.sort(
            key=lambda v: (
                -v["summary"]["score"],
                v["summary"]["cost_usd"] if v["summary"]["cost_usd"] is not None else math.inf,
                v["id"] != "baseline",
                v["id"],
            )
        )
        for position, candidate in enumerate(ranked, 1):
            candidate["rank"] = position
        if ranked:
            winner = ranked[0]
            baseline = next((v for v in ranked if v["id"] == "baseline"), None)
            report["best"] = {
                "variant_id": winner["id"],
                "graph": winner["graph"],
                "changes": winner["changes"],
                "score": winner["summary"]["score"],
                "baseline_score": baseline["summary"]["score"] if baseline else None,
                "improvement": winner["summary"]["score"] - baseline["summary"]["score"]
                if baseline
                else None,
                "basis": "dev",
                "reason": (
                    "Migliore media sulla metrica scelta; a parità preferisce il costo noto minore e "
                    "la configurazione attuale."
                ),
            }
            if body.validate_test and test:
                for candidate in [
                    winner,
                    *([baseline] if baseline and baseline["id"] != winner["id"] else []),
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
                        if row.get("error") and "Budget complessivo" in row["error"]:
                            raise ConfigurationError(row["error"])
        report["status"] = "completed"
    except ExecutionCancelledError as error:
        report["status"] = "cancelled"
        report["error"] = str(error)
        report["best"] = None
    except ConfigurationError as error:
        report["status"] = "budget_exhausted" if "Budget" in str(error) else "failed"
        report["error"] = str(error)
        report["best"] = None
    except Exception as error:
        report.update(status="failed", error=str(error), best=None)
    finally:
        store.activate_index(original_active)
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
                    "error": "Il server è stato riavviato: le prove completate sono conservate.",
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
            )[0]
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
            raise HTTPException(404, "Esperimento non trovato")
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
            raise HTTPException(404, "Esperimento non presente in questo account")
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            raise HTTPException(404, "Esperimento corrotto o illeggibile") from None

    @app.post("/api/experiments")
    def start(body: SearchRequest):
        try:
            overview = plan(
                body,
                store,
                config(),
                task_generator,
                counter=get_counter(),
                judge_generator=judge_generator,
            )[0]
            if not overview["can_run"]:
                raise ValueError("Nessuna configurazione eseguibile nella griglia")
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        if locks.has_prefix("execution:") or not locks.try_acquire("experiment"):
            raise HTTPException(409, "Attendi il completamento dell’esecuzione in corso")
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
            raise HTTPException(409, "Esperimento già terminato o server riavviato")
        job["cancel"].set()
        return {"cancel_requested": True}

    @app.post("/api/experiments/{identifier}/recommendation")
    def recommendation(identifier: str, graph: Graph):
        report = detail(identifier)
        if report["status"] != "completed" or not report.get("best"):
            raise HTTPException(409, "Non è disponibile una raccomandazione completa")
        original = Graph.model_validate(report["request"]["graph"])
        if original.semantic_hash() != graph.semantic_hash():
            raise HTTPException(
                409,
                (
                    "Il grafo è cambiato dopo l’esperimento: esegui un nuovo confronto prima di "
                    "applicare la proposta"
                ),
            )
        best = Graph.model_validate(report["best"]["graph"])
        return best.model_copy(update={"layout": graph.layout}).model_dump(mode="json")
