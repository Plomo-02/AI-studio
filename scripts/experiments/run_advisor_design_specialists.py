"""One dev-only Novera counselor run; --live requires an explicit authorized remaining budget."""

import argparse
import json
from pathlib import Path

from fastapi.testclient import TestClient

from raglab.advisor.design import DesignReview, PipelineDesign
from raglab.advisor.models import AdvisorRequest, ExpertReport, GoalSpec
from raglab.advisor.runtime import contract_schema
from raglab.api import create_app
from raglab.models import digest
from raglab.observability import flush
from raglab.runtime import settings
from raglab.storage import write_json
from scripts.experiments.evaluate_advisor import LiveProvider, prepare, wait
from scripts.experiments.run_diagnostic_campaign import config_from_account


def protocol_for(index_id, max_calls, max_rounds=1, discussion_rounds=1, attempt_budget=None):
    controls = json.loads(Path("data/advisor-design-controls-v1/controls.json").read_text())
    brief = next(case["brief"] for case in controls["cases"] if case["id"] == "simple-positive")
    body = AdvisorRequest(
        name="Consulenza specialisti Novera dev",
        mode="design",
        index_id=index_id,
        goal="\n".join([brief["goal"], *brief["requirements"]]),
        constraints=brief["constraints"],
        models={
            role: "qwen/qwen3.7-flash"
            for role in [
                "analyst",
                "documents",
                "chunking",
                "graph_rag",
                "classic_rag",
                "query",
                "context",
                "prompt",
                "rag_supervisor",
                "architecture",
                "critic",
            ]
        },
        dataset_id=None,
        evaluate=False,
        prepare_resources=False,
        max_api_calls=max_calls,
        max_estimated_tokens=10000000,
        max_tool_calls=20,
        max_rounds=max_rounds,
        discussion_rounds=discussion_rounds,
    ).model_dump(mode="json")
    protocol = {
        "schema_version": 2,
        "scope": "One Novera dev theoretical design with specialists; no query execution or holdout",
        "request": body,
        "controls_hash": controls["cases_hash"],
        "contracts": {
            model.__name__: digest(contract_schema(model))
            for model in [GoalSpec, ExpertReport, PipelineDesign, DesignReview]
        },
        "runtime_hash": digest(Path("src/raglab/advisor/runtime.py").read_text()),
        "source_hashes": {
            path: digest(Path(path).read_text())
            for path in [
                "src/raglab/advisor/workflow.py",
                "src/raglab/advisor/design.py",
                "src/raglab/generation.py",
                "scripts/experiments/evaluate_advisor.py",
                "src/raglab/advisor/tools.py",
                "src/raglab/advisor/specifications.py",
                "src/raglab/advisor/compiler.py",
                "src/raglab/advisor/models.py",
            ]
        },
        "model": "qwen/qwen3.7-flash",
        "nominal_calls": "roughly 15-25, depending on tools and discussion",
        "max_calls": max_calls,
        "max_estimated_tokens": 10000000,
        "maximum_budget_usd": 0.12,
        "attempt_budget_usd": attempt_budget,
        "conservative_usd_per_million_tokens": None,
        "budget_control": (
            f"USD only; {max_calls} requests in this attempt. "
            "Backend technical ceiling 10M estimated tokens."
        ),
        "pricing_source": "https://openrouter.ai/qwen/qwen3.7-flash",
        "pricing_checked": "2026-11-10",
        "limits": "No empirical quality claims from one proposal. "
        "Authored expected project is not sent to the model.",
    }
    protocol["sha256"] = digest(protocol)
    return protocol


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path(".cache/advisor-design-specialists-v1"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--budget-usd", type=float)
    parser.add_argument("--max-calls", type=int, default=50)
    parser.add_argument("--max-rounds", type=int, choices=[1, 2, 3], default=1)
    parser.add_argument("--discussion-rounds", type=int, choices=[0, 1, 2], default=1)
    parser.add_argument("--account-root", type=Path, default=Path(".cache/macos-advisor-audit"))
    parser.add_argument("--account", default="mac-qa-novera")
    args = parser.parse_args()
    if args.live and (args.budget_usd is None or not 0 < args.budget_usd <= 0.12):
        parser.error("--live richiede un budget esplicito positivo, massimo 0.12 USD")
    if not 8 <= args.max_calls <= 50:
        parser.error("--max-calls deve essere tra 8 e 50")
    store, counter, index, _ = prepare(args.workspace, dev_only=True)
    protocol = protocol_for(
        index.id, args.max_calls, args.max_rounds, args.discussion_rounds, args.budget_usd
    )
    args.output.mkdir(parents=True, exist_ok=True)
    path = args.output / "pilot-protocol.json"
    if path.exists():
        if json.loads(path.read_text()) != protocol:
            raise ValueError("Protocollo modificato: preparare un nuovo pilota")
    else:
        write_json(path, protocol)
    if not args.live:
        print(
            json.dumps(
                {
                    "status": "prepared_not_executed",
                    "protocol_sha256": protocol["sha256"],
                    "maximum_budget_usd": 0.12,
                    "new_model_calls": 0,
                }
            )
        )
        return
    if (args.output / "pilot-result.json").exists() or (args.output / "pilot-provider-calls.json").exists():
        raise ValueError("Tentativo gia presente: non azzerare il ledger per ripetere il pilota")
    config = config_from_account(args.account_root, args.account)
    questions = json.loads(Path("data/synthetic-advisor-v1/golden.json").read_text())["questions"]
    holdout = [q["question"] for q in questions if q["split"] == "test"]
    provider = LiveProvider(
        config,
        holdout,
        args.output / "pilot-provider-calls.json",
        max_calls=args.max_calls,
        max_cost=args.budget_usd,
        max_tokens=None,
        advisor_output_limits={"graph_rag": 6144},
    )
    token = settings.set(
        {
            "OPENROUTER_API_KEY": config.api_key.get_secret_value(),
            "RAG_LLM_MODEL": config.model,
            "RAG_LLM_REASONING_ENABLED": "false",
        }
    )
    try:
        client = TestClient(create_app(store.root, counter=counter, task_generator=provider))
        response = client.post("/api/advisor/jobs", json=protocol["request"])
        response.raise_for_status()
        job = wait(client, response.json()["id"])
        exported = client.get(f"/api/advisor/jobs/{job['id']}/export").json()
        write_json(args.output / "pilot-result.json", exported)
        known = sum(call.get("cost") or 0 for call in provider.calls)
        unknown = sum(call.get("cost") is None for call in provider.calls)
        write_json(
            args.output / "pilot-summary.json",
            {
                "status": job["status"],
                "provider_calls": len(provider.calls),
                "known_cost_subtotal_usd": known,
                "unknown_cost_calls": unknown,
                "reported_cost_usd": known if not unknown else None,
                "holdout_executed": False,
            },
        )
        print(
            json.dumps(
                {
                    "status": job["status"],
                    "provider_calls": len(provider.calls),
                    "known_cost_subtotal_usd": known,
                    "unknown_cost_calls": unknown,
                }
            )
        )
    finally:
        settings.reset(token)
        flush()


if __name__ == "__main__":
    main()
