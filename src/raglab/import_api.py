"""Upload, piano gratuito, parsing esplicito e indicizzazione di documenti personali."""

from __future__ import annotations

import json
import re
import time
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import File, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from raglab import office_web_parsing
from raglab.chunking import chunk_document
from raglab.chunking_service import make_snapshot
from raglab.contextual_chunking import contextualize_chunks
from raglab.document_parsing import parse_document, parsing_plan
from raglab.embeddings import OpenRouterEmbedder, prepare_vectors, resolve_embedding_config
from raglab.generation import ConfigurationError, GenerationError
from raglab.graphs import default_graphs
from raglab.jobs import JobError, JobManager, respond
from raglab.models import ChunkConfig, Document, RetrievalConfig, digest
from raglab.parsing import DOCUMENT_SUFFIXES, MAX_FILE_BYTES
from raglab.pdf_models import ParseConfig, ParsingDefaults, current_parsing_defaults
from raglab.pipeline import Ledger
from raglab.progress import ExecutionCancelledError
from raglab.semantic_chunking import prepare_semantics
from raglab.storage import write_json

Identifier = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
HashId = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class ParseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    config: ParseConfig | None = None
    max_calls: int | None = Field(default=None, ge=0, le=500)
    max_tokens: int | None = Field(default=None, ge=1000, le=5000000)


class IndexRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    chunking: ChunkConfig = Field(default_factory=ChunkConfig)
    collection_mode: str = Field(default="replace", pattern="^(replace|append)$")
    max_embedding_calls: int = Field(default=50, ge=1, le=100)
    max_embedding_tokens: int = Field(default=500000, ge=1000, le=5000000)


class ReparseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    index_id: HashId | None = None
    document_names: list[str] = Field(default_factory=list, max_length=30)


class ImportUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=1, max_length=2048)


class QuickIndexRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    collection_mode: str = Field(default="replace", pattern="^(replace|append)$")
    prepare_embeddings: bool = False
    late_chunking_mode: Literal["off", "http", "local"] = "off"
    chunking: ChunkConfig = Field(default_factory=ChunkConfig)


def install(app, store, locks, counter, parser=None, *, jobs=None, generator=None):
    jobs = jobs or JobManager(store)
    directory = store.root / "imports"

    def path(identifier):
        return directory / (identifier + ".json")

    def load(identifier):
        try:
            return json.loads(path(identifier).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise HTTPException(404, "Importazione non presente nel tuo workspace") from None

    def plan(job, body):
        body = resolve(job, body)
        attachments = {
            f["name"].casefold(): f["raw_hash"]
            for f in job["files"]
            if f["name"].lower().endswith((".png", ".jpg", ".jpeg", ".webp"))
        }
        rows = [
            parsing_plan(f["name"], store.read_bytes(f["raw_hash"]), body.config, store, attachments)
            for f in job["files"]
            if f["name"].lower().endswith(DOCUMENT_SUFFIXES)
        ]
        total = sum(r["max_api_calls"] for r in rows)
        tokens = total * (18000 + body.config.image_context_chars + body.config.max_output_tokens)
        return {
            "files": rows,
            "max_api_calls": total,
            "max_tokens": body.max_tokens,
            "estimated_tokens": tokens,
            "within_budget": total <= body.max_calls and tokens <= body.max_tokens,
            "config": body.config.model_dump(),
        }

    def resolve(job, body):
        default = current_parsing_defaults(store)
        budget = job.get("parsing_budget", {})
        return ParseRequest(
            config=body.config
            or ParseConfig.model_validate(job.get("parsing_config", default.config.model_dump())),
            max_calls=body.max_calls
            if body.max_calls is not None
            else budget.get("max_calls", default.max_calls),
            max_tokens=body.max_tokens
            if body.max_tokens is not None
            else budget.get("max_tokens", default.max_tokens),
        )

    @app.post("/api/documents/reparse")
    def reparse(body: ReparseRequest):
        try:
            index = store.load_index(body.index_id)
            names = set(body.document_names)
            if names - {d.name for d in index.documents}:
                raise ValueError("Documento non presente nel tuo indice")
            documents = [d for d in index.documents if not names or d.name in names]
            if not 1 <= len(documents) <= 30:
                raise ValueError("Selezionare da 1 a 30 documenti")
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
        if not 1 <= len(files) <= 30:
            raise HTTPException(422, "Caricare da 1 a 30 file")
        try:
            entries, names, total = [], set(), 0
            for file in files:
                name = (file.filename or "").replace("\\", "/").split("/")[-1]
                if not name or len(name) > 180 or not re.search(
                    r"\.(md|pdf|docx|xlsx|csv|pptx|html?|png|jpe?g|webp)$", name, re.I
                ):
                    raise HTTPException(
                        422,
                        "Supportati .md, .pdf, .docx, .xlsx, .csv, .pptx, .html/.htm "
                        "con immagini PNG/JPEG/WebP allegate",
                    )
                if name.casefold() in names:
                    raise HTTPException(422, "Nomi di file duplicati nell'upload")
                names.add(name.casefold())
                raw = await file.read(MAX_FILE_BYTES + 1)
                total += len(raw)
                if not raw or len(raw) > MAX_FILE_BYTES or total > 100 * 1024 * 1024:
                    raise HTTPException(422, "File vuoto o limiti superati: 20 MiB per file, 100 MiB totali")
                if name.lower().endswith(".pdf") and b"%PDF-" not in raw[:1024]:
                    raise HTTPException(422, "Il contenuto non è un PDF")
                if name.lower().endswith((".png", ".jpg", ".jpeg", ".webp")):
                    from raglab.markdown_parsing import normalize_image

                    try:
                        normalize_image(raw)
                    except (ValueError, OSError) as error:
                        raise HTTPException(422, "Immagine allegata non valida: " + name) from error
                entries.append({"name": name, "raw_hash": store.put_bytes(raw), "bytes": len(raw)})
            if not any(f["name"].lower().endswith(DOCUMENT_SUFFIXES) for f in entries):
                raise HTTPException(
                    422,
                    "Caricare almeno un documento (.md, .pdf, .docx, .xlsx, .csv, .pptx, .html); "
                    "le immagini sono allegati",
                )
            identifier = uuid4().hex
            default = current_parsing_defaults(store)
            job = {
                "id": identifier,
                "files": entries,
                "status": "uploaded",
                "created_at": time.time(),
                "parsing_config": default.config.model_dump(),
                "parsing_budget": {"max_calls": default.max_calls, "max_tokens": default.max_tokens},
                "config_source": "account_defaults",
            }
            write_json(path(identifier), job)
            return job
        finally:
            for file in files:
                await file.close()

    @app.post("/api/imports/from-url")
    def import_from_url(body: ImportUrlRequest):
        try:
            snapshot = office_web_parsing.fetch_url_snapshot(body.url)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None
        raw = snapshot["raw"]
        meta = {"source_url": snapshot["source_url"], "fetched_at": snapshot["fetched_at"]}
        entry = {
            "name": snapshot["filename"],
            "raw_hash": store.put_bytes(raw),
            "bytes": len(raw),
            "metadata": meta,
        }
        identifier = uuid4().hex
        default = current_parsing_defaults(store)
        job = {
            "id": identifier,
            "files": [entry],
            "status": "uploaded",
            "created_at": time.time(),
            "source_url": snapshot["source_url"],
            "fetched_at": snapshot["fetched_at"],
            "parsing_config": default.config.model_dump(),
            "parsing_budget": {"max_calls": default.max_calls, "max_tokens": default.max_tokens},
            "config_source": "account_defaults",
        }
        write_json(path(identifier), job)
        return job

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
        return {**job, "documents": [store.get_json(h) for h in job.get("document_artifacts", [])]}

    @app.post("/api/imports/{identifier}/plan")
    def get_plan(identifier: Identifier, body: ParseRequest):
        try:
            return plan(load(identifier), body)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    def _perform_parse(ctx, identifier: str, import_job: dict, body: ParseRequest) -> dict:
        parse_files = [f for f in import_job["files"] if f["name"].lower().endswith(DOCUMENT_SUFFIXES)]
        if "parsing_runs" not in import_job:
            import_job["parsing_runs"] = (
                [
                    {
                        "operation_id": identifier,
                        "pipeline": import_job["pipeline"],
                        "status": import_job["status"],
                    }
                ]
                if import_job.get("pipeline")
                else []
            )
        ledger = Ledger(store, uuid4().hex, body.max_calls, body.max_tokens)
        try:
            planned = plan(import_job, body)
            if not planned["within_budget"]:
                raise ValueError(
                    "Piano oltre il limite di chiamate; aumentare il cap o ridurre l'uso dei modelli"
                )
            documents = []
            attachments = {
                f["name"].casefold(): f["raw_hash"]
                for f in import_job["files"]
                if f["name"].lower().endswith((".png", ".jpg", ".jpeg", ".webp"))
            }
            for idx, file in enumerate(parse_files, 1):
                ctx.check_cancelled()
                ctx.update_progress(
                    phase="parsing", processed=idx - 1, total=len(parse_files), current_file=file["name"]
                )
                doc = parse_document(
                    file["name"],
                    store.read_bytes(file["raw_hash"]),
                    body.config,
                    store,
                    ledger,
                    parser,
                    attachments=attachments,
                    check_cancelled=ctx.check_cancelled,
                    metadata=file.get("metadata"),
                )
                documents.append(doc)
                ctx.update_progress(
                    phase="parsing", processed=idx, total=len(parse_files), current_file=file["name"]
                )
            import_job.update(
                status="parsed",
                document_artifacts=[store.put_json(d.model_dump()) for d in documents],
                parsing_config=body.config.model_dump(),
                parsing_budget={"max_calls": body.max_calls, "max_tokens": body.max_tokens},
                parsing_hash=digest(body.model_dump()),
                error=None,
            )
            return {**import_job, "documents": [d.model_dump() for d in documents]}
        except ExecutionCancelledError as error:
            import_job.update(status="cancelled", error=str(error))
            raise
        except (ValueError, GenerationError) as error:
            import_job.update(status="failed", error=str(error))
            raise JobError(str(error), 422) from None
        finally:
            import_job["pipeline"] = ledger.summary()
            import_job["parsing_runs"].append(
                {
                    "operation_id": ledger.run_id,
                    "pipeline": import_job["pipeline"],
                    "status": import_job["status"],
                    "config": body.config.model_dump(),
                    "created_at": time.time(),
                }
            )
            write_json(path(identifier), import_job)

    def _perform_index(ctx, identifier: str, import_job: dict, body: IndexRequest):
        ctx.check_cancelled()
        documents = [
            Document.model_validate(store.get_json(h)) for h in import_job["document_artifacts"]
        ]
        actual_counter = counter()
        if body.collection_mode == "append":
            try:
                previous = store.load_index()
            except ValueError:
                previous = None
            if previous:
                names = {d.name for d in documents}
                documents = [d for d in previous.documents if d.name not in names] + documents
        actual_embedder = (
            OpenRouterEmbedder(store=store) if body.chunking.strategy == "semantic" else None
        )
        budget = {"max_calls": body.max_embedding_calls, "max_tokens": body.max_embedding_tokens}
        audit = {"calls": [], "evidence": [], "import_id": identifier}
        if actual_embedder:
            ctx.update_progress(phase="semantic_chunking", processed=0, total=len(documents))
            prepare_semantics(
                documents,
                body.chunking,
                actual_counter,
                store,
                actual_embedder,
                audit=audit,
                budget=budget,
                check_cancelled=ctx.check_cancelled,
            )
        chunks = []
        for idx, doc in enumerate(documents, 1):
            ctx.check_cancelled()
            ctx.update_progress(phase="chunking", processed=idx - 1, total=len(documents))
            chunks.extend(
                chunk_document(
                    doc,
                    body.chunking,
                    actual_counter,
                    store=store,
                    embedder=actual_embedder,
                    audit=audit,
                    budget=budget,
                )
            )
            ctx.update_progress(phase="chunking", processed=idx, total=len(documents))
        ctx.check_cancelled()
        if body.chunking.contextual_mode != "none":
            chunks = contextualize_chunks(
                documents,
                chunks,
                body.chunking,
                store,
                audit=audit,
                budget=budget,
                generator=generator,
                check_cancelled=ctx.check_cancelled,
                on_progress=lambda done, total: ctx.update_progress(
                    phase="contextual_chunking", processed=done, total=total
                ),
            )
        ctx.check_cancelled()
        graph = default_graphs(body.chunking, RetrievalConfig())[0]
        index = make_snapshot(
            documents, chunks, body.chunking, actual_counter, store, graph, audit, actual_embedder
        )
        store.activate_index(index.id)
        import_job.update(
            status="indexed",
            index_id=index.id,
            chunking_config=body.chunking.model_dump(),
            indexing_audit=audit,
        )
        write_json(path(identifier), import_job)
        return index, {"index_id": index.id, "documents": len(documents), "chunks": len(chunks)}

    @app.post("/api/imports/{identifier}/parse")
    def execute_parse(identifier: Identifier, body: ParseRequest, background: bool = False):
        import_job = load(identifier)
        body = resolve(import_job, body)
        parse_files = [f for f in import_job["files"] if f["name"].lower().endswith(DOCUMENT_SUFFIXES)]

        handle = jobs.submit(
            "parse",
            lambda ctx: _perform_parse(ctx, identifier, import_job, body),
            locks=locks,
            lock_keys=(f"import:{identifier}",),
            busy_message="Un'operazione su questa importazione è già in corso",
            initial_progress={"phase": "planned", "processed": 0, "total": len(parse_files)},
        )
        return respond(handle, background=background, default_error_status=422)

    @app.post("/api/imports/{identifier}/index")
    def execute_index(identifier: Identifier, body: IndexRequest, background: bool = False):
        import_job = load(identifier)
        if import_job["status"] not in {"parsed", "indexed"}:
            raise HTTPException(422, "Eseguire e controllare il parsing prima dell'indicizzazione")

        def work(ctx):
            try:
                _, summary = _perform_index(ctx, identifier, import_job, body)
                return summary
            except ValueError as error:
                raise JobError(str(error), 422) from None

        handle = jobs.submit(
            "import_index",
            work,
            locks=locks,
            lock_keys=(f"import:{identifier}", "index_build"),
            busy_message="Un'operazione di indicizzazione è già in corso",
            initial_progress={"phase": "queued"},
        )
        return respond(handle, background=background, default_error_status=422)

    @app.post("/api/imports/{identifier}/quick-index")
    def quick_index(identifier: Identifier, body: QuickIndexRequest | None = None, background: bool = False):
        req = body or QuickIndexRequest()
        import_job = load(identifier)
        resolved_parse = resolve(import_job, ParseRequest())
        parse_files = [f for f in import_job["files"] if f["name"].lower().endswith(DOCUMENT_SUFFIXES)]

        def work(ctx):
            try:
                _perform_parse(ctx, identifier, import_job, resolved_parse)
                index, summary = _perform_index(
                    ctx,
                    identifier,
                    import_job,
                    IndexRequest(chunking=req.chunking, collection_mode=req.collection_mode),
                )
            except JobError:
                raise
            except ValueError as error:
                raise JobError(str(error), 422) from None

            embeddings_prepared = False
            vector_index_id = None
            embedding_warning = None
            if req.prepare_embeddings:
                try:
                    resolved_cfg = resolve_embedding_config(
                        store, late_chunking_mode=req.late_chunking_mode
                    )
                    actual_embedder = OpenRouterEmbedder(resolved_cfg, store=store)
                    vec_result = prepare_vectors(
                        index,
                        store,
                        actual_embedder,
                        cancel_check=ctx.check_cancelled,
                        on_progress=lambda done, total: ctx.update_progress(
                            phase="embedding", completed=done, total=total
                        ),
                    )
                    embeddings_prepared = True
                    vector_index_id = vec_result["id"]
                except ExecutionCancelledError:
                    raise
                except (ConfigurationError, GenerationError, ValueError) as warn:
                    embedding_warning = str(warn)

            return {
                **summary,
                "import_id": identifier,
                "active": True,
                "embeddings_prepared": embeddings_prepared,
                "vector_index_id": vector_index_id,
                "embedding_warning": embedding_warning,
            }

        lock_keys = [f"import:{identifier}", "index_build"]
        if req.prepare_embeddings:
            lock_keys.append("semantic_index")
        handle = jobs.submit(
            "quick_index",
            work,
            locks=locks,
            lock_keys=tuple(lock_keys),
            busy_message="Un'operazione su questa importazione è già in corso",
            initial_progress={"phase": "parsing", "processed": 0, "total": len(parse_files)},
        )
        return respond(handle, background=background, default_error_status=422)

    @app.get("/api/assets/{artifact}")
    def asset(artifact: HashId):
        try:
            raw = store.read_bytes(artifact)
        except (OSError, ValueError):
            raise HTTPException(404, "Risorsa non presente nel tuo workspace") from None
        if not raw.startswith(b"\x89PNG\r\n\x1a\n"):
            raise HTTPException(415, "La risorsa non è un'immagine PNG")
        return Response(raw, media_type="image/png", headers={"Cache-Control": "private, no-store"})

    @app.get("/api/parsing-defaults")
    def get_parsing_defaults():
        return store.load_parsing_defaults().model_dump(mode="json")

    @app.post("/api/parsing-defaults")
    def save_parsing_defaults(body: ParsingDefaults):
        with locks.hold(
            "parsing_defaults", "Attendere la fine del salvataggio delle impostazioni di parsing"
        ):
            return store.save_parsing_defaults(body).model_dump(mode="json")

    @app.get("/api/documents/{index_id}/{document_id}/original")
    def original(index_id: HashId, document_id: HashId):
        try:
            index = store.load_index(index_id)
            document = next(d for d in index.documents if d.id == document_id)
            raw = store.read_bytes(document.raw_hash)
        except (ValueError, OSError, StopIteration):
            raise HTTPException(404, "Documento non presente nel tuo workspace") from None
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
