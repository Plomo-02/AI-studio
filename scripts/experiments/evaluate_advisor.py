"""API-to-runtime evaluation on synthetic data. --live explicitly enables real OpenRouter calls."""

import argparse
import hashlib
import json
import re
import statistics
import threading
import time
from collections import defaultdict
from pathlib import Path

from dotenv import load_dotenv
from fastapi.testclient import TestClient

from raglab.advisor.benchmarks import benchmark_allowed
from raglab.advisor.models import LABELS
from raglab.advisor.tools import ALLOW
from raglab.api import create_app
from raglab.datasets import Item
from raglab.generation import ConfigurationError, LLMConfig, OpenRouterGenerator
from raglab.graphs import Graph, default_graphs
from raglab.judging import judge_answer
from raglab.knowledge.building import build_knowledge
from raglab.knowledge.models import BuildConfig
from raglab.metrics import run_metrics
from raglab.models import ChunkConfig, RetrievalConfig, digest
from raglab.runtime import settings
from raglab.service import ingest, load_counter
from raglab.storage import Store, write_json

DATA = Path("data/synthetic-advisor-v1")
OUTPUT = Path("documentazione/valutazioni/consulente-sintetico-v1")


class NoInference:
    """Fail closed in offline controls: no credentials, requests or fabricated model output."""

    def complete_json(self, *args, **kwargs):
        raise AssertionError("Inferenza non consentita nella verifica offline")

    generate = complete_json


def average(values):
    available = [x for x in values if x is not None]
    return statistics.mean(available) if available else None


def expected_facts(text, groups):
    """Conservative lexical check, reported separately from semantic LLM judgments."""
    return all(
        any(re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", text, re.I) for term in group)
        for group in groups
    )


class LiveProvider(OpenRouterGenerator):
    """Real provider with a thread-safe global limit and a holdout audit; never fabricates responses."""

    def __init__(
        self,
        config,
        holdout,
        path,
        *,
        max_calls=360,
        max_cost=1.0,
        max_tokens=12000000,
        advisor_output_limits=None,
        input_usd_per_million=0.03,
        output_usd_per_million=0.13,
        transport_max_total_tokens=120000,
    ):
        super().__init__(config)
        self.holdout, self.path = holdout, path
        self.max_calls, self.max_cost = max_calls, max_cost
        self.max_tokens = max_tokens
        self.advisor_output_limits = advisor_output_limits or {}
        if input_usd_per_million < 0 or output_usd_per_million < 0:
            raise ValueError("Le tariffe non possono essere negative")
        self.input_usd_per_million = input_usd_per_million
        self.output_usd_per_million = output_usd_per_million
        self.transport_max_total_tokens = transport_max_total_tokens
        self.lock, self.calls, self.leaks = threading.Lock(), [], []
        self.reserved, self.tokens = 0, 0
        self.pending_cost_reserve = 0.0
        self.authentication_failed = False
        if path.exists():
            previous = json.loads(path.read_text(encoding="utf-8"))
            self.calls = previous.get("calls", [])
            self.leaks = previous.get("holdout_leaks", [])
            self.reserved = len(self.calls)
            self.tokens = sum(row.get("estimated_tokens", 0) for row in self.calls)

    def complete_json(self, system_prompt, user_data):
        role = user_data.get("role")
        adviser = role in LABELS
        serialized = json.dumps(user_data, ensure_ascii=False)
        if adviser and any(q in serialized for q in self.holdout):
            self.leaks.append(role)
            raise ConfigurationError("Holdout presente nel contesto di un progettista")
        design = adviser and user_data.get("result_contract", {}).get("artifact_type") == "pipeline_design"
        output = self.advisor_output_limits.get(
            role, 6144 if role == "assembler" or design else 2500 if adviser else 1000
        )
        input_bytes = len(system_prompt.encode()) + len(serialized.encode()) + 96
        estimate = input_bytes + output
        # Optional cost-only mode. UTF-8 bytes overestimate tokens for these text inputs;
        # reserve full output allowance at current list price, plus 25% margin.
        estimated_cost = (
            1.25
            * (input_bytes * self.input_usd_per_million + output * self.output_usd_per_million)
            / 1_000_000
        )
        with self.lock:
            if self.authentication_failed:
                raise ConfigurationError(
                    "Autenticazione OpenRouter rifiutata: correggere la chiave prima di riprovare"
                )
            cost = sum(c.get("cost") or 0 for c in self.calls)
            unknown_reserve = sum(
                row.get("estimated_cost_usd", 0) for row in self.calls if row.get("cost") is None
            )
            cost_limit = (
                cost + unknown_reserve + self.pending_cost_reserve + estimated_cost > self.max_cost
                if self.max_tokens is None
                else cost >= self.max_cost or (self.tokens + estimate) * 0.13 / 1000000 > self.max_cost
            )
            if (
                self.reserved >= self.max_calls
                or (self.max_tokens is not None and self.tokens + estimate > self.max_tokens)
                or cost_limit
            ):
                raise ConfigurationError("Limite globale della valutazione raggiunto")
            self.reserved += 1
            self.tokens += estimate
            if self.max_tokens is None:
                self.pending_cost_reserve += estimated_cost
        started = time.perf_counter()
        row = {
            "role": role if adviser else "application_or_judge",
            "phase": user_data.get("phase"),
            "model": self.config.model,
            "input_sha256": hashlib.sha256(serialized.encode()).hexdigest(),
            "estimated_tokens": estimate,
            "estimated_cost_usd": estimated_cost if self.max_tokens is None else None,
            "contract_hash": digest(user_data["result_schema"])
            if adviser and user_data.get("result_schema")
            else None,
        }
        from raglab.observability import redact

        artifact = self.path.parent / "provider-payloads" / (row["input_sha256"] + ".json")
        write_json(artifact, redact({"system": system_prompt, "input": user_data}))
        row["payload_file"] = str(artifact.relative_to(self.path.parent))
        try:
            content, diagnostics = OpenRouterGenerator(
                self.config.model_copy(
                    update={
                        "max_output_tokens": output,
                        "max_total_tokens": self.transport_max_total_tokens,
                    }
                ),
                transport=self.transport,
            ).complete_json(system_prompt, user_data)
            row.update(status="completed", cost=diagnostics.get("cost"), usage=diagnostics.get("usage"))
            row["output"] = redact(content)
            row.update(
                {
                    key: diagnostics.get(key)
                    for key in ("finish_reason", "output_token_limit", "provider_id", "response_model")
                }
            )
            return content, diagnostics
        except Exception as error:
            diagnostics = getattr(error, "diagnostics", {})
            if "HTTP 401" in str(error) or "HTTP 403" in str(error):
                with self.lock:
                    self.authentication_failed = True
            row.update(status="failed", error=str(error), cost=diagnostics.get("cost"))
            row["output"] = redact(diagnostics.get("raw_content"))
            row.update(
                {
                    key: diagnostics.get(key)
                    for key in ("finish_reason", "output_token_limit", "provider_id", "response_model")
                }
            )
            raise
        finally:
            row["duration_ms"] = (time.perf_counter() - started) * 1000
            with self.lock:
                if self.max_tokens is None:
                    self.pending_cost_reserve -= estimated_cost
                self.calls.append(row)
                write_json(
                    self.path,
                    {
                        "calls": self.calls,
                        "holdout_leaks": self.leaks,
                        "max_calls": self.max_calls,
                        "max_reported_usd": self.max_cost,
                        "estimated_tokens_reserved": self.tokens,
                        "max_estimated_tokens": self.max_tokens,
                    },
                )


def wait(client, identifier, timeout=1200):
    deadline, previous = time.monotonic() + timeout, None
    while time.monotonic() < deadline:
        response = client.get(f"/api/advisor/jobs/{identifier}")
        response.raise_for_status()
        job = response.json()
        marker = job["status"], job["budget"]["calls"], job["report"].get("phase")
        if marker != previous:
            print(
                json.dumps({"job": identifier, "status": marker[0], "calls": marker[1], "phase": marker[2]}),
                flush=True,
            )
            previous = marker
        if job["status"] not in {"pending", "running", "building"}:
            return job
        time.sleep(1)
    client.post(f"/api/advisor/jobs/{identifier}/cancel")
    raise TimeoutError("Valutazione oltre il tempo massimo; arresto richiesto")


def prepare(workspace, *, dev_only=False):
    store, counter = Store(workspace), load_counter(Path(".cache/e5-tokenizer"))
    index = ingest(DATA / "corpus", store, counter, ChunkConfig(max_tokens=256, overlap=32))
    store.activate_index(index.id)
    client = TestClient(create_app(store.root, counter=counter))
    content = json.loads((DATA / "golden.json").read_text(encoding="utf-8"))
    if dev_only:
        content["questions"] = [item for item in content["questions"] if item["split"] == "dev"]
    response = client.post(
        "/api/datasets/import",
        json={
            "name": "Novera sintetico v1 — 64 domande",
            "index_id": index.id,
            "format": "json",
            "content": json.dumps(content, ensure_ascii=False),
        },
    )
    response.raise_for_status()
    dataset = response.json()
    # Test holdout is interleaved by category, avoiding a first-document-only sample.
    for split in ("dev", "test"):
        buckets = defaultdict(list)
        for item in dataset["questions"]:
            if item["split"] == split:
                buckets[item["category"]].append(item)
        ordered = []
        while any(buckets.values()):
            for category in sorted(buckets):
                if buckets[category]:
                    ordered.append(buckets[category].pop(0))
        if split == "dev":
            dev = ordered
        else:
            test = ordered
    response = client.post(
        "/api/datasets",
        json={
            "name": "Novera v1 — ordine stratificato",
            "index_id": index.id,
            "questions": dev + test,
        },
    )
    response.raise_for_status()
    dataset = response.json()
    return store, counter, index, dataset


def ask(client, index, graph, question, *, generate=False, conversation=None):
    body = {
        "index_id": index.id,
        "graph": graph,
        "question": question,
        "generate": generate,
        "max_api_calls": 20,
        "max_estimated_tokens": 300000,
    }
    if conversation:
        body.update(conversation_id=conversation["id"], conversation_revision=conversation["revision"])
    response = client.post("/api/query", json=body)
    if response.status_code != 200:
        return {"status": "http_error", "error": response.text[:1600]}
    return response.json()


def control_checks(client, app, index, store):
    """Cancellation while queued guarantees zero provider calls; rejects malformed and foreign inputs."""
    body = {"goal": "Controllo arresto prima delle chiamate", "index_id": index.id}
    result = {}
    result["invalid_goal_rejected"] = (
        client.post("/api/advisor/jobs", json={**body, "goal": ""}).status_code == 422
    )
    result["unknown_index_rejected"] = (
        client.post("/api/advisor/jobs", json={**body, "index_id": "0" * 64}).status_code == 422
    )
    app.state.advisor.active.acquire()
    try:
        response = client.post("/api/advisor/jobs", json=body)
        response.raise_for_status()
        identifier = response.json()["id"]
        client.post(f"/api/advisor/jobs/{identifier}/cancel").raise_for_status()
        job = wait(client, identifier, timeout=20)
    finally:
        app.state.advisor.active.release()
    result["cancelled_without_calls"] = job["status"] == "cancelled" and job["budget"]["calls"] == 0
    result["unfinished_build_rejected"] = (
        client.post(f"/api/advisor/jobs/{identifier}/build", json={"candidate_id": "none"}).status_code == 409
    )
    other = TestClient(
        create_app(store.root.parent / "controls-foreign-account", counter=app.state.advisor.counter())
    )
    result["foreign_job_hidden"] = other.get(f"/api/advisor/jobs/{identifier}").status_code == 404
    result["foreign_export_hidden"] = other.get(f"/api/advisor/jobs/{identifier}/export").status_code == 404
    return result


def measure(client, index, store, graph, questions, oracle, provider=None):
    rows = []
    for item in questions:
        result = ask(client, index, graph, item["question"], generate=provider is not None)
        if result.get("run_id"):
            # The public API intentionally omits the full context and raw timing fields.
            # Evaluate the exact persisted run that the API executed, never reconstruct its context.
            result = store.load_run(result["run_id"])
        row = {
            "id": item["id"],
            "category": item["category"],
            "answerable": item["answerable"],
            "status": result["status"],
            "error": result.get("error"),
            "run_id": result.get("run_id"),
        }
        if result.get("run_id"):
            current = store.load_index(result["index_id"])
            metrics = run_metrics(result, current, Item.model_validate(item).reference())
            row.update(
                recall=metrics["quality"]["evidence_recall_at_5"],
                context_recall=metrics["context_evidence_recall"],
                mrr=metrics["quality"]["mrr_at_k"],
                ndcg=metrics["quality"]["ndcg_at_k"],
                duration_ms=metrics["total_ms"],
                cost_usd=metrics["query_cost_usd"],
                citation_validity=metrics["citation_validity"],
                abstained=metrics["abstained"],
            )
        answer = result.get("answer")
        if provider and answer and result["status"] == "completed":
            row["answer"] = answer["text"]
            row["reference"] = item["expected_answer"]
            row["expected_facts_present"] = (
                bool(answer["abstained"])
                if not item["answerable"]
                else not answer["abstained"]
                and expected_facts(answer["text"], oracle[item["id"]]["required_groups"])
            )
            row["citations_present"] = bool(answer.get("citations"))
            judgment = judge_answer(result, Item.model_validate(item).reference(), provider)
            row["judgment"] = judgment
        rows.append(row)
    return {
        "rows": rows,
        "summary": {
            "questions": len(rows),
            "completed": sum(r["status"] in {"completed", "retrieval_only"} for r in rows),
            "retrieval_scored_questions": sum(r.get("recall") is not None for r in rows),
            "judged_questions": sum(r.get("judgment", {}).get("status") == "completed" for r in rows),
            "answer_correctness_all_attempts": (
                sum(
                    (r.get("judgment", {}).get("grades") or {}).get("answer_correctness", {}).get("score")
                    or 0
                    for r in rows
                )
                / len(rows)
                if provider and rows
                else None
            ),
            "expected_facts_pass_rate_all_attempts": (
                sum(r.get("expected_facts_present") is True for r in rows) / len(rows)
                if provider and rows
                else None
            ),
            **{
                key: average([r.get(key) for r in rows])
                for key in ("recall", "context_recall", "mrr", "ndcg", "duration_ms", "citation_validity")
            },
            "expected_facts_pass_rate": average(
                [int(r["expected_facts_present"]) for r in rows if "expected_facts_present" in r]
            ),
            "answer_correctness": average(
                [
                    (r.get("judgment", {}).get("grades") or {}).get("answer_correctness", {}).get("score")
                    for r in rows
                ]
            ),
            "faithfulness": average(
                [
                    (r.get("judgment", {}).get("grades") or {}).get("faithfulness", {}).get("score")
                    for r in rows
                ]
            ),
            "abstention_correct": sum(not r["answerable"] and r.get("abstained") is True for r in rows),
            "unanswerable_count": sum(not r["answerable"] for r in rows),
        },
    }


def audit(job, exported, provider):
    report, events = job["report"], exported["events"]
    reports = report.get("reports", {})
    chunk_hash = reports.get("chunking", {}).get("hash")
    return {
        "ready": report.get("ready", False),
        "structural": bool(report.get("validation")) and all(v["structural"] for v in report["validation"]),
        "shared_chunking": bool(chunk_hash)
        and all(
            reports.get(r, {}).get("chunking_report_hash") == chunk_hash for r in ("classic_rag", "graph_rag")
        ),
        "tool_scope": all(e.get("tool") in ALLOW[e["role"]] for e in events if e["kind"] == "tool_started"),
        "holdout_private": not provider.leaks,
        "critic_accepted": report.get("critic", {}).get("accepted", False),
        "verifier_accepted": report.get("verifier", {}).get("accepted", False),
        "reports": sorted(reports),
        "messages": len(report.get("messages", [])),
        "rounds": report.get("round", 0) + 1,
    }


def export_proposals(database, identifier, destination):
    import sqlite3

    attempts = []
    with sqlite3.connect(database) as connection:
        rows = connection.execute(
            "SELECT result FROM operations WHERE job_id=? AND status='completed' ORDER BY rowid",
            (identifier,),
        ).fetchall()
    for (raw,) in rows:
        content = json.loads(raw).get("content")
        if not content:
            continue
        try:
            value = json.loads(content)
        except ValueError:
            continue
        result = value.get("result") or {}
        if value.get("action") == "finish" and "candidates" in result:
            attempts.append(result)
    write_json(
        destination, {"note": "Raw structured proposals, including rejected attempts", "attempts": attempts}
    )


def scenario(
    identifier,
    client,
    app,
    index,
    dataset,
    provider,
    output,
    store,
    *,
    reuse=False,
    evaluation_split="test",
    answer_limit=8,
):
    base = default_graphs(index.chunk_config, RetrievalConfig(top_k=5, context_tokens=1800))[1].model_dump(
        mode="json"
    )
    goal = (
        "Assistente per tecnici interni Novera. Risposte in italiano, "
        "con citazioni e astensione se le fonti non bastano. "
    )
    constraints = (
        f"Usa solo il modello configurato {provider.config.model}. Nessuna azione esterna. "
        "Non creare embedding, non usare reranker remoti o HyDE. Nessuna informazione manca sul pubblico. "
    )
    if identifier == "create":
        goal += "Crea da zero una pipeline semplice, stateless, per parametri e procedure dei runbook."
        constraints += "Non serve memoria; mantieni il percorso più semplice sufficiente."
    elif identifier == "improve":
        for node in base["nodes"]:
            if node["type"] in {"retrieve", "context"}:
                node["parameters"].update(top_k=1, context_tokens=128)
        goal += (
            "Migliora la pipeline attuale: deve rispondere anche collegando dipendenze "
            "e ownership fra documenti. Valuta GraphRAG rispetto alla ricerca lessicale "
            "usando le prove, senza presumerne la superiorità."
        )
        constraints += "Puoi riusare il knowledge graph locale esistente. Conserva le citazioni."
    else:
        goal += (
            "Crea un agente conversazionale con memoria a finestra e strumenti locali "
            "di ricerca e calcolatrice. Deve ricordare il servizio a cui si riferisce "
            "il turno precedente, isolare sessioni e calcolare somme. Configura esplicitamente "
            "memoria, prompt e collegamenti ai tool, con massimo tre passi per domanda."
        )
        constraints += (
            "Solo tool incorporati; niente endpoint o MCP esterni. Nessuna memoria globale fra chat."
        )
    body = {
        "name": f"Novera evaluation — {identifier}",
        "index_id": index.id,
        "dataset_id": dataset["id"],
        "mode": "improve" if identifier == "improve" else "create",
        "graph": base if identifier != "create" else None,
        "goal": goal,
        "constraints": constraints,
        "evaluate": identifier != "memory",
        "prepare_resources": True,
        "objective": "context_evidence_recall",
        "max_dev_questions": 8,
        "max_candidates": 2,
        "max_rounds": 2,
        "discussion_rounds": 1,
        "max_api_calls": 8 if identifier == "create" else 96,
        "max_estimated_tokens": 2800000,
        "max_tool_calls": 80,
        "max_query_calls": 20,
        "max_query_tokens": 300000,
    }
    previous_export = output / identifier / "consultation.json"
    if reuse and previous_export.exists():
        previous = json.loads(previous_export.read_text(encoding="utf-8"))
        if previous["request"]["goal"] != goal or previous["request"]["dataset_id"] != dataset["id"]:
            raise ValueError("La consulenza salvata appartiene a una richiesta o dataset diverso")
        job_id = previous["id"]
    else:
        response = client.post("/api/advisor/jobs", json=body)
        response.raise_for_status()
        job_id = response.json()["id"]
    job = wait(client, job_id)
    recovery = None
    if reuse and job["status"] == "failed" and job["report"].get("build_pending"):
        response = client.post(
            f"/api/advisor/jobs/{job_id}/resume",
            json={
                "max_query_calls": 20,
                "retry_uncertain": True,
            },
        )
        response.raise_for_status()
        recovery = {
            "query_call_limit_increased_to": 20,
            "reason": "Explicit budget for resuming a draft build",
        }
        job = wait(client, job_id)
    if job["status"] == "budget_limited" and identifier == "create":
        before = provider.reserved
        restored = TestClient(
            create_app(
                store.root,
                counter=app.state.advisor.counter(),
                generator=provider,
                task_generator=provider,
                judge_generator=provider,
            )
        )
        result = restored.post(
            f"/api/advisor/jobs/{job_id}/resume", json={"max_api_calls": 96, "retry_uncertain": True}
        )
        result.raise_for_status()
        recovery = {"interrupted_at_calls": job["budget"]["calls"], "provider_calls_before_resume": before}
        client, job = restored, wait(restored, job_id)
    exported = client.get(f"/api/advisor/jobs/{job_id}/export").json()
    write_json(output / identifier / "consultation.json", exported)
    export_proposals(store.root / "advisor.sqlite3", job_id, output / identifier / "model-proposals.json")
    result = {
        "scenario": identifier,
        "job_id": job_id,
        "status": job["status"],
        "error": job["report"].get("error"),
        "request": body,
        "audit": audit(job, exported, provider),
        "recovery": recovery,
        "baseline_graph": base,
        "dev": job["report"].get("dev"),
        "holdout": job["report"].get("test_verification"),
    }
    if not job["report"].get("ready"):
        write_json(output / identifier / "result.json", result)
        return result
    # Build every verified proposal, then select using dev only. Test never selects a proposal.
    built = {}
    for candidate in job["report"]["bundle"]["candidates"]:
        if job["status"] != "completed":
            result["build_error"] = job["report"].get("error")
            break
        validation = next(v for v in job["report"]["validation"] if v["id"] == candidate["id"])
        if not validation["structural"] or candidate["capability_gaps"]:
            continue
        response = client.post(
            f"/api/advisor/jobs/{job_id}/build",
            json={"candidate_id": candidate["id"], "prepare_resources": True},
        )
        response.raise_for_status()
        job = wait(client, job_id)
        if job["status"] != "completed":
            result["build_error"] = job["report"].get("error")
            break
        draft = job["report"]["built"][candidate["id"]]
        built[candidate["id"]] = draft
        write_json(output / identifier / f"graph-{candidate['id']}.json", draft["graph"])
    selected = job["report"].get("selected_id")
    result.update(selected=selected, built=built, active_index_preserved=store.load_index().id == index.id)
    if selected not in built:
        candidate = next(c for c in job["report"]["bundle"]["candidates"] if c["id"] == selected)
        if (
            candidate["resources"]
            or candidate["capability_gaps"]
            or not benchmark_allowed(Graph.model_validate(candidate["graph"]))
        ):
            write_json(output / identifier / "result.json", result)
            return result
        graph = candidate["graph"]
        result["measurement_scope"] = "unbuilt_candidate_only_after_failed_functional_probe"
        write_json(output / identifier / "graph-unbuilt-candidate.json", graph)
    else:
        graph = built[selected]["graph"]
        result["measurement_scope"] = "built_draft"
    write_json(output / identifier / "result.json", result)
    test = [q for q in dataset["questions"] if q["split"] == evaluation_split]
    result["evaluation_split"] = evaluation_split
    oracle = json.loads((DATA / "oracle.json").read_text(encoding="utf-8"))
    if identifier != "memory":
        result["retrieval_baseline"] = measure(client, index, store, base, test, oracle)
        result["retrieval_selected"] = measure(client, index, store, graph, test, oracle)
    # Frozen balanced sample: one per category, then a second direct question. Same sample for both graphs.
    sample, categories = [], set()
    for item in test:
        if item["category"] not in categories or (item["category"] == "direct" and len(sample) >= 5):
            sample.append(item)
            categories.add(item["category"])
        if len(sample) == answer_limit:
            break
    if benchmark_allowed(Graph.model_validate(graph)):
        result["answers_baseline"] = measure(client, index, store, base, sample, oracle, provider)
        result["answers_selected"] = measure(client, index, store, graph, sample, oracle, provider)
    if identifier == "memory":
        turns = []
        for conversation in json.loads((DATA / "conversations.json").read_text(encoding="utf-8")):
            session = store.create_conversation(
                index.id, "Synthetic " + conversation["id"], {"strategy": "window"}
            )
            for turn in conversation["turns"]:
                run = ask(client, index, graph, turn["question"], generate=True, conversation=session)
                answer = run.get("answer") or {}
                turns.append(
                    {
                        "session": conversation["id"],
                        "question": turn["question"],
                        "status": run["status"],
                        "answer": answer.get("text"),
                        "run_id": run.get("run_id"),
                        "error": run.get("error"),
                        "passed": expected_facts(
                            answer.get("text", ""), [[term] for term in turn["required"]]
                        ),
                    }
                )
                session = store.load_conversation(session["id"])
        result["conversations"] = turns
        result["calculator"] = ask(
            client,
            index,
            graph,
            "Usa la calcolatrice per calcolare 173 + 289. Non servono fonti per questo calcolo.",
            generate=True,
        )
    result["persisted_graph_matches"] = (
        store.load_graph(built[selected]["id"])["graph"] == graph if selected in built else False
    )
    other = TestClient(create_app(store.root.parent / "other-account", counter=app.state.advisor.counter()))
    result["account_private"] = other.get(f"/api/advisor/jobs/{job_id}").status_code == 404
    exported = client.get(f"/api/advisor/jobs/{job_id}/export").json()
    write_json(output / identifier / "consultation.json", exported)
    write_json(output / identifier / "result.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument(
        "--reuse-jobs", action="store_true", help="Reuse existing consultations; repeat only measurements"
    )
    parser.add_argument("--scenario", choices=["all", "create", "improve", "memory"], default="all")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--workspace", type=Path, default=Path(".cache/advisor-evaluation-v1"))
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    store, counter, index, dataset = prepare(args.workspace)
    write_json(
        args.output / "dataset-validation.json",
        {
            "index_id": index.id,
            "dataset_id": dataset["id"],
            "documents": len(index.documents),
            "chunks": len(index.chunks),
            "questions": len(dataset["questions"]),
            "dev": sum(q["split"] == "dev" for q in dataset["questions"]),
            "test": sum(q["split"] == "test" for q in dataset["questions"]),
            "all_sources_valid": True,
        },
    )
    if not args.live:
        # Cancellation is tested while the worker is queued. Inject a refusing provider
        # so the API need not require a real key just to enqueue that offline control.
        offline = NoInference()
        app = create_app(
            store.root,
            counter=counter,
            generator=offline,
            task_generator=offline,
            judge_generator=offline,
        )
        checks = control_checks(TestClient(app), app, index, store)
        write_json(args.output / "controls.json", checks)
        if not all(checks.values()):
            raise AssertionError("Controlli di arresto o isolamento non superati")
        print(
            "Dataset importato e annotazioni verificate; nessuna chiamata remota. "
            "Usare --live per il consulente."
        )
        return
    load_dotenv(override=False)
    config = LLMConfig.from_env().model_copy(update={"timeout_seconds": 120, "max_total_tokens": 120000})
    runtime = {
        "OPENROUTER_API_KEY": config.api_key.get_secret_value(),
        "RAG_LLM_MODEL": config.model,
        "RAG_LLM_MAX_TOTAL_TOKENS": "120000",
        "RAG_LLM_TIMEOUT_SECONDS": "120",
    }
    provider = LiveProvider(
        config,
        [q["question"] for q in dataset["questions"] if q["split"] == "test"],
        args.output / "provider-calls.json",
    )
    token = settings.set(runtime)
    try:
        # A real deterministic GraphRAG resource is available; its co-occurrences are not semantic truth.
        job_id = hashlib.sha256(index.id.encode()).hexdigest()[:32]
        store.save_knowledge_job(
            {
                "job_id": job_id,
                "status": "pending",
                "phase": "pending",
                "created_at": "synthetic-eval",
                "ledger": {"calls": []},
            }
        )
        build_knowledge(
            index,
            BuildConfig(method="cooccurrence", term_mode="capitalized", summary_mode="extractive"),
            store,
            job_id=job_id,
            activate=False,
            max_calls=1,
            max_tokens=10000,
        )
        app = create_app(
            store.root, counter=counter, generator=provider, task_generator=provider, judge_generator=provider
        )
        client, results = TestClient(app), []
        for name in ["create", "improve", "memory"] if args.scenario == "all" else [args.scenario]:
            print(json.dumps({"scenario_started": name, "model": config.model}), flush=True)
            try:
                results.append(
                    scenario(
                        name, client, app, index, dataset, provider, args.output, store, reuse=args.reuse_jobs
                    )
                )
            except Exception as error:
                path = args.output / name / "result.json"
                partial = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
                result = {**partial, "scenario": name, "status": "evaluation_failed", "error": str(error)}
                write_json(args.output / name / "result.json", result)
                results.append(result)
        # A focused recovery preserves the reports of the other scenarios.
        results = [
            json.loads(p.read_text(encoding="utf-8")) for p in sorted(args.output.glob("*/result.json"))
        ]
        calls = provider.calls
        costs = [c.get("cost") for c in calls]
        summary = {
            "synthetic": True,
            "model": config.model,
            "scenarios": [
                {
                    k: v
                    for k, v in r.items()
                    if k
                    not in {
                        "request",
                        "baseline_graph",
                        "built",
                        "dev",
                        "holdout",
                        "retrieval_baseline",
                        "retrieval_selected",
                        "answers_baseline",
                        "answers_selected",
                        "calculator",
                    }
                }
                | {
                    k: r[k]["summary"]
                    for k in (
                        "retrieval_baseline",
                        "retrieval_selected",
                        "answers_baseline",
                        "answers_selected",
                    )
                    if k in r
                }
                for r in results
            ],
            "provider_calls": len(calls),
            "reported_cost_usd": sum(costs) if costs and all(c is not None for c in costs) else None,
            "holdout_leaks": provider.leaks,
            "human_reviewed_dataset": False,
            "judge_note": "Independent calls and reference rubric, using the same model family; "
            "potential shared bias.",
        }
        write_json(args.output / "summary.json", summary)
        print(json.dumps(summary, ensure_ascii=False), flush=True)
    finally:
        settings.reset(token)


if __name__ == "__main__":
    main()
