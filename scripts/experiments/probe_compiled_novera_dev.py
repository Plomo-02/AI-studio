"""Two live dev-only execution probes of a reviewed compiled Novera Flowgraph."""

import json
from pathlib import Path

from raglab.advisor.models import AdvisorModelPolicy
from raglab.generation import GenerationError
from raglab.graphs import Graph
from raglab.models import RetrievalConfig
from raglab.service import query
from raglab.storage import Store, write_json
from scripts.experiments.evaluate_advisor import LiveProvider, load_counter
from scripts.experiments.run_diagnostic_campaign import config_from_account

ROOT = Path("documentazione/valutazioni/consulente-specialisti-2026-11-13/glm-full-3")
WORKSPACE = Path(".cache/glm-counselor-novera-dev-3")


def main():
    compiled = json.loads((ROOT / "prepared-local.json").read_text())
    graph = Graph.model_validate(compiled["graph"])
    store = Store(WORKSPACE)
    base = store.load_index(compiled["base_index_id"])
    counter = load_counter(Path(".cache/e5-tokenizer"))
    policy = AdvisorModelPolicy()
    config = config_from_account(Path(".cache/macos-advisor-audit"), "mac-qa-novera").model_copy(
        update=policy.model_dump()
    )
    golden = json.loads(Path("data/synthetic-advisor-v1/golden.json").read_text())["questions"]
    holdout = [q["question"] for q in golden if q["split"] == "test"]
    questions = [
        next(q for q in golden if q["split"] == "dev" and q["category"] == category)
        for category in ("direct", "multi_hop")
    ]
    provider = LiveProvider(
        config,
        holdout,
        ROOT / "dev-probe-provider-calls.json",
        max_calls=4,
        max_cost=0.05,
        max_tokens=None,
        input_usd_per_million=0.15,
        output_usd_per_million=0.50,
        transport_max_total_tokens=policy.max_total_tokens,
    )
    summary = {"kind": "live_dev_execution_probe", "quality_measured": False, "questions": []}
    for item in questions:
        try:
            result = query(
                item["question"], base, store, counter, RetrievalConfig(),
                graph=graph, generate=False, task_generator=provider,
                max_api_calls=4, max_estimated_tokens=100000,
            )
            summary["questions"].append({
                "id": item["id"], "status": result["status"], "run_id": result.get("run_id"),
                "index_id": result.get("index_id"),
                "search_queries": result.get("retrieval", {}).get("search_queries"),
                "retrieved_count": len(result.get("retrieved", [])),
                "error": result.get("error"),
            })
        except (GenerationError, ValueError) as error:
            summary["questions"].append({"id": item["id"], "status": "failed", "error": str(error)})
        write_json(ROOT / "dev-probe-summary.json", summary)
    summary["known_cost_usd"] = sum(c.get("cost") or 0 for c in provider.calls)
    summary["unknown_cost_reserve_usd"] = sum(
        c.get("estimated_cost_usd") or 0 for c in provider.calls if c.get("cost") is None
    )
    summary["holdout_leaks"] = provider.leaks
    write_json(ROOT / "dev-probe-summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
