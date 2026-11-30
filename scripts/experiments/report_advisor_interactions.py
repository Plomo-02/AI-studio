"""Export current adviser prompts, contracts and archived message delivery. No inference or tools."""

import argparse
import ast
import hashlib
import importlib.metadata
import inspect
import json
import textwrap
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from raglab.advisor.design import THEORETICAL_RULES, DesignReview, PipelineDesign
from raglab.advisor.models import (
    LABELS,
    AdvisorRequest,
    AgentTurn,
    Bundle,
    ExpertReport,
    GoalSpec,
    Plan,
    Review,
)
from raglab.advisor.runtime import CONTRACTS, GUIDANCE, Context, contract_schema
from raglab.advisor.tools import ALLOW, TOOLS, catalog_for_role
from raglab.advisor.workflow import role_payload
from raglab.graphs import Graph
from raglab.models import ChunkConfig

ROOT = Path("documentazione/valutazioni/macos-dev-v3")
CASES = ("novera/create", "novera/improve", "novera/memory", "multihop")
ROLE_MODELS = {
    role: {
        "analyst": GoalSpec,
        "coordinator": Plan,
        "assembler": Bundle,
        "critic": Review,
        "verifier": Review,
    }.get(role, ExpertReport)
    for role in LABELS
}


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def read(path):
    return json.loads(path.read_text())


def evaluate_literal(node, values):
    """Evaluate only the literal/string expressions used to assemble the application's prompts."""
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        return values[node.id]
    if isinstance(node, ast.Subscript):
        return evaluate_literal(node.value, values)[evaluate_literal(node.slice, values)]
    if isinstance(node, ast.FormattedValue):
        return str(evaluate_literal(node.value, values))
    if isinstance(node, ast.JoinedStr):
        return "".join(evaluate_literal(item, values) for item in node.values)
    if isinstance(node, ast.Compare) and isinstance(node.ops[0], ast.Eq):
        return evaluate_literal(node.left, values) == evaluate_literal(node.comparators[0], values)
    if isinstance(node, ast.IfExp):
        return evaluate_literal(node.body if evaluate_literal(node.test, values) else node.orelse, values)
    raise ValueError("Prompt expression is not a supported literal: " + type(node).__name__)


def systems():
    function = ast.parse(textwrap.dedent(inspect.getsource(Context.run_role))).body[0]
    assignment = next(
        node
        for node in function.body
        if isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "system" for t in node.targets)
    )
    mode_if = next(
        node
        for node in function.body
        if isinstance(node, ast.If)
        and any(
            isinstance(n, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "guidance" for t in n.targets)
            for n in node.body
        )
    )
    override = next(n.value for n in mode_if.body if isinstance(n, ast.Assign))
    assembler_extra = next(
        n.value
        for node in function.body
        if isinstance(node, ast.If)
        for n in node.body
        if isinstance(n, ast.AugAssign) and isinstance(n.target, ast.Name) and n.target.id == "system"
    )
    result = []
    variants = [(role, "legacy") for role in LABELS] + [
        (role, "design") for role in ["analyst", "architecture", "critic"]
    ]
    for role, mode in variants:
        guidance = (
            evaluate_literal(override, {"role": role})
            if mode == "design" and role in {"architecture", "critic"}
            else GUIDANCE[role]
        )
        value = evaluate_literal(assignment.value, {"LABELS": LABELS, "role": role, "guidance": guidance})
        if role == "assembler":
            value += evaluate_literal(assembler_extra, {})
        result.append(
            {
                "id": mode + "-" + role,
                "role": role,
                "mode": mode,
                "guidance": guidance,
                "system": value,
                "sha256": hashlib.sha256(value.encode()).hexdigest(),
            }
        )
    return result


def shape(value):
    if isinstance(value, dict):
        return {key: shape(item) for key, item in value.items()}
    if isinstance(value, list):
        return {"type": "array", "length": len(value), "first_item": shape(value[0]) if value else None}
    if isinstance(value, str):
        return {"type": "string", "characters": len(value)}
    return {"type": type(value).__name__}


def build(output, snapshot_date):
    if (output / "fonti-e-versioni.json").exists():
        raise SystemExit("Snapshot già presente: scegli una nuova cartella con --output")
    output.mkdir(parents=True, exist_ok=True)
    appendix = output / "appendici"
    appendix.mkdir(exist_ok=True)
    prompts = systems()
    for prompt in prompts:
        (appendix / (prompt["id"] + ".txt")).write_text(prompt["system"] + "\n")
    dump(appendix / "prompt-correnti.json", prompts)
    dump(appendix / "regole-metodologiche.json", THEORETICAL_RULES)
    contracts = {
        model.__name__: {"schema_sent": contract_schema(model), "example": CONTRACTS.get(model.__name__)}
        for model in sorted(
            {
                AdvisorRequest,
                AgentTurn,
                GoalSpec,
                Plan,
                ExpertReport,
                Bundle,
                Review,
                PipelineDesign,
                DesignReview,
            },
            key=lambda model: model.__name__,
        )
    }
    for name, value in contracts.items():
        if value["example"] is not None:
            model = next(
                m
                for m in [GoalSpec, Plan, ExpertReport, Bundle, Review, PipelineDesign, DesignReview]
                if m.__name__ == name
            )
            try:
                model.model_validate(value["example"])
                value["example_schema_valid"] = True
            except ValidationError as error:
                value["example_schema_valid"] = False
                value["example_errors"] = [
                    {"path": list(e["loc"]), "type": e["type"], "message": e["msg"]}
                    for e in error.errors(include_input=False, include_url=False, include_context=False)
                ]
        dump(appendix / ("contratto-" + name + ".json"), value)
    tool_inventory = []
    for name, (model, description) in TOOLS.items():
        schema = model.model_json_schema()
        shown = schema
        tool_inventory.append(
            {
                "name": name,
                "description": description,
                "argument_schema": schema,
                "schema_bytes": len(json.dumps(schema, ensure_ascii=False).encode()),
                "schema_sent_to_model": shown,
                "truncated": shown.get("truncated", False),
                "allowed_roles": [role for role in LABELS if name in ALLOW[role]],
            }
        )
    dump(appendix / "tool-e-permessi.json", tool_inventory)
    export = read(ROOT / "novera/improve/consultation.json")
    state = export["report"]
    body = AdvisorRequest.model_validate(export["request"]).model_copy(update={"dataset_id": None})
    context = SimpleNamespace(
        body=body,
        index=SimpleNamespace(
            id=body.index_id,
            chunk_config=ChunkConfig.model_validate(state["profile"]["chunking"]),
            documents=[None] * len(state["profile"]["documents"]),
            chunks=[None] * state["profile"]["chunks"],
        ),
        baseline=Graph.model_validate(body.graph),
    )
    roles = []
    for role, label in LABELS.items():
        metadata = {
            "id": role,
            "label": label,
            "output_model": ROLE_MODELS[role].__name__,
            "nominal_tools": sorted(ALLOW[role]),
            "node_catalog": [n["type"] for n in catalog_for_role(role)],
        }
        if role != "analyst":
            packet = role_payload(context, role, state)
            metadata["legacy_projection_shape"] = shape(packet)
            metadata["projection_note"] = (
                "Current function on archived revision state; dataset disabled; not a new model call."
            )
        roles.append(metadata)
    dump(appendix / "ruoli-e-proiezioni.json", roles)
    calls = read(ROOT / "provider-calls.json")["calls"]
    payloads = []
    for number, call in enumerate(calls):
        if call.get("payload_file") and call["role"] != "application_or_judge":
            payloads.append((number, call, read(ROOT / call["payload_file"])["input"]))
    messages = []
    profiles = []
    verifier = []
    for case in CASES:
        export = read(ROOT / case / "consultation.json")
        profile = export["report"]["profile"]
        profiles.append(
            {
                "case": case,
                "documents": len(profile["documents"]),
                "sample_passages": len(profile["samples"]),
                "full_profile_utf8_bytes": len(json.dumps(profile, ensure_ascii=False).encode()),
            }
        )
        for event in export["events"]:
            if event["kind"] != "agent_message":
                continue
            deliveries = []
            for number, call, payload in payloads:
                if any(
                    message.get("id") == event["id"] for message in payload.get("input", {}).get("inbox", [])
                ):
                    deliveries.append(
                        {
                            "ledger_index": number,
                            "role": call["role"],
                            "phase": call.get("phase"),
                            "input_file": str(ROOT / call["payload_file"]),
                        }
                    )
            messages.append(
                {
                    "case": case,
                    "event_sequence": event["sequence"],
                    "id": event["id"],
                    "from": event["from"],
                    "to": event["to"],
                    "kind": event["message_type"],
                    "text": event["text"],
                    "source": str(ROOT / case / "consultation.json") + "#/events",
                    "observed_in_recipient_inbox": deliveries,
                }
            )
    for number, call, payload in payloads:
        if call["role"] == "verifier":
            verifier.append(
                {
                    "ledger_index": number,
                    "phase": call.get("phase"),
                    "has_current_critic_in_revision_feedback": bool(
                        payload.get("input", {}).get("revision_feedback", {}).get("critic")
                    ),
                    "input_file": str(ROOT / call["payload_file"]),
                }
            )
    dump(appendix / "messaggi-reali.json", messages)
    dump(
        appendix / "misure-offline.json",
        {
            "profiles": profiles,
            "verifier_inputs": verifier,
            "message_count": len(messages),
            "messages_observed_in_inbox": sum(bool(m["observed_in_recipient_inbox"]) for m in messages),
            "direct_deliveries": sum(len(m["observed_in_recipient_inbox"]) for m in messages),
            "note": (
                "Inbox delivery only; full reports may carry message text to other roles. "
                "No reply-to field exists."
            ),
        },
    )
    pilot_root = Path("documentazione/valutazioni/analisi-errori-dev-v1")
    pilot_calls = read(pilot_root / "pilot-provider-calls.json")["calls"]
    dump(
        appendix / "passaggi-pilota-teorico.json",
        {
            "historical": True,
            "note": (
                "Archived pilot before the latest method-rule and analyst-input corrections; "
                "not a new execution and not the current prompt snapshot."
            ),
            "calls": [
                {
                    "role": call["role"],
                    "phase": call["phase"],
                    "source": str(pilot_root / call["payload_file"]),
                    "system_received": read(pilot_root / call["payload_file"])["system"],
                    "received": read(pilot_root / call["payload_file"])["input"],
                    "returned": json.loads(call["output"]),
                    "finish_reason": call["finish_reason"],
                    "output_token_limit": call["output_token_limit"],
                }
                for call in pilot_calls
            ],
        },
    )
    sources = [
        *Path("src/raglab/advisor").glob("*.py"),
        Path("src/raglab/generation.py"),
        Path("src/raglab/pipeline.py"),
        Path("src/raglab/agent_runtime.py"),
        Path("src/raglab/agent_models.py"),
        Path("src/raglab/observability.py"),
        Path("frontend/src/AdvisorPanel.tsx"),
    ]
    dump(
        output / "fonti-e-versioni.json",
        {
            "snapshot_date": snapshot_date,
            "timezone": "Europe/Rome",
            "model_calls_for_this_report": 0,
            "roles": len(roles),
            "tools": len(tool_inventory),
            "prompt_variants": len(prompts),
            "source_sha256": {
                str(path): hashlib.sha256(path.read_bytes()).hexdigest() for path in sorted(sources)
            },
            "packages": {
                name: importlib.metadata.version(name)
                for name in ["langgraph", "langgraph-checkpoint-sqlite", "pydantic", "fastapi", "httpx"]
            },
            "observations": (
                "Read-only source audit plus archived dev evidence; no runtime execution of agents or tools."
            ),
            "limitations": (
                "Only application prompts are exported. No credentials, environment files, "
                "private reasoning or holdout questions."
            ),
        },
    )
    assert len(roles) == 16 and len(tool_inventory) == 16 and len(prompts) == 19
    print(
        json.dumps(
            {
                "roles": len(roles),
                "tools": len(tool_inventory),
                "prompts": len(prompts),
                "messages": len(messages),
                "messages_with_direct_delivery": sum(
                    bool(m["observed_in_recipient_inbox"]) for m in messages
                ),
                "new_model_calls": 0,
            }
        )
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--snapshot-date",
        type=lambda value: date.fromisoformat(value).isoformat(),
        default=datetime.now(ZoneInfo("Europe/Rome")).date().isoformat(),
    )
    parser.add_argument(
        "--output",
        type=Path,
    )
    args = parser.parse_args()
    output = args.output or Path("documentazione/rapporti") / ("interazioni-agenti-" + args.snapshot_date)
    build(output, args.snapshot_date)


if __name__ == "__main__":
    main()
