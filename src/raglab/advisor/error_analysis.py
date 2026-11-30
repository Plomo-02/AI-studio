"""Offline reconstruction of adviser failures. Never instantiates a model or executes tools."""

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path

from pydantic import ValidationError

from raglab.advisor.models import AgentTurn, Bundle, ExpertReport, GoalSpec, Plan, Review
from raglab.advisor.tools import TOOLS
from raglab.models import digest

CASES = ("novera/create", "novera/improve", "novera/memory", "multihop")
MODELS = {"analyst": GoalSpec, "coordinator": Plan, "assembler": Bundle, "critic": Review, "verifier": Review}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def file_hash(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def replay_output(role, content):
    """Validate public output and tool arguments; do not resolve or prepare resources."""
    try:
        turn = AgentTurn.model_validate_json(content)
        if turn.action == "finish":
            MODELS.get(role, ExpertReport).model_validate(turn.result)
        elif turn.tool and turn.tool.name in TOOLS:
            TOOLS[turn.tool.name][0].model_validate(turn.tool.arguments)
        else:
            raise ValueError("Richiesta tool assente o non riconosciuta")
        return {"status": "passed", "scope": "schema_and_ports_only"}
    except ValidationError as error:
        errors = [
            {
                "path": ".".join(str(part) for part in item["loc"]),
                "type": item["type"],
                "message": item["msg"],
            }
            for item in error.errors(include_input=False, include_url=False, include_context=False)
        ]
        category = (
            "E03"
            if any(item["type"] == "json_invalid" for item in errors)
            else "E01"
            if role == "assembler"
            else "E02"
        )
        return {
            "status": "rejected",
            "category": category,
            "errors": errors,
            "scope": "schema_and_ports_only",
        }
    except ValueError as error:
        return {
            "status": "rejected",
            "category": "E02",
            "errors": [{"message": str(error)}],
            "scope": "schema_and_ports_only",
        }


def analyze(source: Path):
    ledger_path = source / "provider-calls.json"
    calls = read_json(ledger_path)["calls"]
    cases = {name: read_json(source / name / "consultation.json") for name in CASES}
    requests = {case["request"]["goal"]: name for name, case in cases.items()}
    attempts, source_hashes = [], {str(ledger_path): file_hash(ledger_path)}
    for number, call in enumerate(calls):
        attempt = {
            "id": f"call-{number + 1:03d}",
            "ledger_index": number,
            "role": call["role"],
            "phase": call.get("phase"),
            "model": call.get("model"),
            "transport_status": call["status"],
            "reported_cost_usd": call.get("cost"),
            "duration_ms": call.get("duration_ms"),
            "usage": call.get("usage"),
            "input_sha256": call.get("input_sha256"),
            "output_sha256": hashlib.sha256((call.get("output") or "").encode()).hexdigest()
            if call.get("output") is not None
            else None,
            "output_reference": f"provider-calls.json#/calls/{number}/output",
            "case": None,
            "call_events": [],
            "rejection_events": [],
            "tool_rejection_events": [],
            "finish_reason": call.get("finish_reason"),
            "contract_hash": call.get("contract_hash"),
        }
        if call.get("payload_file"):
            path = (source / call["payload_file"]).resolve()
            if not path.is_relative_to(source.parent.resolve()):
                raise ValueError("Input della run fuori dalla cartella delle valutazioni")
            payload = read_json(path)["input"]
            request = payload.get("input", {})
            goal = (
                request.get("request")
                or request.get("original_request")
                or request.get("brief", {}).get("requested_goal")
            )
            attempt["case"] = requests.get(goal)
            attempt["input_reference"] = call["payload_file"]
            source_hashes[str(path.relative_to(source.parent.resolve()))] = file_hash(path)
        if call["status"] == "failed":
            attempt["replay"] = {"status": "unavailable", "reason": "Nessun output completo del provider"}
            attempt["failure_kind"] = (
                "authentication"
                if "HTTP 401" in call.get("error", "") or "HTTP 403" in call.get("error", "")
                else "transport"
            )
        elif call["role"] == "application_or_judge":
            attempt["replay"] = {"status": "not_applicable", "reason": "Non e un turno del consulente"}
        else:
            attempt["replay"] = replay_output(call["role"], call.get("output") or "")
        attempts.append(attempt)

    unmatched, outcomes = [], []
    for name, consultation in cases.items():
        path = source / name / "consultation.json"
        source_hashes[str(path)] = file_hash(path)
        recent, recent_role = {}, {}
        finishes = defaultdict(list)
        events = sorted(consultation.get("events", []), key=lambda event: event["sequence"])
        for event in events:
            key = (event.get("role"), event.get("phase"))
            if event["kind"] == "agent_call":
                matches = [
                    a
                    for a in attempts
                    if a["case"] == name
                    and a["role"] == key[0]
                    and a["phase"] == key[1]
                    and a["transport_status"] == "completed"
                    and a["usage"] == event.get("usage")
                    and a["reported_cost_usd"] == event.get("cost")
                ]
                if len(matches) == 1:
                    attempt = matches[0]
                    attempt["call_events"].append(event["sequence"])
                    recent[key] = recent_role[key[0]] = attempt
                else:
                    unmatched.append(
                        {
                            "case": name,
                            "event": event["sequence"],
                            "kind": event["kind"],
                            "matches": len(matches),
                        }
                    )
                    recent.pop(key, None)
                    recent_role.pop(key[0], None)
            elif event["kind"] == "agent_output_rejected":
                if key in recent:
                    recent[key]["rejection_events"].append(
                        {"sequence": event["sequence"], "message": event["error"][:1800]}
                    )
                else:
                    unmatched.append(
                        {"case": name, "event": event["sequence"], "kind": event["kind"], "matches": 0}
                    )
            elif event["kind"] == "tool_rejected":
                attempt = recent_role.get(key[0])
                if attempt:
                    output = json.loads(calls[attempt["ledger_index"]]["output"])
                    if output.get("tool", {}).get("name") == event.get("tool"):
                        attempt["tool_rejection_events"].append(
                            {
                                "sequence": event["sequence"],
                                "tool": event["tool"],
                                "message": event["error"][:1800],
                            }
                        )
                        continue
                unmatched.append(
                    {"case": name, "event": event["sequence"], "kind": event["kind"], "matches": 0}
                )
            elif event["kind"] == "agent_finished":
                finishes[key].append(event["sequence"])
        for attempt in attempts:
            if attempt["case"] != name:
                continue
            rejected = attempt["rejection_events"] + attempt["tool_rejection_events"]
            attempt["recovered_in_phase"] = (
                any(
                    sequence > max(e["sequence"] for e in rejected)
                    for sequence in finishes[(attempt["role"], attempt["phase"])]
                )
                if rejected
                else None
            )
        campaign_path = (
            source / name / ("campaign-result.json" if name.startswith("novera/") else "consultation.json")
        )
        campaign = read_json(campaign_path)
        source_hashes[str(campaign_path)] = file_hash(campaign_path)
        stops = [e for e in events if e["kind"] == "execution_stopped"]
        outcomes.append(
            {
                "case": name,
                "job_id": consultation["id"],
                "consultation_status": consultation["status"],
                "proposal_ready": consultation.get("report", {}).get("ready", False),
                "campaign_status": campaign.get("status"),
                "build_error": campaign.get("build_error"),
                "last_stop": stops[-1].get("error") if stops else None,
                "review_verdicts": {
                    role: consultation.get("report", {}).get(role, {}).get("accepted")
                    for role in ("critic", "verifier")
                },
            }
        )

    summaries = []
    for role in sorted({a["role"] for a in attempts if a["role"] != "application_or_judge"}):
        rows = [a for a in attempts if a["role"] == role]
        completed = [a for a in rows if a["transport_status"] == "completed"]
        rejected = [a for a in completed if a["rejection_events"] or a["tool_rejection_events"]]
        summaries.append(
            {
                "role": role,
                "provider_attempts": len(rows),
                "completed_provider_calls": len(completed),
                "transport_failures": len(rows) - len(completed),
                "observed_rejected_calls": len(rejected),
                "observed_rejection_rate": len(rejected) / len(completed) if completed else None,
                "recovered_rejected_calls": sum(a["recovered_in_phase"] is True for a in rejected),
                "not_recovered_rejected_calls": sum(a["recovered_in_phase"] is False for a in rejected),
                "current_schema_rejections": sum(a["replay"]["status"] == "rejected" for a in completed),
            }
        )
    return {
        "schema_version": 1,
        "scope": "macos-dev-v3 archived dev calls; offline replay only",
        "new_model_calls": 0,
        "attempts": attempts,
        "roles": summaries,
        "outcomes": outcomes,
        "unmatched_events": unmatched,
        "counts": dict(Counter(a["transport_status"] for a in attempts)),
        "known_cost_subtotal_usd": sum(a["reported_cost_usd"] or 0 for a in attempts),
        "unknown_cost_calls": sum(a["reported_cost_usd"] is None for a in attempts),
        "source_hashes": source_hashes,
        "replay_contract_hashes": {
            model.__name__: digest(model.model_json_schema())
            for model in sorted({*MODELS.values(), ExpertReport, AgentTurn}, key=lambda item: item.__name__)
        },
        "analyzer_hash": file_hash(Path(__file__)),
        "limitations": [
            "Schema replay does not measure semantic quality, resolve resources or execute graphs.",
            "Review approval/rejection is not scored automatically from accepted booleans.",
            "Missing historical finish_reason and contract_hash remain null.",
            "Event matches require exact case, role, phase, usage and cost; ambiguity is never guessed.",
            "Repeated cached call events do not count as new provider attempts.",
        ],
    }
