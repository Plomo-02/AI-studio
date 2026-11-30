"""Prepare/run a dev-only counselor with native GLM low policy on every role."""

import argparse
import json
from pathlib import Path

from fastapi.testclient import TestClient

from raglab.advisor.models import LABELS, AdvisorModelPolicy, AdvisorRequest
from raglab.api import create_app
from raglab.models import digest
from raglab.runtime import settings
from raglab.storage import write_json
from scripts.experiments.evaluate_advisor import LiveProvider, prepare, wait
from scripts.experiments.run_diagnostic_campaign import config_from_account


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, default=Path(".cache/glm-counselor-novera-dev-1"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--budget-usd", type=float, required=True)
    parser.add_argument("--prior-reported-usd", type=float, default=0.181813546)
    parser.add_argument("--prior-unknown-reserves-usd", type=float, default=0.04870625)
    parser.add_argument("--campaign-limit-usd", type=float, default=0.50)
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    prior_reported = args.prior_reported_usd
    prior_reserves = args.prior_unknown_reserves_usd
    campaign_limit = args.campaign_limit_usd
    if (
        args.budget_usd <= 0
        or min(prior_reported, prior_reserves) < 0
        or campaign_limit <= 0
        or prior_reported + prior_reserves + args.budget_usd > campaign_limit
    ):
        parser.error("La prova deve rientrare nel tetto complessivo autorizzato")
    store, counter, index, _ = prepare(args.workspace, dev_only=True)
    controls = json.loads(Path("data/advisor-design-controls-v1/controls.json").read_text())
    brief = next(c["brief"] for c in controls["cases"] if c["id"] == "simple-positive")
    policy = AdvisorModelPolicy()
    body = AdvisorRequest(
        name="Counselor Novera dev — tutti GLM low",
        mode="design",
        index_id=index.id,
        goal="\n".join([brief["goal"], *brief["requirements"]]),
        constraints=brief["constraints"],
        models={role: policy.model for role in LABELS},
        model_policy=policy,
        dataset_id=None,
        evaluate=False,
        prepare_resources=False,
        max_api_calls=300,
        max_estimated_tokens=10000000,
        max_tool_calls=100,
        max_rounds=2,
        discussion_rounds=2,
    )
    paths = [
        "src/raglab/advisor/runtime.py",
        "src/raglab/advisor/workflow.py",
        "src/raglab/advisor/design.py",
        "src/raglab/advisor/models.py",
        "src/raglab/advisor/tools.py",
        "src/raglab/advisor/api.py",
        "src/raglab/generation.py",
        "scripts/experiments/evaluate_advisor.py",
        "scripts/experiments/run_glm_counselor.py",
    ]
    protocol = {
        "scope": "New full theoretical counselor run; dev only; no RAG answer benchmark or holdout",
        "request": body.model_dump(mode="json"),
        "controls_hash": controls["cases_hash"],
        "max_cost_usd": args.budget_usd,
        "proposed_campaign_total_cost_usd": campaign_limit,
        "prior_reported_cost_usd": prior_reported,
        "prior_unknown_cost_reserves_usd": prior_reserves,
        "input_usd_per_million": 0.15,
        "output_usd_per_million": 0.50,
        "limits": "USD guard; no separate campaign token quota; API technical bounds 300 calls/10M estimates",
        "source_hashes": {path: digest(Path(path).read_text()) for path in paths},
    }
    args.output.mkdir(parents=True, exist_ok=True)
    path = args.output / "protocol.json"
    if path.exists() and json.loads(path.read_text()) != protocol:
        raise ValueError("Protocollo cambiato: usa un nuovo output")
    write_json(path, protocol)
    if not args.live:
        print(
            json.dumps(
                {"status": "prepared_not_executed", "new_model_calls": 0, "protocol_hash": digest(protocol)}
            )
        )
        return
    if (args.output / "provider-calls.json").exists():
        raise ValueError("Tentativo gia avviato: non azzerare costi e richieste")
    config = config_from_account(Path(".cache/macos-advisor-audit"), "mac-qa-novera").model_copy(
        update=policy.model_dump()
    )
    questions = json.loads(Path("data/synthetic-advisor-v1/golden.json").read_text())["questions"]
    provider = LiveProvider(
        config,
        [q["question"] for q in questions if q["split"] == "test"],
        args.output / "provider-calls.json",
        max_calls=300,
        max_cost=args.budget_usd,
        max_tokens=None,
        advisor_output_limits={role: policy.max_output_tokens for role in LABELS},
        input_usd_per_million=0.15,
        output_usd_per_million=0.50,
        transport_max_total_tokens=policy.max_total_tokens,
    )
    token = settings.set(
        {"OPENROUTER_API_KEY": config.api_key.get_secret_value(), "RAG_LLM_MODEL": config.model}
    )
    try:
        client = TestClient(create_app(store.root, counter=counter, task_generator=provider))
        response = client.post("/api/advisor/jobs", json=body.model_dump(mode="json"))
        response.raise_for_status()
        identifier = response.json()["id"]
        write_json(args.output / "job.json", {"id": identifier})
        result = wait(client, identifier, timeout=3600)
        exported = client.get(f"/api/advisor/jobs/{identifier}/export")
        exported.raise_for_status()
        write_json(args.output / "result.json", exported.json())
        summary = {
            "status": result["status"],
            "provider_calls": len(provider.calls),
            "known_cost_subtotal_usd": sum(c.get("cost") or 0 for c in provider.calls),
            "unknown_cost_calls": sum(c.get("cost") is None for c in provider.calls),
            "verdict": result["report"].get("design_review", {}).get("verdict"),
            "error": result["report"].get("error"),
            "holdout_leaks": provider.leaks,
        }
        write_json(args.output / "summary.json", summary)
        print(json.dumps(summary, ensure_ascii=False))
    finally:
        settings.reset(token)
        try:
            from raglab.observability import flush

            flush()
        except Exception as error:
            print(f"Trace locale non esportata: {type(error).__name__}")


if __name__ == "__main__":
    main()
