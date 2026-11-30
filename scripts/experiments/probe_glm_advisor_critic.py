"""One controlled GLM critic probe against the recorded Qwen input; no full counselor run."""

import argparse
import json
import re
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from raglab.advisor.design import DesignReview
from raglab.advisor.models import AdvisorRequest
from raglab.api import create_app
from raglab.models import digest
from raglab.runtime import settings
from raglab.service import load_counter
from raglab.storage import Store, write_json
from scripts.experiments.evaluate_advisor import LiveProvider
from scripts.experiments.run_diagnostic_campaign import config_from_account


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--max-calls", type=int, default=4, choices=[1, 2, 3, 4])
    parser.add_argument("--budget-usd", type=float, default=0.08)
    parser.add_argument("--reasoning", action="store_true")
    parser.add_argument("--output-tokens", type=int, default=2500)
    parser.add_argument("--effort", choices=["low", "high", "max"])
    args = parser.parse_args()
    baseline = Path("documentazione/valutazioni/consulente-specialisti-2026-11-10/attempt-5/resume-4")
    calls = json.loads((baseline / "pilot-provider-calls.json").read_text())["calls"]
    first = calls[38]
    expected = json.loads((baseline / first["payload_file"]).read_text())
    frozen = json.loads((baseline / "checkpoint-before-recheck.json").read_text())["values"]
    protocol = {
        "model": "z-ai/glm-5.3-flash",
        "provider": "z-ai",
        "reasoning_enabled": args.reasoning,
        "reasoning_effort": args.effort,
        "max_output_tokens": args.output_tokens,
        "timeout_seconds": 300,
        "max_calls": args.max_calls,
        "max_cost_usd": args.budget_usd,
        "campaign_max_cost_usd": 0.12,
        "campaign_max_calls": 80,
        "input_usd_per_million": 0.15,
        "output_usd_per_million": 0.50,
        "baseline": str(baseline),
        "baseline_first_payload_hash": digest(expected),
        "scope": "Critic only, identical initial system/input; no pipeline, specialist loop or holdout",
        "source_hashes": {
            p: digest(Path(p).read_text())
            for p in [
                "src/raglab/advisor/runtime.py",
                "src/raglab/advisor/design.py",
                "src/raglab/advisor/tools.py",
                "src/raglab/generation.py",
                "scripts/experiments/evaluate_advisor.py",
                "scripts/experiments/probe_glm_advisor_critic.py",
            ]
        },
    }
    args.output.mkdir(parents=True, exist_ok=True)
    path = args.output / "protocol.json"
    if path.exists() and json.loads(path.read_text()) != protocol:
        raise ValueError("Protocollo cambiato: scegliere un altro output")
    write_json(path, protocol)
    if not args.live:
        print(
            json.dumps({"status": "prepared_not_executed", "new_calls": 0, "protocol_hash": digest(protocol)})
        )
        return
    if (args.output / "provider-calls.json").exists():
        raise ValueError("Prova gia avviata: non azzerare il ledger")
    config = config_from_account(Path(".cache/macos-advisor-audit"), "mac-qa-novera").model_copy(
        update={
            "model": protocol["model"],
            "providers": (protocol["provider"],),
            "reasoning_enabled": args.reasoning,
            "timeout_seconds": 300,
        }
    )
    questions = json.loads(Path("data/synthetic-advisor-v1/golden.json").read_text())["questions"]

    class ComparedProvider(LiveProvider):
        comparison = None

        def complete_json(self, system, data):
            if self.comparison is None:
                self.comparison = {
                    "same_system": system == expected["system"],
                    "same_payload": data == expected["input"],
                }
                write_json(args.output / "input-comparison.json", self.comparison)
                if not all(self.comparison.values()):
                    raise ValueError("Input non equivalente alla baseline: nessuna chiamata consentita")
            return super().complete_json(system, data)

    provider = ComparedProvider(
        config,
        [q["question"] for q in questions if q["split"] == "test"],
        args.output / "provider-calls.json",
        max_calls=args.max_calls,
        max_cost=args.budget_usd,
        max_tokens=None,
        input_usd_per_million=0.15,
        output_usd_per_million=0.50,
        advisor_output_limits={"critic": args.output_tokens},
    )

    class DiagnosticTransport(httpx.BaseTransport):
        def __init__(self):
            self.inner = httpx.HTTPTransport()

        def handle_request(self, request):
            if args.effort:
                body = json.loads(request.content)
                body["reasoning"] = {"enabled": True, "effort": args.effort}
                write_json(
                    args.output / "wire-settings.json",
                    {
                        "reasoning": body["reasoning"],
                        "max_tokens": body["max_tokens"],
                        "provider": body["provider"],
                        "model": body["model"],
                    },
                )
                request = httpx.Request(
                    request.method,
                    request.url,
                    headers={k: v for k, v in request.headers.items() if k.lower() != "content-length"},
                    content=json.dumps(body).encode(),
                    extensions=request.extensions,
                )
            response = self.inner.handle_request(request)
            if response.status_code >= 400:
                response.read()
                try:
                    error = response.json().get("error", {})
                    message = str(error.get("message", ""))
                    message = message.replace(config.api_key.get_secret_value(), "[REDACTED]")
                    message = re.sub(r"sk-[A-Za-z0-9_-]+", "[REDACTED]", message)
                    write_json(
                        args.output / "http-error.json",
                        {
                            "status": response.status_code,
                            "code": error.get("code"),
                            "message": message[:1000],
                        },
                    )
                except ValueError:
                    write_json(args.output / "http-error.json", {"status": response.status_code})
            return response

        def close(self):
            self.inner.close()

    provider.transport = DiagnosticTransport()
    token = settings.set(
        {
            "OPENROUTER_API_KEY": config.api_key.get_secret_value(),
            "RAG_LLM_MODEL": config.model,
            "RAG_LLM_REASONING_ENABLED": "true" if args.reasoning else "false",
        }
    )
    try:
        store = Store(Path(".cache/advisor-specialists-novera-2026-11-10-attempt-5"))
        app = create_app(
            store.root, counter=load_counter(Path(".cache/e5-tokenizer")), task_generator=provider
        )
        manager = app.state.advisor
        body = AdvisorRequest(
            index_id=frozen["snapshot"]["index_id"],
            mode="design",
            goal="Verifica controllata del critico sul progetto Novera dev",
            models={"critic": config.model},
            max_api_calls=8,
        )
        job = manager.repo.create(body)
        manager.repo.update(job["id"], status="running")
        report = {"pipeline_design": expected["input"]["input"]["pipeline_design"], "quality_measured": False}
        try:
            report["design_review"] = manager.context(job["id"]).run_role(
                "critic", DesignReview, expected["input"]["input"], frozen, expected["input"]["phase"]
            )
            status = "completed"
        except Exception as error:
            report["error"] = str(error)
            status = "failed"
        manager.repo.update(job["id"], status=status, report=report)
        exported = TestClient(app).get(f"/api/advisor/jobs/{job['id']}/export")
        exported.raise_for_status()
        write_json(args.output / "result.json", exported.json())
        summary = {
            "status": status,
            "provider_calls": len(provider.calls),
            "known_cost_subtotal_usd": sum(c.get("cost") or 0 for c in provider.calls),
            "unknown_cost_calls": sum(c.get("cost") is None for c in provider.calls),
            "verdict": report.get("design_review", {}).get("verdict"),
            "error": report.get("error"),
            "holdout_leaks": provider.leaks,
            "input_comparison": provider.comparison,
        }
        write_json(args.output / "summary.json", summary)
        print(json.dumps(summary, ensure_ascii=False))
    finally:
        settings.reset(token)


if __name__ == "__main__":
    main()
