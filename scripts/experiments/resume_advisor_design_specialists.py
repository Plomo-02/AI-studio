"""Resume the frozen attempt-5 checkpoint with its existing spend and call ledger."""

import argparse
import json
import shutil
from pathlib import Path

from fastapi.testclient import TestClient

from raglab.api import create_app
from raglab.models import digest
from raglab.observability import flush
from raglab.runtime import settings
from raglab.service import load_counter
from raglab.storage import Store, write_json
from scripts.experiments.evaluate_advisor import LiveProvider, wait
from scripts.experiments.run_diagnostic_campaign import config_from_account


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--retry-unattempted", action="store_true")
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--updated-contract", action="store_true")
    parser.add_argument("--recheck-review", action="store_true")
    args = parser.parse_args()
    original = json.loads((args.source / "pilot-protocol.json").read_text())
    checkpoint = args.checkpoint or args.source
    job = json.loads((checkpoint / "pilot-result.json").read_text())
    ledger = json.loads((checkpoint / "pilot-provider-calls.json").read_text())
    previous_calls = len(ledger["calls"])
    if job["status"] not in {"budget_limited", "failed"} or not 21 <= previous_calls < 51:
        raise ValueError("Checkpoint fuori dalla campagna autorizzata")
    source_hashes = {}
    for path, expected in {
        "src/raglab/advisor/runtime.py": original["runtime_hash"],
        **original["source_hashes"],
    }.items():
        source_hashes[path] = digest(Path(path).read_text())
        if source_hashes[path] != expected and not args.updated_contract:
            raise ValueError(f"Sorgente modificato dopo il congelamento: {path}")
    protocol = {
        "source_protocol_sha256": original["sha256"],
        "job_id": job["id"],
        "previous_calls": previous_calls,
        "additional_calls_authorized": 51 - previous_calls,
        "max_attempt_calls": 51,
        "max_attempt_cost_usd_including_previous_calls": 0.10765,
        "campaign_total_call_limit": 80,
        "campaign_total_usd_limit": 0.12,
        "holdout_executed": False,
        "retry_unattempted_budget_stop": args.retry_unattempted,
        "updated_contract": args.updated_contract,
        "source_hashes": source_hashes,
        "checkpoint": str(checkpoint),
        "recheck_review": args.recheck_review,
    }
    args.output.mkdir(parents=True, exist_ok=True)
    target = args.output / "resume-protocol.json"
    if target.exists() and json.loads(target.read_text()) != protocol:
        raise ValueError("Protocollo di ripresa modificato")
    write_json(target, protocol)
    if not args.live:
        print(json.dumps({"status": "prepared_not_executed", "new_calls": 0, **protocol}))
        return
    if (args.output / "pilot-provider-calls.json").exists():
        raise ValueError("Ledger di ripresa gia presente: non azzerare richieste e costi")
    config = config_from_account(Path(".cache/macos-advisor-audit"), "mac-qa-novera")
    shutil.copytree(checkpoint / "provider-payloads", args.output / "provider-payloads")
    write_json(args.output / "pilot-provider-calls.json", ledger)
    questions = json.loads(Path("data/synthetic-advisor-v1/golden.json").read_text())["questions"]
    provider = LiveProvider(
        config,
        [q["question"] for q in questions if q["split"] == "test"],
        args.output / "pilot-provider-calls.json",
        max_calls=51,
        max_cost=0.10765,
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
        client = TestClient(
            create_app(
                Store(args.workspace).root,
                counter=load_counter(Path(".cache/e5-tokenizer")),
                task_generator=provider,
            )
        )
        current = client.get(f"/api/advisor/jobs/{job['id']}")
        current.raise_for_status()
        if current.json()["budget"]["calls"] != previous_calls:
            raise ValueError("Il checkpoint non coincide con il ledger autorizzato")
        if args.recheck_review:
            from langgraph.checkpoint.sqlite import SqliteSaver

            from raglab.advisor.workflow import build

            manager = client.app.state.advisor
            context = manager.context(job["id"])
            if current.json()["status"] != "failed" or not current.json()["report"].get("pipeline_design"):
                raise ValueError("La verifica richiede un progetto esistente e un job fermo")
            with SqliteSaver.from_conn_string(str(manager.checkpoint_path)) as saver:
                graph = build(context).compile(checkpointer=saver)
                run_config = {"configurable": {"thread_id": job["id"]}}
                before = graph.get_state(run_config)
                write_json(
                    args.output / "checkpoint-before-recheck.json",
                    {
                        "values": before.values,
                        "next": before.next,
                    },
                )
                graph.update_state(
                    run_config, {"phase": "design_review", "repair_queue": []}, as_node="design"
                )
            manager.repo.event(job["id"], "diagnostic_review_recheck", source_protocol=original["sha256"])
        if args.retry_unattempted:
            if (
                any(c["role"] == "architecture" for c in provider.calls)
                or current.json()["report"].get("error")
                != "Operazione con esito incerto: verifica il registro prima di ripeterla"
            ):
                raise ValueError("Impossibile provare che la chiamata non sia stata tentata")
            with client.app.state.advisor.repo.db() as db:
                pending = db.execute(
                    "SELECT COUNT(*) FROM operations WHERE job_id=? AND status!='completed'", (job["id"],)
                ).fetchone()[0]
            if pending != 1:
                raise ValueError("Attesa una sola operazione sospesa prima dell'invio")
        response = client.post(
            f"/api/advisor/jobs/{job['id']}/resume",
            json={"max_api_calls": 51, "retry_uncertain": args.retry_unattempted},
        )
        response.raise_for_status()
        result = wait(client, job["id"])
        exported = client.get(f"/api/advisor/jobs/{job['id']}/export")
        exported.raise_for_status()
        write_json(args.output / "pilot-result.json", exported.json())
        previous_cost = sum(c.get("cost") or 0 for c in ledger["calls"])
        cost = sum(c.get("cost") or 0 for c in provider.calls)
        summary = {
            "status": result["status"],
            "provider_calls_including_previous": len(provider.calls),
            "new_provider_calls": len(provider.calls) - previous_calls,
            "known_cost_subtotal_usd_including_previous": cost,
            "new_known_cost_usd": cost - previous_cost,
            "unknown_cost_calls": sum(c.get("cost") is None for c in provider.calls),
            "holdout_executed": False,
        }
        write_json(args.output / "pilot-summary.json", summary)
        print(json.dumps(summary))
    finally:
        settings.reset(token)
        flush()


if __name__ == "__main__":
    main()
