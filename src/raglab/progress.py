"""Account-scoped live execution events; no prompts or credentials in event messages."""

import json
import threading
from contextvars import ContextVar, copy_context
from datetime import UTC, datetime
from uuid import uuid4

from fastapi import HTTPException
from fastapi.responses import FileResponse

from raglab.i18n import tr

current = ContextVar("raglab_progress", default=None)


class ExecutionCancelledError(Exception):
    """Raised cooperatively when a live execution or job is cancelled."""


def emit(kind, **data):
    job = current.get()
    if job is not None:
        with job["lock"]:
            event = {
                "sequence": len(job["events"]) + 1,
                "timestamp": datetime.now(UTC).isoformat(),
                "kind": kind,
                **data,
            }
            job["events"].append(event)
            with job["path"].open("a", encoding="utf-8") as output:
                output.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")


def checkpoint():
    job = current.get()
    if job is not None and job["cancel"].is_set():
        raise ExecutionCancelledError(
            tr(
                "Esecuzione interrotta dall’utente prima dell’azione successiva",
                "Execution cancelled by user before the next step",
            )
        )


def install(app, store, ask, request_model):
    jobs, guard = {}, threading.Lock()

    @app.post("/api/executions")
    def start(body: request_model):
        with guard:
            if any(j["status"] == "running" for j in jobs.values()):
                raise HTTPException(
                    409, tr("Un’esecuzione è già in corso", "An execution is already running")
                )
            identifier = uuid4().hex
            directory = store.root / "execution-events"
            directory.mkdir(exist_ok=True)
            job = {
                "id": identifier,
                "events": [],
                "status": "running",
                "result": None,
                "error": None,
                "lock": threading.Lock(),
                "cancel": threading.Event(),
                "path": directory / f"{identifier}.jsonl",
            }
            jobs[identifier] = job
            for old in list(jobs)[:-20]:
                if jobs[old]["status"] != "running":
                    del jobs[old]
        context = copy_context()

        def run():
            token = current.set(job)
            try:
                emit("execution_started")
                result = ask(body)
                final_status = result.get("status", "completed")
                if final_status == "cancelled":
                    emit("execution_finished", status="cancelled", run_id=result["run_id"])
                    with job["lock"]:
                        job.update(result=result, status="cancelled", error=result.get("error"))
                else:
                    emit("execution_finished", status=final_status, run_id=result["run_id"])
                    with job["lock"]:
                        job.update(result=result, status="completed")
            except ExecutionCancelledError as error:
                message = str(error)
                emit("execution_finished", status="cancelled", error=message)
                with job["lock"]:
                    job.update(status="cancelled", error=message)
            except Exception as error:
                message = str(getattr(error, "detail", error))
                emit("execution_failed", error=message)
                with job["lock"]:
                    job.update(status="failed", error=message)
            finally:
                current.reset(token)

        threading.Thread(target=lambda: context.run(run), daemon=True).start()
        return {"id": identifier}

    def find(identifier):
        with guard:
            if identifier not in jobs:
                raise HTTPException(
                    404,
                    tr(
                        "Esecuzione non presente in questo workspace o server riavviato",
                        "Execution not found in this workspace or server restarted",
                    ),
                )
            return jobs[identifier]

    @app.get("/api/executions/active")
    def active_execution():
        with guard:
            active_id = next(
                (j["id"] for j in reversed(list(jobs.values())) if j["status"] == "running"), None
            )
            return {"active_id": active_id}

    @app.get("/api/executions/{identifier}")
    def poll(identifier: str, after: int = 0):
        job = find(identifier)
        with job["lock"]:
            return {
                "id": identifier,
                "status": job["status"],
                "events": job["events"][max(0, after) :],
                "result": job["result"],
                "error": job["error"],
            }

    @app.post("/api/executions/{identifier}/cancel")
    def cancel(identifier: str):
        find(identifier)["cancel"].set()
        return {"cancel_requested": True}

    @app.get("/api/executions/{identifier}/logs")
    def logs(identifier: str):
        if len(identifier) != 32 or any(c not in "0123456789abcdef" for c in identifier):
            raise HTTPException(404, tr("Registro non presente", "Log not found"))
        path = store.root / "execution-events" / f"{identifier}.jsonl"
        if not path.is_file():
            raise HTTPException(
                404, tr("Registro non presente in questo workspace", "Log not found in this workspace")
            )
        return FileResponse(path, media_type="application/x-ndjson", filename=f"trace-{identifier}.jsonl")
