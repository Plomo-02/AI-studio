"""Frozen, dev-only live diagnostics after protocol fixes. No product edits or implicit spend."""

import argparse
import hashlib
import json
import os
from pathlib import Path

from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.embeddings import EmbeddingConfig
from raglab.generation import ConfigurationError
from raglab.graph_studio import template_graph
from raglab.graphs import default_graphs
from raglab.knowledge.building import build_knowledge
from raglab.knowledge.models import BuildConfig
from raglab.models import RetrievalConfig
from raglab.observability import client as trace_client
from raglab.observability import flush, traced
from raglab.runtime import settings
from raglab.storage import write_json
from scripts.experiments import evaluate_advisor as evaluation
from scripts.experiments.run_advisor_design_pilot import protocol_for
from scripts.experiments.run_diagnostic_campaign import config_from_account


class RefusingAuxiliary:
    """Prevent unmetered embedding, reranking or multimodal inference in this campaign."""

    config = EmbeddingConfig()

    def refused(self, *args, **kwargs):
        raise ConfigurationError("Inferenza ausiliaria fuori protocollo: nessuna richiesta inviata")

    embed = rerank = parse = refused


def collect_errors(output):
    rows, summaries = [], []
    for path in sorted(output.glob("*/consultation.json")) + sorted(
        output.glob("novera/*/consultation.json")
    ):
        job = json.loads(path.read_text())
        messages, delivered, phases = {}, set(), {}
        for event in job["events"]:
            role = event.get("role")
            if role and event.get("phase"):
                phases[role] = event["phase"]
            if event["kind"] == "agent_message":
                messages[event["id"]] = event
            if event["kind"] == "agent_messages_delivered":
                delivered.update(event["message_ids"])
            if event["kind"] in {"agent_output_rejected", "tool_rejected", "agent_call_failed"}:
                rows.append(
                    {
                        "case": str(path.parent.relative_to(output)),
                        "job_id": job["id"],
                        "source": str(path.relative_to(output)) + "#/events",
                        "sequence": event["sequence"],
                        "kind": event["kind"],
                        "role": role,
                        "phase": event.get("phase") or phases.get(role),
                        "phase_inferred_from_preceding_role_event": not bool(event.get("phase")),
                        "tool": event.get("tool"),
                        "error": event.get("error"),
                        "finish_reason": event.get("finish_reason"),
                        "triage": "requires_review; a rejection may be recovered within the same invocation",
                    }
                )
        report = job.get("report", {})
        summaries.append(
            {
                "case": str(path.parent.relative_to(output)),
                "job_id": job["id"],
                "status": job["status"],
                "ready": report.get("ready"),
                "last_error": report.get("error"),
                "design_verdict": report.get("design_review", {}).get("verdict"),
                "critic_accepted": report.get("critic", {}).get("accepted"),
                "verifier_accepted": report.get("verifier", {}).get("accepted"),
                "published_messages": len(messages),
                "delivered_distinct_messages": len(set(messages) & delivered),
                "not_observed_delivered": [
                    {"id": m["id"], "from": m["from"], "to": m["to"], "kind": m["message_type"]}
                    for identifier, m in messages.items()
                    if identifier not in delivered
                ],
            }
        )
    return {
        "schema_version": 1,
        "rejections": rows,
        "jobs": summaries,
        "note": (
            "Direct inbox delivery is not semantic resolution. Review claims need separate manual analysis."
        ),
    }


@traced("rivalutazione-protocollo-consulente", fields=("protocol",))
def run(args, protocol, provider):
    store, counter, index, dataset = evaluation.prepare(args.workspace, dev_only=True)
    assert len(dataset["questions"]) == 32 and all(q["split"] == "dev" for q in dataset["questions"])
    auxiliary = RefusingAuxiliary()

    def guarded_app(*values, **options):
        options.update(embedder=auxiliary, reranker=auxiliary)
        options.setdefault("generator", provider)
        options.setdefault("task_generator", provider)
        options.setdefault("judge_generator", provider)
        app = create_app(*values, **options)
        app.state.advisor.providers["parser"] = auxiliary
        return app

    original_factory = evaluation.create_app
    evaluation.create_app = guarded_app
    try:
        observer = trace_client()
        trace_id = observer.get_current_trace_id() if observer else None
        base = default_graphs(index.chunk_config, RetrievalConfig(top_k=5, context_tokens=1800))[1]
        strong = default_graphs(index.chunk_config, RetrievalConfig(top_k=10, context_tokens=2400))[1]
        theory = protocol_for(index.id)["request"]
        oracle = json.loads(Path("data/synthetic-advisor-v1/oracle.json").read_text())
        sample, categories = [], set()
        for q in dataset["questions"]:
            if q["category"] not in categories:
                sample.append(q["id"])
                categories.add(q["category"])
            if len(sample) == 3:
                break
        write_json(
            args.output / "execution-manifest.json",
            {
                "protocol_sha256": protocol["sha256"],
                "index_id": index.id,
                "dataset_id": dataset["id"],
                "dev_questions": 32,
                "test_questions": 0,
                "answer_sample_ids": sample,
                "theory_request": theory,
                "trace_id": trace_id,
                "maximum_budget_usd": args.budget_usd,
                "harness_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                "baseline_hash": base.semantic_hash(),
                "strong_control_hash": strong.semantic_hash(),
            },
        )
        app = guarded_app(store.root, counter=counter)
        client = TestClient(app)
        results = []
        print(json.dumps({"scenario_started": "theoretical-simple", "trace_id": trace_id}), flush=True)
        response = client.post("/api/advisor/jobs", json=theory)
        response.raise_for_status()
        job = evaluation.wait(client, response.json()["id"])
        write_json(
            args.output / "theoretical-simple/consultation.json",
            client.get(f"/api/advisor/jobs/{job['id']}/export").json(),
        )
        results.append(
            {
                "scenario": "theoretical-simple",
                "status": job["status"],
                "error": job["report"].get("error"),
                "verdict": job["report"].get("design_review", {}).get("verdict"),
            }
        )
        for name, graph in [("baseline", base), ("bm25-strong", strong)]:
            write_json(
                args.output / "controls" / (name + ".json"),
                evaluation.measure(
                    client, index, store, graph.model_dump(mode="json"), dataset["questions"], oracle
                ),
            )
        knowledge_job = hashlib.sha256(index.id.encode()).hexdigest()[:32]
        store.save_knowledge_job(
            {
                "job_id": knowledge_job,
                "status": "pending",
                "phase": "pending",
                "created_at": "protocol-reevaluation",
                "ledger": {"calls": []},
            }
        )
        kg, _ = build_knowledge(
            index,
            BuildConfig(method="cooccurrence", term_mode="capitalized", summary_mode="extractive"),
            store,
            job_id=knowledge_job,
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
                                "knowledge_graph_id": kg.id,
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
            args.output / "controls/graphrag-valid.json",
            evaluation.measure(
                client, index, store, graph.model_dump(mode="json"), dataset["questions"], oracle
            ),
        )
        for name in ("create", "improve", "memory"):
            if provider.authentication_failed:
                results.append({"scenario": name, "status": "not_run_authentication_failed"})
                continue
            print(json.dumps({"scenario_started": name, "calls_so_far": len(provider.calls)}), flush=True)
            try:
                value = evaluation.scenario(
                    name,
                    client,
                    app,
                    index,
                    dataset,
                    provider,
                    args.output / "novera",
                    store,
                    evaluation_split="dev",
                    answer_limit=3,
                )
                results.append(
                    {
                        "scenario": name,
                        "status": value["status"],
                        "error": value.get("error"),
                        "selected": value.get("selected"),
                        "build_error": value.get("build_error"),
                        "measurement_scope": value.get("measurement_scope"),
                    }
                )
            except Exception as error:
                results.append({"scenario": name, "status": "harness_failed", "error": str(error)[:1500]})
            write_json(args.output / "partial-results.json", results)
        return {
            "results": results,
            "trace_id": trace_id,
            "active_index_preserved": store.load_index().id == index.id,
        }
    finally:
        evaluation.create_app = original_factory
        write_json(args.output / "error-register.json", collect_errors(args.output))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--budget-usd", type=float, required=True)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--account-root", type=Path, default=Path(".cache/macos-advisor-audit"))
    parser.add_argument("--account", default="mac-qa-novera")
    args = parser.parse_args()
    protocol = json.loads((args.output / "protocol.json").read_text())
    assert 0 < args.budget_usd <= protocol["maximum_budget_usd"] == 0.30
    assert (
        protocol["max_estimated_tokens"] * protocol["conservative_usd_per_million_tokens"] / 1e6
        <= args.budget_usd
    )
    for name, expected in protocol["source_sha256"].items():
        assert hashlib.sha256(Path(name).read_bytes()).hexdigest() == expected, f"Code changed: {name}"
    assert protocol["max_calls"] == 160
    if not args.live:
        print(
            json.dumps(
                {
                    "status": "validated_not_executed",
                    "new_model_calls": 0,
                    "protocol_sha256": protocol["sha256"],
                }
            )
        )
        return
    if (args.output / "provider-calls.json").exists() or (args.output / "execution-manifest.json").exists():
        raise ValueError("Execution already exists; do not reset the budget or overwrite evidence")
    if args.workspace.exists():
        raise ValueError("Use a fresh isolated workspace")
    config = config_from_account(args.account_root, args.account)
    original = json.loads(Path("data/synthetic-advisor-v1/golden.json").read_text())
    holdout = [q["question"] for q in original["questions"] if q["split"] == "test"]
    provider = evaluation.LiveProvider(
        config,
        holdout,
        args.output / "provider-calls.json",
        max_calls=160,
        max_cost=args.budget_usd,
        max_tokens=2000000,
    )
    os.environ["RAG_TRACE_ENV_FILE"] = str(Path(".cache/langfuse/sdk.env").resolve())
    token = settings.set(
        {
            "OPENROUTER_API_KEY": config.api_key.get_secret_value(),
            "RAG_LLM_MODEL": config.model,
            "RAG_LLM_REASONING_ENABLED": "false",
        }
    )
    outcome = {}
    try:
        outcome = run(args, protocol, provider)
    except Exception as error:
        outcome = {"status": "campaign_failed", "error": str(error)[:1500]}
        raise
    finally:
        unknown = sum(call.get("cost") is None for call in provider.calls)
        known = sum(call.get("cost") or 0 for call in provider.calls)
        outcome.update(
            provider_calls=len(provider.calls),
            known_cost_subtotal_usd=known,
            unknown_cost_calls=unknown,
            reported_cost_usd=known if not unknown else None,
            estimated_tokens_reserved=provider.tokens,
            maximum_budget_usd=args.budget_usd,
            holdout_executed=False,
            holdout_leaks=provider.leaks,
        )
        write_json(args.output / "summary.json", outcome)
        print(json.dumps(outcome, ensure_ascii=False), flush=True)
        settings.reset(token)
        flush()


if __name__ == "__main__":
    main()
