"""Lightweight workspace-scoped async job runner with cooperative cancellation and boot-id reconciliation."""

from __future__ import annotations

import copy
import json
import logging
import threading
from collections.abc import Callable, Iterable
from contextvars import copy_context
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated, Any
from uuid import uuid4

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import Field

from raglab.i18n import tr
from raglab.locks import ResourceLockRegistry
from raglab.progress import ExecutionCancelledError
from raglab.storage import Store, write_json

log = logging.getLogger(__name__)
JobIdentifier = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]


class JobError(Exception):
    """Domain error carrying the HTTP status code for synchronous callers."""

    def __init__(self, detail: str, status_code: int = 422):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


class JobCancelledResult(ExecutionCancelledError):
    """Cooperative cancellation that also preserves a structured result payload."""

    def __init__(self, message: str, result: Any = None):
        super().__init__(message)
        self.result = result


@dataclass
class _JobEntry:
    job_id: str
    record: dict[str, Any]
    lock: threading.Lock = field(default_factory=threading.Lock)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    done_event: threading.Event = field(default_factory=threading.Event)
    on_cancel: Callable[[], None] | None = None


class JobContext:
    """Execution context passed to background job workers."""

    def __init__(self, manager: JobManager, entry: _JobEntry):
        self._manager = manager
        self._entry = entry
        self.job_id = entry.job_id
        self.cancel_event = entry.cancel_event

    def is_cancelled(self) -> bool:
        return self.cancel_event.is_set()

    def check_cancelled(self) -> None:
        if self.cancel_event.is_set():
            raise ExecutionCancelledError(
                tr("Operazione annullata dall'utente", "Operation cancelled by user")
            )

    def update_progress(self, **fields: Any) -> None:
        with self._entry.lock:
            progress = dict(self._entry.record.get("progress") or {})
            progress.update(fields)
            self._entry.record["progress"] = progress
            self._entry.record["updated_at"] = datetime.now(UTC).isoformat()
            snapshot = copy.deepcopy(self._entry.record)
        self._manager._persist(snapshot)


class JobHandle:
    """Handle returned by `JobManager.submit` for polling or synchronous waiting."""

    def __init__(self, entry: _JobEntry):
        self._entry = entry
        self.job_id = entry.job_id

    def snapshot(self) -> dict[str, Any]:
        with self._entry.lock:
            return copy.deepcopy(self._entry.record)

    def wait(self, timeout: float | None = None) -> dict[str, Any]:
        self._entry.done_event.wait(timeout)
        return self.snapshot()


def respond(handle: JobHandle, *, background: bool, default_error_status: int = 422) -> Any:
    """Return 202 snapshot when `background=True`, or block and return the legacy sync response."""
    if background:
        return JSONResponse(status_code=202, content=handle.snapshot())
    final = handle.wait()
    status = final["status"]
    if status == "completed":
        return final["result"]
    if status == "cancelled":
        if final.get("result") is not None:
            return final["result"]
        raise HTTPException(
            409,
            final.get("error") or tr("Operazione annullata dall'utente", "Operation cancelled by user"),
        )
    raise HTTPException(
        final.get("status_code") or default_error_status,
        final.get("error") or tr("Operazione fallita", "Operation failed"),
    )


class JobManager:
    """Per-workspace async job manager with boot-id startup reconciliation."""

    def __init__(self, store: Store, boot_id: str | None = None):
        self.store = store
        self.boot_id = boot_id or uuid4().hex
        self.directory = store.root / "jobs"
        self.directory.mkdir(parents=True, exist_ok=True)
        self._guard = threading.Lock()
        self._handles: dict[str, _JobEntry] = {}
        self.reconcile()

    def _path(self, job_id: str):
        return self.directory / f"{job_id}.json"

    def _persist(self, record: dict[str, Any]) -> None:
        write_json(self._path(record["job_id"]), record)

    def reconcile(self) -> None:
        """Mark stale `running` jobs from previous boots as `interrupted`, ignoring corrupted files."""
        now = datetime.now(UTC).isoformat()
        for path in self.directory.glob("*.json"):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, UnicodeDecodeError):
                log.warning("File job corrotto ignorato all'avvio: %s", path.name)
                continue
            if not isinstance(raw, dict) or not raw.get("job_id"):
                continue
            if raw.get("status") == "running" and raw.get("owner_boot_id") != self.boot_id:
                raw.update(
                    status="interrupted",
                    error=tr(
                        "Server riavviato durante l'esecuzione del job",
                        "Server restarted while job was running",
                    ),
                    updated_at=now,
                    finished_at=now,
                )
                try:
                    write_json(path, raw)
                except OSError:
                    log.warning("Impossibile aggiornare job interrotto %s", path.name)

    def submit(
        self,
        kind: str,
        work: Callable[[JobContext], Any],
        *,
        job_id: str | None = None,
        locks: ResourceLockRegistry | None = None,
        lock_keys: Iterable[str] = (),
        busy_message: str | None = None,
        initial_progress: dict[str, Any] | None = None,
        on_cancel: Callable[[], None] | None = None,
    ) -> JobHandle:
        if busy_message is None:
            busy_message = tr("Un'operazione è già in corso", "An operation is already running")
        keys = list(lock_keys)
        acquired: list[str] = []
        if locks is not None and keys:
            maybe_acquired = locks.try_acquire_many(keys)
            if maybe_acquired is None:
                raise HTTPException(409, busy_message)
            acquired = maybe_acquired

        identifier = job_id or uuid4().hex
        now = datetime.now(UTC).isoformat()
        record: dict[str, Any] = {
            "job_id": identifier,
            "kind": kind,
            "status": "running",
            "owner_boot_id": self.boot_id,
            "created_at": now,
            "updated_at": now,
            "finished_at": None,
            "progress": dict(initial_progress or {}),
            "result": None,
            "error": None,
            "status_code": None,
        }
        entry = _JobEntry(job_id=identifier, record=record, on_cancel=on_cancel)
        try:
            self._persist(record)
        except Exception:
            if locks is not None and acquired:
                locks.release_many(acquired)
            raise

        with self._guard:
            self._handles[identifier] = entry
            for old_id in list(self._handles)[:-50]:
                old_entry = self._handles[old_id]
                if old_entry.done_event.is_set():
                    del self._handles[old_id]

        ctx = JobContext(self, entry)
        captured = copy_context()

        def run_worker() -> None:
            final_updates: dict[str, Any]
            try:
                ctx.check_cancelled()
                result = work(ctx)
                final_updates = {"status": "completed", "result": result, "error": None, "status_code": None}
            except JobCancelledResult as error:
                final_updates = {
                    "status": "cancelled",
                    "result": error.result,
                    "error": str(error),
                    "status_code": None,
                }
            except ExecutionCancelledError as error:
                final_updates = {"status": "cancelled", "error": str(error), "status_code": None}
            except HTTPException as error:
                final_updates = {
                    "status": "failed",
                    "error": str(error.detail),
                    "status_code": error.status_code,
                }
            except JobError as error:
                final_updates = {"status": "failed", "error": error.detail, "status_code": error.status_code}
            except Exception as error:
                final_updates = {"status": "failed", "error": str(error), "status_code": 422}
            finally:
                pass

            finished_at = datetime.now(UTC).isoformat()
            with entry.lock:
                snapshot = copy.deepcopy(entry.record)
                snapshot.update(final_updates, updated_at=finished_at, finished_at=finished_at)
            try:
                self._persist(snapshot)
            finally:
                if locks is not None and acquired:
                    locks.release_many(acquired)
                with entry.lock:
                    entry.record.update(final_updates, updated_at=finished_at, finished_at=finished_at)
                    entry.done_event.set()

        threading.Thread(
            target=lambda: captured.run(run_worker),
            daemon=True,
            name=f"job-{kind}-{identifier[:8]}",
        ).start()
        return JobHandle(entry)

    def get(self, job_id: str) -> dict[str, Any]:
        if len(job_id) != 32 or any(c not in "0123456789abcdef" for c in job_id):
            raise HTTPException(404, tr("Job non trovato", "Job not found"))
        with self._guard:
            entry = self._handles.get(job_id)
        if entry is not None:
            with entry.lock:
                return copy.deepcopy(entry.record)
        path = self._path(job_id)
        if not path.is_file():
            raise HTTPException(
                404, tr("Job non presente in questo workspace", "Job not found in this workspace")
            )
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            raise HTTPException(
                404, tr("Job corrotto o illeggibile", "Job corrupted or unreadable")
            ) from None
        if not isinstance(raw, dict):
            raise HTTPException(404, tr("Job non valido", "Invalid job"))
        return raw

    def list(
        self, *, status: str | None = None, kind: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        records: dict[str, dict[str, Any]] = {}
        for path in self.directory.glob("*.json"):
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError, UnicodeDecodeError):
                continue
            if isinstance(raw, dict) and raw.get("job_id"):
                records[raw["job_id"]] = raw
        with self._guard:
            active_entries = list(self._handles.values())
        for entry in active_entries:
            with entry.lock:
                records[entry.job_id] = copy.deepcopy(entry.record)
        items = list(records.values())
        if status is not None:
            items = [item for item in items if item.get("status") == status]
        if kind is not None:
            items = [item for item in items if item.get("kind") == kind]
        items.sort(key=lambda item: item.get("created_at") or "", reverse=True)
        return items[:limit]

    def cancel(self, job_id: str) -> dict[str, Any]:
        if len(job_id) != 32 or any(c not in "0123456789abcdef" for c in job_id):
            raise HTTPException(404, tr("Job non trovato", "Job not found"))
        with self._guard:
            entry = self._handles.get(job_id)
        if entry is None:
            existing = self.get(job_id)
            raise HTTPException(
                409,
                tr(
                    f"Job già terminato ({existing.get('status')})",
                    f"Job already finished ({existing.get('status')})",
                ),
            )
        with entry.lock:
            current_status = entry.record["status"]
            if current_status != "running":
                raise HTTPException(
                    409,
                    tr(
                        f"Job già terminato ({current_status})",
                        f"Job already finished ({current_status})",
                    ),
                )
            entry.cancel_event.set()
            on_cancel = entry.on_cancel
        if on_cancel is not None:
            on_cancel()
        return {"job_id": job_id, "cancel_requested": True, "status": current_status}

    def mark_cancelled(self, job_id: str) -> None:
        """Signal cooperative cancellation if a job is currently tracked in memory."""
        with self._guard:
            entry = self._handles.get(job_id)
        if entry is not None:
            entry.cancel_event.set()


def install(app, manager: JobManager) -> None:
    """Register `/api/jobs` listing, polling, and cancellation endpoints."""

    @app.get("/api/jobs")
    def list_jobs(status: str | None = None, kind: str | None = None):
        return manager.list(status=status, kind=kind)

    @app.get("/api/jobs/{job_id}")
    def get_job(job_id: JobIdentifier):
        return manager.get(job_id)

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel_job(job_id: JobIdentifier):
        return manager.cancel(job_id)
