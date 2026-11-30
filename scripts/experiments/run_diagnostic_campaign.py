"""Frozen dev-only diagnostic campaign with one shared OpenRouter budget."""

import argparse
import hashlib
import json
import os
from pathlib import Path

from fastapi.testclient import TestClient

from raglab.accounts import Accounts, UserSettings
from raglab.api import create_app
from raglab.generation import LLMConfig
from raglab.graph_studio import template_graph
from raglab.graphs import default_graphs
from raglab.knowledge.building import build_knowledge
from raglab.knowledge.models import BuildConfig
from raglab.models import RetrievalConfig
from raglab.observability import flush, traced
from raglab.runtime import settings
from raglab.storage import write_json
from scripts.experiments.evaluate_advisor import LiveProvider, measure, prepare, scenario, wait
from scripts.experiments.prepare_multihop_sample import prepare as prepare_multihop


def config_from_account(root, username):
    accounts = Accounts(root)
    with accounts.db() as database:
        row = database.execute("SELECT id FROM users WHERE username=?", (username.casefold(),)).fetchone()
    if row is None:
        raise ValueError("Account locale non trovato")
    user = accounts.user(row[0])
    token = settings.set(UserSettings.model_validate(user["settings"]).runtime(accounts.key(user)))
    try:
        config = LLMConfig.from_env()
    finally:
        settings.reset(token)
    return config.model_copy(
        update={
            "model": "qwen/qwen3.7-flash",
            "reasoning_enabled": False,
            "timeout_seconds": 120,
            "max_total_tokens": 180000,
        }
    )


def api(store, counter, provider):
    app = create_app(
        store.root, counter=counter, generator=provider, task_generator=provider, judge_generator=provider
    )
    return app, TestClient(app)


def balanced(questions, count=4):
    result, categories = [], set()
    for item in questions:
        if item["category"] not in categories:
            result.append(item)
            categories.add(item["category"])
        if len(result) == count:
            break
    return result


@traced("campagna-dev", fields=("protocol",))
def run(root, output, provider, protocol):
    store, counter, index, dataset = prepare(root / "novera", dev_only=True)
    app, client = api(store, counter, provider)
    base = default_graphs(index.chunk_config, RetrievalConfig(top_k=5, context_tokens=1800))[1]
    strong = default_graphs(index.chunk_config, RetrievalConfig(top_k=10, context_tokens=2400))[1]
    oracle = json.loads(Path("data/synthetic-advisor-v1/oracle.json").read_text())
    for name, graph in (("baseline", base), ("bm25-strong", strong)):
        write_json(
            output / "novera-controls" / (name + ".json"),
            measure(client, index, store, graph.model_dump(mode="json"), dataset["questions"], oracle),
        )
    job_id = hashlib.sha256(index.id.encode()).hexdigest()[:32]
    store.save_knowledge_job(
        {
            "job_id": job_id,
            "status": "pending",
            "phase": "pending",
            "created_at": "diagnostic",
            "ledger": {"calls": []},
        }
    )
    knowledge, _ = build_knowledge(
        index,
        BuildConfig(method="cooccurrence", term_mode="capitalized", summary_mode="extractive"),
        store,
        job_id=job_id,
        activate=False,
        max_calls=1,
        max_tokens=10000,
    )
    graph = template_graph(index.chunk_config, "graphrag")
    graph = graph.model_copy(
        update={
            "nodes": tuple(
                node.model_copy(
                    update={
                        "parameters": {
                            **node.parameters,
                            "knowledge_graph_id": knowledge.id,
                            "mode": "graph",
                            "search_mode": "hybrid",
                            "chunk_mode": "bm25",
                            "chunk_scope": "index",
                            "top_k": 10,
                        }
                    }
                )
                if node.type == "graph_retrieve"
                else node
                for node in graph.nodes
            )
        }
    )
    graph.validate_graph()
    write_json(
        output / "novera-controls" / "graphrag-valid.json",
        measure(client, index, store, graph.model_dump(mode="json"), dataset["questions"], oracle),
    )
    results = []
    for name in ("create", "improve", "memory"):
        print(json.dumps({"scenario_started": name}), flush=True)
        try:
            result = scenario(
                name,
                client,
                app,
                index,
                dataset,
                provider,
                output / "novera",
                store,
                evaluation_split="dev",
                answer_limit=6,
            )
        except Exception as error:
            result = {"scenario": name, "status": "failed", "error": str(error)}
        write_json(output / "novera" / name / "campaign-result.json", result)
        results.append(
            {
                "scenario": name,
                "status": result.get("status"),
                "error": result.get("error"),
                "selected": result.get("selected"),
                "build_error": result.get("build_error"),
            }
        )
    mstore, mcounter, mindex, mdataset, manifest = prepare_multihop(root / "multihop")
    mapp, mclient = api(mstore, mcounter, provider)
    moracle = {q["id"]: {"required_groups": [[q["expected_answer"]]]} for q in mdataset["questions"]}
    multibase = default_graphs(mindex.chunk_config, RetrievalConfig(top_k=5, context_tokens=2400))[1]
    multistrong = default_graphs(mindex.chunk_config, RetrievalConfig(top_k=10, context_tokens=2400))[1]
    for name, graph in (("baseline", multibase), ("bm25-strong", multistrong)):
        write_json(
            output / "multihop" / (name + "-retrieval.json"),
            measure(
                mclient,
                mindex,
                mstore,
                graph.model_dump(mode="json"),
                mdataset["questions"],
                moracle,
            ),
        )
    body = {
        "name": "MultiHop-RAG dev locale",
        "index_id": mindex.id,
        "dataset_id": mdataset["id"],
        "graph": multibase.model_dump(mode="json"),
        "mode": "improve",
        "goal": "Assistente su notizie in inglese: risposte citate, confronti fra articoli e date, "
        "astensione quando mancano le prove. Migliora il recupero senza presumere che servano agenti.",
        "constraints": "Usa qwen/qwen3.7-flash via OpenRouter. Solo BM25 o multi-query con BM25; "
        "nessun embedding, reranker, costruzione GraphRAG o tool esterno. "
        "Confronta una configurazione BM25 ben configurata con una alternativa eseguibile.",
        "evaluate": True,
        "prepare_resources": False,
        "objective": "context_evidence_recall",
        "max_dev_questions": 8,
        "max_candidates": 2,
        "max_rounds": 1,
        "discussion_rounds": 0,
        "max_api_calls": 60,
        "max_query_calls": 20,
        "max_estimated_tokens": 1800000,
    }
    response = mclient.post("/api/advisor/jobs", json=body)
    response.raise_for_status()
    job = wait(mclient, response.json()["id"])
    write_json(
        output / "multihop" / "consultation.json", mclient.get(f"/api/advisor/jobs/{job['id']}/export").json()
    )
    write_json(output / "multihop" / "manifest.json", manifest)
    rows = []
    if job["report"].get("ready"):
        selected = job["report"]["selected_id"]
        mclient.post(
            f"/api/advisor/jobs/{job['id']}/build", json={"candidate_id": selected}
        ).raise_for_status()
        job = wait(mclient, job["id"])
        built = job["report"].get("built", {}).get(selected)
        if built:
            sample = balanced(mdataset["questions"])
            for name, graph in (
                ("baseline", multibase.model_dump(mode="json")),
                ("selected", built["graph"]),
            ):
                measured = measure(mclient, mindex, mstore, graph, sample, moracle, provider)
                write_json(output / "multihop" / (name + "-answers.json"), measured)
                rows.append({"configuration": name, **measured["summary"]})
    results.append(
        {
            "scenario": "multihop",
            "status": job["status"],
            "error": job["report"].get("error"),
            "answers": rows,
        }
    )
    summary = {
        "protocol": protocol,
        "results": results,
        "provider_calls": len(provider.calls),
        "reported_cost_usd": sum(row["cost"] for row in provider.calls)
        if all(row.get("cost") is not None for row in provider.calls)
        else None,
        "known_cost_subtotal_usd": sum(row.get("cost") or 0 for row in provider.calls),
        "unknown_cost_calls": sum(row.get("cost") is None for row in provider.calls),
        "estimated_tokens_reserved": provider.tokens,
        "holdout_executed": False,
    }
    write_json(output / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--account-root", type=Path, required=True)
    parser.add_argument("--account", required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--budget-usd", type=float, required=True)
    parser.add_argument("--previous-ledger", type=Path)
    args = parser.parse_args()
    if not 0 < args.budget_usd <= 1:
        parser.error("Questa campagna richiede un budget esplicito fino a 1 USD")
    args.output.mkdir(parents=True, exist_ok=False)
    os.environ["RAG_TRACE_ENV_FILE"] = str(Path(".cache/langfuse/sdk.env").resolve())
    config = config_from_account(args.account_root, args.account)
    protocol = {
        "version": 1,
        "scope": "dev-only exploratory diagnostics",
        "model": config.model,
        "max_calls": 300,
        "max_estimated_tokens": 6000000,
        "budget_usd": args.budget_usd,
        "selection": "Freeze category-balanced samples before model calls; no holdout execution",
        "novera": "32 dev, original synthetic corpus; controls BM25 and co-occurrence GraphRAG",
        "multihop": "609 original articles, 24 dev, six/category; shared corpus; local split",
        "limitations": "Single replica; same-family judge; no claims on unseen test or semantic KG",
    }
    protocol["sha256"] = hashlib.sha256(json.dumps(protocol, sort_keys=True).encode()).hexdigest()
    write_json(args.output / "protocol.json", protocol)
    if args.previous_ledger:
        previous = json.loads(args.previous_ledger.read_text())
        for row in previous.get("calls", []):
            if row.get("payload_file"):
                row["payload_file"] = os.path.relpath(
                    args.previous_ledger.parent / row["payload_file"], args.output
                )
        write_json(args.output / "provider-calls.json", previous)
    provider = LiveProvider(
        config,
        [],
        args.output / "provider-calls.json",
        max_calls=300,
        max_cost=args.budget_usd,
        max_tokens=6000000,
    )
    token = settings.set(
        {
            "OPENROUTER_API_KEY": config.api_key.get_secret_value(),
            "RAG_LLM_MODEL": config.model,
            "RAG_LLM_REASONING_ENABLED": "false",
        }
    )
    try:
        run(args.workspace, args.output, provider, protocol)
    finally:
        settings.reset(token)
        flush()


if __name__ == "__main__":
    main()
