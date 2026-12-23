"""Private adviser API, durable checkpoint recovery, cooperative stop and deterministic drafts."""

import json
import threading
from contextvars import copy_context
from typing import Literal

from fastapi import HTTPException
from fastapi.responses import Response
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command
from pydantic import Field

from raglab.advisor.compiler import compile_pipeline_design, save_verified, verify_snapshot
from raglab.advisor.models import AdvisorRequest, get_role_labels
from raglab.advisor.runtime import Context
from raglab.advisor.storage import BudgetExceeded, Repository
from raglab.advisor.tools import definitions
from raglab.advisor.workflow import build
from raglab.generation import LLMConfig
from raglab.i18n import tr
from raglab.models import Contract, digest
from raglab.observability import traced
from raglab.runtime import settings


class ResumeRequest(Contract):
    answer: str | None = Field(default=None, max_length=10000)
    retry_uncertain: bool = False
    max_api_calls: int | None = Field(default=None, ge=8, le=300)
    max_estimated_tokens: int | None = Field(default=None, ge=10000, le=10000000)
    max_query_calls: int | None = Field(default=None, ge=1, le=30)
    max_query_tokens: int | None = Field(default=None, ge=1000, le=500000)


class BuildRequest(Contract):
    candidate_id: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_-]{0,49}$")
    prepare_resources: bool = False


class Manager:
    def __init__(self, store, active, counter, **providers):
        self.repo, self.active, self.counter = Repository(store), active, counter
        self.providers = providers
        self.guard, self.threads = threading.Lock(), {}
        self.checkpoint_path = store.root / "advisor-checkpoints.sqlite3"

    def context(self, identifier):
        raw = self.repo.get(identifier)["request"]
        # Jobs created before model policies keep their original model resolution.
        body = AdvisorRequest.model_validate({"model_policy": None, **raw})
        return Context(self.repo, identifier, body, self.counter(), settings.get(), **self.providers)

    def launch(self, identifier, *, answer=None, constructing=None):
        with self.guard:
            if identifier in self.threads and self.threads[identifier].is_alive():
                raise ValueError(tr("Consulenza già in esecuzione", "Consultation already running"))
            self.repo.update(identifier, status="pending", cancel=False)
            captured = copy_context()

            def work():
                acquired = False
                try:
                    while not acquired:
                        self.repo.reserve(identifier)
                        acquired = self.active.acquire(timeout=0.5)
                    context = self.context(identifier)
                    self.repo.update(identifier, status="building" if constructing else "running")
                    with context.activated():
                        if constructing:
                            self.construct(context, constructing)
                        else:
                            self.run(context, answer)
                except Exception as error:
                    job = self.repo.get(identifier)
                    status = (
                        "cancelled"
                        if job["cancel"]
                        else "budget_limited"
                        if isinstance(error, BudgetExceeded)
                        else "failed"
                    )
                    report = {**job["report"], "error": str(error)[:2500]}
                    self.repo.update(identifier, status=status, report=report)
                    self.repo.event(identifier, "execution_stopped", status=status, error=str(error)[:2000])
                finally:
                    if acquired:
                        self.active.release()

            thread = threading.Thread(
                target=lambda: captured.run(work), daemon=True, name="advisor-" + identifier[:8]
            )
            self.threads[identifier] = thread
            thread.start()

    @traced("consulente")
    def run(self, context, answer):
        config = {
            "configurable": {"thread_id": context.identifier},
            "recursion_limit": 150,
            "max_concurrency": 3,
        }
        with SqliteSaver.from_conn_string(str(self.checkpoint_path)) as saver:
            graph = build(context).compile(checkpointer=saver)
            previous = graph.get_state(config)
            invocation = Command(resume=answer) if answer is not None else None if previous.values else {}
            for value in graph.stream(invocation, config, stream_mode="values"):
                if "__interrupt__" not in value:
                    self.repo.update(context.identifier, report=value)
            current = graph.get_state(config)
            interrupts = [i.value for task in current.tasks for i in task.interrupts]
            report = dict(current.values)
            if interrupts:
                report["questions"] = [q for event in interrupts for q in event.get("questions", [])]
                self.repo.update(context.identifier, status="waiting_input", report=report)
                self.repo.event(context.identifier, "clarification_requested", questions=report["questions"])
            else:
                status = (
                    "completed"
                    if report.get("ready") or context.body.mode in {"explain", "design"}
                    else "incomplete"
                )
                self.repo.update(context.identifier, status=status, report=report)
                self.repo.event(context.identifier, "consultation_finished", status=status)

    def construct(self, context, candidate_id):
        if context.body.mode == "design":
            raise ValueError(
                tr(
                    "Valuta prima il progetto teorico; la conversione in Flowgraph è separata",
                    "Review the conceptual design first; Flowgraph conversion is a separate step",
                )
            )
        job = self.repo.get(context.identifier)
        report = job["report"]
        if not report.get("ready"):
            raise ValueError(
                tr(
                    "La proposta deve superare critica e verifica prima della costruzione",
                    "The proposal must pass critique and verification before building",
                )
            )
        candidates = report.get("bundle", {}).get("candidates", [])
        candidate = next((c for c in candidates if c["id"] == candidate_id), None)
        valid = next((v for v in report.get("validation", []) if v["id"] == candidate_id), {})
        if candidate is None or not valid.get("structural") or valid.get("capability_gaps"):
            raise ValueError(tr("Candidato non verificato", "Unverified candidate"))
        result = save_verified(candidate, context, report["snapshot"])
        report["built"] = {**report.get("built", {}), candidate_id: result}
        report.pop("build_pending", None)
        report.pop("error", None)
        self.repo.update(context.identifier, status="completed", report=report)
        self.repo.event(
            context.identifier,
            "draft_built",
            candidate_id=candidate_id,
            graph_id=result["id"],
            post_validation=result["post_validation"],
        )


def install(app, store, active, counter, **providers):
    manager = Manager(store, active, counter, **providers)
    app.state.advisor = manager

    def job(identifier):
        try:
            return manager.repo.get(identifier)
        except ValueError as error:
            raise HTTPException(404, str(error)) from None

    @app.get("/api/advisor/catalog")
    def catalog(locale: Literal["en", "it"] | None = None):
        role_labels = get_role_labels(locale)
        return {
            "engine": "langgraph",
            "default_model_policy": AdvisorRequest.model_fields["model_policy"]
            .default_factory()
            .model_dump(mode="json"),
            "roles": [
                {
                    "id": role,
                    "label": label,
                    "tools": definitions(role),
                    "design_tools": definitions(role, "design"),
                }
                for role, label in role_labels.items()
            ],
            "default_limits": {
                "max_api_calls": 64,
                "max_estimated_tokens": 10000000,
                "max_tool_calls": 64,
                "max_rounds": 2,
            },
            "probabilities": tr(
                "Stime soggettive non calibrate; distinte dalle misure",
                "Uncalibrated subjective estimates; distinct from measured metrics",
                locale,
            ),
        }

    @app.get("/api/advisor/jobs")
    def list_jobs():
        return [
            {
                "id": value["id"],
                "status": value["status"],
                "created": value["created"],
                "updated": value["updated"],
                "name": value["request"]["name"],
                "index_id": value["request"]["index_id"],
                "budget": value["budget"],
            }
            for value in manager.repo.list()
        ]

    @app.post("/api/advisor/jobs")
    def start(body: AdvisorRequest):
        try:
            index = store.load_index(body.index_id)
            if body.graph:
                body.graph.validate_graph()
            if body.dataset_id:
                from raglab.datasets import load

                load(store, body.dataset_id, index)
            if not providers.get("task_generator"):
                LLMConfig.from_env()
            saved = manager.repo.create(body)
            manager.launch(saved["id"])
            return {"id": saved["id"]}
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.get("/api/advisor/jobs/{identifier}")
    def detail(identifier: str, after: int = 0):
        return {**job(identifier), "events": manager.repo.events(identifier, max(0, after))}

    @app.post("/api/advisor/jobs/{identifier}/cancel")
    def cancel(identifier: str):
        value = job(identifier)
        if value["status"] in {"pending", "running", "building"}:
            manager.repo.update(identifier, cancel=True)
        return {"cancel_requested": True}

    @app.post("/api/advisor/jobs/{identifier}/resume")
    def resume(identifier: str, body: ResumeRequest):
        value = job(identifier)
        if value["status"] in {"running", "building", "pending", "completed", "incomplete"}:
            raise HTTPException(
                409,
                tr(
                    "Questa consulenza non è riprendibile nello stato corrente",
                    "This consultation cannot be resumed in its current state",
                ),
            )
        if value["status"] == "waiting_input" and not body.answer:
            raise HTTPException(
                422,
                tr("Rispondi alle domande dell'analista", "Answer the analyst's questions"),
            )
        request = value["request"]
        for field in ("max_api_calls", "max_estimated_tokens", "max_query_calls", "max_query_tokens"):
            if getattr(body, field) is not None:
                if getattr(body, field) < request[field]:
                    raise HTTPException(
                        422,
                        tr(
                            "In ripresa i limiti possono soltanto aumentare",
                            "Limits can only be increased when resuming",
                        ),
                    )
                request[field] = getattr(body, field)
        manager.repo.update(identifier, request=request)
        if body.retry_uncertain:
            manager.repo.allow_uncertain_retry(identifier)
        try:
            manager.launch(identifier, answer=body.answer, constructing=value["report"].get("build_pending"))
        except ValueError as error:
            raise HTTPException(409, str(error)) from None
        return {"id": identifier}

    @app.post("/api/advisor/jobs/{identifier}/build")
    def construct(identifier: str, body: BuildRequest):
        value = job(identifier)
        if value["request"]["mode"] == "design":
            raise HTTPException(
                409,
                tr(
                    "Il progetto teorico non è ancora un Flowgraph compilato",
                    "The conceptual design has not been compiled into a Flowgraph yet",
                ),
            )
        if value["status"] != "completed" or not value["report"].get("ready"):
            raise HTTPException(409, tr("Attendi una proposta verificata", "Wait for a verified proposal"))
        if body.candidate_id not in {
            c["id"] for c in value["report"].get("bundle", {}).get("candidates", [])
        }:
            raise HTTPException(
                422,
                tr("Candidato non presente nella proposta", "Candidate not found in proposal"),
            )
        validation = next(
            (v for v in value["report"].get("validation", []) if v["id"] == body.candidate_id), {}
        )
        if not validation.get("structural") or validation.get("capability_gaps"):
            raise HTTPException(422, tr("Candidato non verificato", "Unverified candidate"))
        if body.prepare_resources:
            manager.repo.update(identifier, request={**value["request"], "prepare_resources": True})
        manager.repo.update(identifier, report={**value["report"], "build_pending": body.candidate_id})
        try:
            manager.launch(identifier, constructing=body.candidate_id)
        except ValueError as error:
            raise HTTPException(409, str(error)) from None
        return {"id": identifier}

    @app.get("/api/advisor/jobs/{identifier}/design")
    def export_design(identifier: str):
        value = job(identifier)
        report = value["report"]
        if not report.get("pipeline_design"):
            raise HTTPException(
                409,
                tr("Progetto teorico non ancora disponibile", "Conceptual design not available yet"),
            )
        return Response(
            json.dumps(
                {
                    "schema_version": 1,
                    "pipeline_design": report["pipeline_design"],
                    "design_hash": report["design_hash"],
                    "review": report.get("design_review"),
                },
                ensure_ascii=False,
                indent=2,
            ),
            media_type="application/json",
            headers={
                "Content-Disposition": (
                    f'attachment; filename="{tr("progetto-pipeline", "pipeline-design")}'
                    f'-{identifier[:8]}.json"'
                )
            },
        )

    @app.post("/api/advisor/jobs/{identifier}/compile")
    def compile_design(identifier: str):
        with manager.guard:
            value = job(identifier)
            report = value["report"]
            if value["request"]["mode"] != "design" or value["status"] != "completed":
                raise HTTPException(
                    409,
                    tr(
                        "Attendi il completamento del progetto teorico",
                        "Wait for the conceptual design to complete",
                    ),
                )
            if report.get("design_review", {}).get("verdict") != "coherent":
                raise HTTPException(
                    409,
                    tr(
                        "Il progetto deve superare la revisione teorica",
                        "The design must pass conceptual review first",
                    ),
                )
            if digest(report.get("pipeline_design")) != report.get("design_hash"):
                raise HTTPException(
                    409,
                    tr(
                        "Il progetto non coincide con l'impronta revisionata",
                        "Design does not match the reviewed hash",
                    ),
                )
            try:
                context = manager.context(identifier)
                verify_snapshot(report["snapshot"], context.body, context.store)
                if report["snapshot"]["embedding_hash"] != context.embedding_config.semantic_hash():
                    raise ValueError(
                        tr(
                            "Configurazione embedding modificata: avvia una nuova consulenza",
                            "Embedding configuration changed: start a new consultation",
                        )
                    )
                compiled = compile_pipeline_design(
                    report["pipeline_design"],
                    report.get("reports", {}),
                    context,
                    report["profile"]["hash"],
                )
            except ValueError as error:
                manager.repo.event(identifier, "design_compilation_rejected", error=str(error)[:2000])
                raise HTTPException(422, str(error)) from None
            manager.repo.update(identifier, report={**report, "compilation": compiled})
            manager.repo.event(
                identifier,
                "design_compiled",
                graph_hash=compiled["validation"]["graph_hash"],
                can_run=compiled["validation"]["can_run"],
                quality_measured=False,
            )
            return compiled

    @app.get("/api/advisor/jobs/{identifier}/compilation")
    def export_compilation(identifier: str):
        value = job(identifier)
        compiled = value["report"].get("compilation")
        if not compiled:
            raise HTTPException(409, tr("Progetto non ancora compilato", "Design has not been compiled yet"))
        return Response(
            json.dumps(compiled, ensure_ascii=False, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="flowgraph-{identifier[:8]}.json"'},
        )

    @app.get("/api/advisor/jobs/{identifier}/export")
    def export(identifier: str):
        value = job(identifier)
        with manager.repo.db() as db:
            rows = db.execute(
                "SELECT sequence,payload FROM events WHERE job_id=? ORDER BY sequence", (identifier,)
            ).fetchall()
        value["events"] = [{**json.loads(row["payload"]), "sequence": row["sequence"]} for row in rows]
        return Response(
            json.dumps(value, ensure_ascii=False, indent=2),
            media_type="application/json",
            headers={
                "Content-Disposition": (
                    f'attachment; filename="{tr("consulente", "advisor")}-{identifier[:8]}.json"'
                )
            },
        )

    return manager
