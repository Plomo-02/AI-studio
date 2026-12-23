"""Upload, piano gratuito, parsing esplicito e indicizzazione di documenti personali."""

from __future__ import annotations

import json
import time
from typing import Annotated
from uuid import uuid4

from fastapi import File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import ValidationError

from raglab.i18n import tr
from raglab.ingestion_service import (
    HashId,
    Identifier,
    ImportUrlRequest,
    IndexRequest,
    IngestionPipeline,
    IngestionPipelineUpsert,
    ParseRequest,
    QuickIndexRequest,
    ReparseRequest,
    compute_parse_plan,
    create_import_from_files,
    create_import_from_url,
    import_dir,
    import_path,
    load_import_job,
    perform_index,
    perform_parse,
    resolve_parse_request,
    run_quick_index,
    sanitize_upload_path,
)
from raglab.jobs import JobError, JobManager, respond
from raglab.parsing import DOCUMENT_SUFFIXES, MAX_FILE_BYTES
from raglab.pdf_models import ParseConfig, ParsingDefaults
from raglab.storage import ResourceNotFoundError, write_json

__all__ = [
    "HashId",
    "Identifier",
    "ImportUrlRequest",
    "IndexRequest",
    "IngestionPipeline",
    "IngestionPipelineUpsert",
    "ParseRequest",
    "QuickIndexRequest",
    "ReparseRequest",
    "install",
    "sanitize_upload_path",
]


def install(app, store, locks, counter, parser=None, *, jobs=None, generator=None):
    jobs = jobs or JobManager(store)
    directory = import_dir(store)

    def path(identifier):
        return import_path(store, identifier)

    def load(identifier):
        try:
            return load_import_job(store, identifier)
        except ResourceNotFoundError:
            raise HTTPException(
                404,
                tr("Importazione non presente nel tuo workspace", "Import not found in your workspace"),
            ) from None

    @app.post("/api/documents/reparse")
    def reparse(body: ReparseRequest):
        try:
            index = store.load_index(body.index_id)
            names = set(body.document_names)
            if names - {d.name for d in index.documents}:
                raise ValueError(
                    tr("Documento non presente nel tuo indice", "Document not found in your index")
                )
            documents = [d for d in index.documents if not names or d.name in names]
            if not 1 <= len(documents) <= 100:
                raise ValueError(tr("Selezionare da 1 a 100 documenti", "Select 1 to 100 documents"))
            files = [
                {
                    "name": d.name,
                    "raw_hash": d.raw_hash,
                    "bytes": len(store.read_bytes(d.raw_hash)),
                    **({"metadata": d.metadata} if d.metadata else {}),
                }
                for d in documents
            ]
            for document in documents:
                for name, artifact in document.parse_report.get("attachments", {}).items():
                    if not any(f["name"].casefold() == name.casefold() for f in files):
                        files.append(
                            {"name": name, "raw_hash": artifact, "bytes": len(store.read_bytes(artifact))}
                        )
            values = documents[0].parse_report.get("config", {}) if len(documents) == 1 else {}
            config = ParseConfig.model_validate(
                {k: v for k, v in values.items() if k in ParseConfig.model_fields}
            )
            if values.get("tables_enabled") is False:
                config = config.model_copy(update={"markdown_tables": False})
            identifier = uuid4().hex
            job = {
                "id": identifier,
                "files": files,
                "status": "uploaded",
                "created_at": time.time(),
                "source_index_id": index.id,
                "parsing_config": config.model_dump(),
            }
            write_json(path(identifier), job)
            return job
        except (OSError, ValueError) as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/api/documents/upload")
    async def upload(files: Annotated[list[UploadFile], File()]):
        if not 1 <= len(files) <= 100:
            raise HTTPException(422, tr("Caricare da 1 a 100 file", "Upload 1 to 100 files"))
        try:
            collected: list[tuple[str, bytes]] = []
            total = 0
            for file in files:
                raw = await file.read(MAX_FILE_BYTES + 1)
                total += len(raw)
                if not raw or len(raw) > MAX_FILE_BYTES or total > 100 * 1024 * 1024:
                    raise HTTPException(
                        422,
                        tr(
                            "File vuoto o limiti superati: 20 MiB per file, 100 MiB totali",
                            "Empty file or size limit exceeded: 20 MiB per file, 100 MiB total",
                        ),
                    )
                collected.append((file.filename or "", raw))
            try:
                return create_import_from_files(store, collected)
            except ValueError as error:
                raise HTTPException(422, str(error)) from None
        finally:
            for file in files:
                await file.close()

    @app.post("/api/imports/from-url")
    def import_from_url(body: ImportUrlRequest):
        try:
            return create_import_from_url(store, body.url)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.get("/api/imports")
    def list_imports():
        if not directory.exists():
            return []
        return [
            json.loads(p.read_text(encoding="utf-8"))
            for p in sorted(directory.glob("*.json"), reverse=True)[:100]
        ]

    @app.get("/api/imports/{identifier}")
    def get_import(identifier: Identifier):
        job = load(identifier)
        if job.get("document_artifacts"):
            job = {**job, "documents": [store.get_json(h) for h in job["document_artifacts"]]}
        return job

    @app.post("/api/imports/{identifier}/plan")
    def get_plan(identifier: Identifier, body: ParseRequest):
        try:
            return compute_parse_plan(store, load(identifier), body)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/api/imports/{identifier}/parse")
    def execute_parse(identifier: Identifier, body: ParseRequest, background: bool = False):
        import_job = load(identifier)
        resolved = resolve_parse_request(store, import_job, body)
        parse_files = [f for f in import_job["files"] if f["name"].lower().endswith(DOCUMENT_SUFFIXES)]

        handle = jobs.submit(
            "parse",
            lambda ctx: perform_parse(store, identifier, import_job, resolved, parser=parser, ctx=ctx),
            locks=locks,
            lock_keys=(f"import:{identifier}",),
            busy_message=tr(
                "Un'operazione su questa importazione è già in corso",
                "An operation on this import is already running",
            ),
            initial_progress={"phase": "planned", "processed": 0, "total": len(parse_files)},
        )
        return respond(handle, background=background, default_error_status=422)

    @app.post("/api/imports/{identifier}/index")
    def execute_index(identifier: Identifier, body: IndexRequest, background: bool = False):
        import_job = load(identifier)
        if import_job["status"] not in {"parsed", "indexed"}:
            raise HTTPException(
                422,
                tr(
                    "Eseguire e controllare il parsing prima dell'indicizzazione",
                    "Run and review parsing before indexing",
                ),
            )

        def work(ctx):
            try:
                _, summary = perform_index(
                    store, counter, identifier, import_job, body, generator=generator, ctx=ctx
                )
                return summary
            except ValueError as error:
                raise JobError(str(error), 422) from None

        handle = jobs.submit(
            "import_index",
            work,
            locks=locks,
            lock_keys=(f"import:{identifier}", "index_build"),
            busy_message=tr(
                "Un'operazione di indicizzazione è già in corso",
                "An indexing operation is already running",
            ),
            initial_progress={"phase": "queued"},
        )
        return respond(handle, background=background, default_error_status=422)

    @app.post("/api/imports/{identifier}/quick-index")
    def quick_index(identifier: Identifier, body: QuickIndexRequest | None = None, background: bool = False):
        req = body or QuickIndexRequest()
        import_job = load(identifier)
        resolve_parse_request(store, import_job, ParseRequest(config=req.parsing))
        parse_files = [f for f in import_job["files"] if f["name"].lower().endswith(DOCUMENT_SUFFIXES)]

        lock_keys = [f"import:{identifier}", "index_build"]
        if req.prepare_embeddings:
            lock_keys.append("semantic_index")
        handle = jobs.submit(
            "quick_index",
            lambda ctx: run_quick_index(
                store, counter, identifier, req, parser=parser, generator=generator, ctx=ctx
            ),
            locks=locks,
            lock_keys=tuple(lock_keys),
            busy_message=tr(
                "Un'operazione su questa importazione è già in corso",
                "An operation on this import is already running",
            ),
            initial_progress={"phase": "parsing", "processed": 0, "total": len(parse_files)},
        )
        return respond(handle, background=background, default_error_status=422)

    @app.get("/api/assets/{artifact}")
    def asset(artifact: HashId):
        try:
            raw = store.read_bytes(artifact)
        except (OSError, ValueError):
            raise HTTPException(
                404, tr("Risorsa non presente nel tuo workspace", "Asset not found in your workspace")
            ) from None
        if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise HTTPException(415, tr("La risorsa non è un'immagine PNG", "Asset is not a PNG image"))
        return Response(raw, media_type="image/png", headers={"Cache-Control": "private, no-store"})

    @app.get("/api/parsing-defaults")
    def get_parsing_defaults():
        return store.load_parsing_defaults().model_dump(mode="json")

    @app.post("/api/parsing-defaults")
    def save_parsing_defaults(body: ParsingDefaults):
        with locks.hold(
            "parsing_defaults",
            tr(
                "Attendere la fine del salvataggio delle impostazioni di parsing",
                "Wait for parsing defaults to finish saving",
            ),
        ):
            return store.save_parsing_defaults(body).model_dump(mode="json")

    @app.get("/api/ingestion-pipelines")
    def list_ingestion_pipelines():
        results = []
        for raw in store.list_ingestion_pipelines():
            try:
                results.append(IngestionPipeline.model_validate(raw).model_dump(mode="json"))
            except ValidationError:
                continue
        return results

    @app.post("/api/ingestion-pipelines")
    def save_ingestion_pipeline(body: IngestionPipelineUpsert):
        trimmed_name = body.name.strip()
        if not trimmed_name:
            raise HTTPException(
                422, tr("Il nome della pipeline è obbligatorio", "Pipeline name is required")
            )
        with locks.hold(
            "ingestion_pipelines",
            tr(
                "Attendere la fine del salvataggio della pipeline di ingestione",
                "Wait for the ingestion pipeline to finish saving",
            ),
        ):
            now = time.time()
            pipeline_id = body.id or uuid4().hex
            existing = next(
                (item for item in store.list_ingestion_pipelines() if item.get("id") == pipeline_id),
                None,
            )
            created_at = float(existing.get("created_at") or now) if existing else now
            record = IngestionPipeline(
                id=pipeline_id,
                name=trimmed_name,
                description=body.description.strip(),
                parsing=body.parsing,
                chunking=body.chunking,
                collection_mode=body.collection_mode,
                prepare_embeddings=body.prepare_embeddings,
                late_chunking_mode=body.late_chunking_mode,
                created_at=created_at,
                updated_at=now,
            )
            return store.save_ingestion_pipeline(record.model_dump(mode="json"))

    @app.delete("/api/ingestion-pipelines/{pipeline_id}")
    def delete_ingestion_pipeline(pipeline_id: Identifier):
        with locks.hold(
            "ingestion_pipelines",
            tr(
                "Attendere la fine dell'eliminazione della pipeline di ingestione",
                "Wait for the ingestion pipeline deletion to finish",
            ),
        ):
            removed = store.delete_ingestion_pipeline(pipeline_id)
            if not removed:
                raise HTTPException(
                    404, tr("Pipeline di ingestione non trovata", "Ingestion pipeline not found")
                )
            return {"deleted": True, "id": pipeline_id}

    @app.get("/api/documents/{index_id}/{document_id}/original")
    def original(index_id: HashId, document_id: HashId):
        try:
            index = store.load_index(index_id)
            document = next(d for d in index.documents if d.id == document_id)
            raw = store.read_bytes(document.raw_hash)
        except (ValueError, OSError, StopIteration):
            raise HTTPException(
                404, tr("Documento non presente nel tuo workspace", "Document not found in your workspace")
            ) from None
        mime_ext = {
            "pdf": ("application/pdf", ".pdf"),
            "markdown": ("text/markdown; charset=utf-8", ".md"),
            "docx": (
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                ".docx",
            ),
            "xlsx": (
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ".xlsx",
            ),
            "csv": ("text/csv; charset=utf-8", ".csv"),
            "pptx": (
                "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                ".pptx",
            ),
            "html": ("text/html; charset=utf-8", ".html"),
        }
        media_type, ext = mime_ext.get(document.format, ("application/octet-stream", ""))
        return Response(
            raw,
            media_type=media_type,
            headers={"Content-Disposition": f"attachment; filename=document{ext}"},
        )
