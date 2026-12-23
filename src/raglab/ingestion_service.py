"""Reusable, FastAPI-independent document ingestion service shared by HTTP API and MCP."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from raglab import office_web_parsing
from raglab.chunking import chunk_document
from raglab.chunking_service import make_snapshot
from raglab.contextual_chunking import contextualize_chunks
from raglab.document_parsing import parse_document, parsing_plan
from raglab.embeddings import OpenRouterEmbedder, prepare_vectors, resolve_embedding_config
from raglab.generation import ConfigurationError, GenerationError
from raglab.graphs import default_graphs
from raglab.i18n import tr
from raglab.jobs import JobError
from raglab.models import ChunkConfig, Document, RetrievalConfig, digest
from raglab.parsing import DOCUMENT_SUFFIXES, MAX_FILE_BYTES
from raglab.pdf_models import ParseConfig, current_parsing_defaults
from raglab.pipeline import Ledger
from raglab.progress import ExecutionCancelledError
from raglab.semantic_chunking import prepare_semantics
from raglab.storage import ResourceNotFoundError, write_json

Identifier = Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
HashId = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
SUPPORTED_SUFFIXES = DOCUMENT_SUFFIXES + IMAGE_SUFFIXES
MAX_IMPORT_FILES = 100
MAX_TOTAL_IMPORT_BYTES = 100 * 1024 * 1024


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
    index_name: str | None = Field(default=None, max_length=120)


class ReparseRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    index_id: HashId | None = None
    document_names: list[str] = Field(default_factory=list, max_length=100)


class ImportUrlRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=1, max_length=2048)


class QuickIndexRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    collection_mode: str = Field(default="replace", pattern="^(replace|append)$")
    prepare_embeddings: bool = False
    late_chunking_mode: Literal["off", "http", "local"] = "off"
    parsing: ParseConfig | None = None
    chunking: ChunkConfig = Field(default_factory=ChunkConfig)
    index_name: str | None = Field(default=None, max_length=120)


class IngestionPipelineUpsert(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Identifier | None = None
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    parsing: ParseConfig = Field(default_factory=ParseConfig)
    chunking: ChunkConfig = Field(default_factory=ChunkConfig)
    collection_mode: Literal["replace", "append"] = "replace"
    prepare_embeddings: bool = True
    late_chunking_mode: Literal["off", "http", "local"] = "off"


class IngestionPipeline(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: Identifier
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    parsing: ParseConfig = Field(default_factory=ParseConfig)
    chunking: ChunkConfig = Field(default_factory=ChunkConfig)
    collection_mode: Literal["replace", "append"] = "replace"
    prepare_embeddings: bool = True
    late_chunking_mode: Literal["off", "http", "local"] = "off"
    created_at: float
    updated_at: float


class _NoopProgressCtx:
    """Fallback progress context when running ingestion outside JobManager."""

    def check_cancelled(self) -> None:
        return None

    def update_progress(self, **_kwargs) -> None:
        return None


def import_dir(store) -> Path:
    return store.root / "imports"


def import_path(store, identifier: str) -> Path:
    return import_dir(store) / (identifier + ".json")


def load_import_job(store, identifier: str) -> dict:
    try:
        return json.loads(import_path(store, identifier).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise ResourceNotFoundError(
            tr("Importazione non presente nel tuo workspace", "Import not found in your workspace")
        ) from None


def sanitize_upload_path(raw_name: str) -> str:
    cleaned = raw_name.replace("\\", "/").strip().strip("/")
    if not cleaned or "\x00" in cleaned or any(ord(ch) < 32 for ch in cleaned):
        return ""
    segments = [seg for seg in cleaned.split("/") if seg]
    if not segments or any(seg in {".", ".."} for seg in segments):
        return ""
    normalized = "/".join(segments)
    if len(normalized) > 240:
        return ""
    if not re.search(
        r"\.(md|pdf|docx|xlsx|csv|pptx|html?|png|jpe?g|webp)$", segments[-1], re.I
    ):
        return ""
    return normalized


def build_attachments(files: list[dict]) -> dict[str, str]:
    attachments: dict[str, str] = {}
    basename_counts: dict[str, int] = {}
    image_files = [f for f in files if f["name"].lower().endswith(IMAGE_SUFFIXES)]
    for f in image_files:
        rel = f["name"].replace("\\", "/").lstrip("/").casefold()
        attachments[rel] = f["raw_hash"]
        base = PurePosixPath(rel).name
        basename_counts[base] = basename_counts.get(base, 0) + 1
    for f in image_files:
        rel = f["name"].replace("\\", "/").lstrip("/").casefold()
        base = PurePosixPath(rel).name
        if basename_counts.get(base) == 1:
            attachments.setdefault(base, f["raw_hash"])
    return attachments


def resolve_parse_request(store, job: dict, body: ParseRequest) -> ParseRequest:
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


def compute_parse_plan(store, job: dict, body: ParseRequest) -> dict:
    resolved = resolve_parse_request(store, job, body)
    attachments = build_attachments(job["files"])
    rows = [
        parsing_plan(f["name"], store.read_bytes(f["raw_hash"]), resolved.config, store, attachments)
        for f in job["files"]
        if f["name"].lower().endswith(DOCUMENT_SUFFIXES)
    ]
    total = sum(r["max_api_calls"] for r in rows)
    tokens = total * (18000 + resolved.config.image_context_chars + resolved.config.max_output_tokens)
    return {
        "files": rows,
        "max_api_calls": total,
        "max_tokens": resolved.max_tokens,
        "estimated_tokens": tokens,
        "within_budget": total <= resolved.max_calls and tokens <= resolved.max_tokens,
        "config": resolved.config.model_dump(),
    }


def resolve_ingestion_pipeline(store, pipeline_ref: str | None) -> dict | None:
    """Resolve a saved ingestion pipeline by exact ID or case-insensitive name."""
    if not pipeline_ref or not pipeline_ref.strip():
        return None
    target = pipeline_ref.strip()
    pipelines = store.list_ingestion_pipelines()
    for item in pipelines:
        if item.get("id") == target:
            return IngestionPipeline.model_validate(item).model_dump(mode="json")
    lowered = target.casefold()
    for item in pipelines:
        if str(item.get("name", "")).strip().casefold() == lowered:
            return IngestionPipeline.model_validate(item).model_dump(mode="json")
    available = [str(item.get("name", "")) for item in pipelines if item.get("name")]
    hint = (
        tr(f" Disponibili: {', '.join(available)}", f" Available: {', '.join(available)}")
        if available
        else tr(" Nessuna pipeline salvata.", " No saved pipelines.")
    )
    raise ValueError(
        tr(
            f"Pipeline di ingestione non trovata: {target!r}.{hint}",
            f"Ingestion pipeline not found: {target!r}.{hint}",
        )
    )


def _validate_and_store_entries(store, files: Sequence[tuple[str, bytes, dict | None]]) -> list[dict]:
    if not 1 <= len(files) <= MAX_IMPORT_FILES:
        raise ValueError(tr("Caricare da 1 a 100 file", "Upload 1 to 100 files"))
    entries: list[dict] = []
    names: set[str] = set()
    total = 0
    for raw_name, raw, metadata in files:
        name = sanitize_upload_path(raw_name)
        if not name:
            raise ValueError(
                tr(
                    "Supportati .md, .pdf, .docx, .xlsx, .csv, .pptx, .html/.htm "
                    "con immagini PNG/JPEG/WebP allegate",
                    "Supported: .md, .pdf, .docx, .xlsx, .csv, .pptx, .html/.htm "
                    "with PNG/JPEG/WebP image attachments",
                )
            )
        if name.casefold() in names:
            raise ValueError(tr("Nomi di file duplicati nell'upload", "Duplicate filenames in upload"))
        names.add(name.casefold())
        total += len(raw)
        if not raw or len(raw) > MAX_FILE_BYTES or total > MAX_TOTAL_IMPORT_BYTES:
            raise ValueError(
                tr(
                    "File vuoto o limiti superati: 20 MiB per file, 100 MiB totali",
                    "Empty file or size limit exceeded: 20 MiB per file, 100 MiB total",
                )
            )
        if name.lower().endswith(".pdf") and b"%PDF-" not in raw[:1024]:
            raise ValueError(tr("Il contenuto non è un PDF", "File content is not a valid PDF"))
        if name.lower().endswith(IMAGE_SUFFIXES):
            from raglab.markdown_parsing import normalize_image

            try:
                normalize_image(raw)
            except (ValueError, OSError) as error:
                raise ValueError(
                    tr("Immagine allegata non valida: ", "Invalid attached image: ") + name
                ) from error
        entry = {"name": name, "raw_hash": store.put_bytes(raw), "bytes": len(raw)}
        if metadata:
            entry["metadata"] = metadata
        entries.append(entry)
    if not any(f["name"].lower().endswith(DOCUMENT_SUFFIXES) for f in entries):
        raise ValueError(
            tr(
                "Caricare almeno un documento (.md, .pdf, .docx, .xlsx, .csv, .pptx, .html); "
                "le immagini sono allegati",
                "Upload at least one document (.md, .pdf, .docx, .xlsx, .csv, .pptx, .html); "
                "images are attachments only",
            )
        )
    return entries


def create_import_from_files(store, files: Sequence[tuple[str, bytes]]) -> dict:
    """Validate uploaded bytes and persist a new import job."""
    entries = _validate_and_store_entries(store, [(name, raw, None) for name, raw in files])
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
    write_json(import_path(store, identifier), job)
    return job


def create_import_from_url(store, url: str) -> dict:
    """Fetch a single URL snapshot and persist a new import job."""
    snapshot = office_web_parsing.fetch_url_snapshot(url)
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
    write_json(import_path(store, identifier), job)
    return job


def _is_within_roots(path: Path, resolved_roots: Sequence[Path]) -> bool:
    return any(path.is_relative_to(root) for root in resolved_roots)


def _collect_local_files(
    paths: Sequence[str | Path],
    *,
    allowed_roots: Sequence[Path],
) -> list[tuple[str, bytes, dict | None]]:
    if not allowed_roots:
        raise ValueError(
            tr(
                "L'ingestione da path locali non è abilitata in questa modalità "
                "(configura --allow-path o RAGLAB_MCP_ALLOWED_PATHS)",
                "Local path ingestion is not enabled in this mode "
                "(configure --allow-path or RAGLAB_MCP_ALLOWED_PATHS)",
            )
        )
    resolved_roots = [Path(root).expanduser().resolve() for root in allowed_roots]
    collected: list[tuple[str, bytes, dict | None]] = []
    multiple_inputs = len(paths) > 1
    total_bytes = 0

    for raw_path in paths:
        candidate = Path(raw_path).expanduser().resolve()
        if not _is_within_roots(candidate, resolved_roots):
            raise ValueError(
                tr(
                    f"Path non consentito fuori dalle directory autorizzate: {raw_path}",
                    f"Path outside allowed directories: {raw_path}",
                )
            )
        if not candidate.exists():
            raise ValueError(tr(f"Path non trovato: {raw_path}", f"Path not found: {raw_path}"))
        if candidate.is_file():
            if not candidate.name.lower().endswith(SUPPORTED_SUFFIXES):
                raise ValueError(
                    tr(
                        f"Formato file non supportato: {candidate.name}",
                        f"Unsupported file format: {candidate.name}",
                    )
                )
            size = candidate.stat().st_size
            if size == 0 or size > MAX_FILE_BYTES:
                raise ValueError(
                    tr(
                        f"File vuoto o oltre il limite di 20 MiB: {candidate.name}",
                        f"Empty file or exceeds 20 MiB limit: {candidate.name}",
                    )
                )
            total_bytes += size
            if total_bytes > MAX_TOTAL_IMPORT_BYTES:
                raise ValueError(
                    tr("Limite totale di 100 MiB superato", "Total size limit of 100 MiB exceeded")
                )
            collected.append((candidate.name, candidate.read_bytes(), {"source_path": str(candidate)}))
        elif candidate.is_dir():
            for child in sorted(candidate.rglob("*")):
                if not child.is_file():
                    continue
                rel_parts = child.relative_to(candidate).parts
                if any(part.startswith(".") for part in rel_parts):
                    continue
                if not child.name.lower().endswith(SUPPORTED_SUFFIXES):
                    continue
                resolved_child = child.resolve()
                if not _is_within_roots(resolved_child, resolved_roots):
                    raise ValueError(
                        tr(
                            f"Path non consentito (symlink fuori dalle directory autorizzate): {child}",
                            f"Path not allowed (symlink outside allowed directories): {child}",
                        )
                    )
                size = resolved_child.stat().st_size
                if size == 0 or size > MAX_FILE_BYTES:
                    raise ValueError(
                        tr(
                            f"File vuoto o oltre il limite di 20 MiB: {child.name}",
                            f"Empty file or exceeds 20 MiB limit: {child.name}",
                        )
                    )
                total_bytes += size
                if total_bytes > MAX_TOTAL_IMPORT_BYTES:
                    raise ValueError(
                        tr("Limite totale di 100 MiB superato", "Total size limit of 100 MiB exceeded")
                    )
                rel_posix = child.relative_to(candidate).as_posix()
                logical_name = f"{candidate.name}/{rel_posix}" if multiple_inputs else rel_posix
                collected.append(
                    (logical_name, resolved_child.read_bytes(), {"source_path": str(resolved_child)})
                )
                if len(collected) > MAX_IMPORT_FILES:
                    raise ValueError(tr("Caricare da 1 a 100 file", "Upload 1 to 100 files"))
        else:
            raise ValueError(tr(f"Path non valido: {raw_path}", f"Invalid path: {raw_path}"))
    return collected


def create_import_from_paths(
    store,
    paths: Sequence[str | Path],
    *,
    allowed_roots: Sequence[Path],
) -> dict:
    """Create an import job from local files/directories restricted to `allowed_roots`."""
    return create_import_from_sources(store, paths=paths, allowed_roots=allowed_roots)


def create_import_from_sources(
    store,
    *,
    paths: Sequence[str | Path] = (),
    urls: Sequence[str] = (),
    allowed_roots: Sequence[Path] = (),
) -> dict:
    """Create a single import job from local paths and/or remote URLs."""
    if not paths and not urls:
        raise ValueError(
            tr(
                "Specifica almeno un path locale o un URL da indicizzare",
                "Specify at least one local path or URL to index",
            )
        )
    if not paths and len(urls) == 1:
        return create_import_from_url(store, urls[0])

    items: list[tuple[str, bytes, dict | None]] = []
    if paths:
        items.extend(_collect_local_files(paths, allowed_roots=allowed_roots))
    for url in urls:
        snapshot = office_web_parsing.fetch_url_snapshot(url)
        meta = {"source_url": snapshot["source_url"], "fetched_at": snapshot["fetched_at"]}
        items.append((snapshot["filename"], snapshot["raw"], meta))

    entries = _validate_and_store_entries(store, items)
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
    write_json(import_path(store, identifier), job)
    return job


def perform_parse(
    store,
    identifier: str,
    import_job: dict,
    body: ParseRequest,
    *,
    parser=None,
    ctx=None,
) -> dict:
    progress = ctx or _NoopProgressCtx()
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
        planned = compute_parse_plan(store, import_job, body)
        if not planned["within_budget"]:
            raise ValueError(
                tr(
                    "Piano oltre il limite di chiamate; aumentare il cap o ridurre l'uso dei modelli",
                    "Plan exceeds call limit; raise the cap or reduce model usage",
                )
            )
        documents = []
        attachments = build_attachments(import_job["files"])
        for idx, file in enumerate(parse_files, 1):
            progress.check_cancelled()
            progress.update_progress(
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
                check_cancelled=progress.check_cancelled,
                metadata=file.get("metadata"),
            )
            documents.append(doc)
            progress.update_progress(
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
        write_json(import_path(store, identifier), import_job)


def perform_index(
    store,
    counter_fn,
    identifier: str,
    import_job: dict,
    body: IndexRequest,
    *,
    generator=None,
    ctx=None,
):
    progress = ctx or _NoopProgressCtx()
    progress.check_cancelled()
    documents = [Document.model_validate(store.get_json(h)) for h in import_job["document_artifacts"]]
    actual_counter = counter_fn()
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
        progress.update_progress(phase="semantic_chunking", processed=0, total=len(documents))
        prepare_semantics(
            documents,
            body.chunking,
            actual_counter,
            store,
            actual_embedder,
            audit=audit,
            budget=budget,
            check_cancelled=progress.check_cancelled,
        )
    chunks = []
    for idx, doc in enumerate(documents, 1):
        progress.check_cancelled()
        progress.update_progress(phase="chunking", processed=idx - 1, total=len(documents))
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
        progress.update_progress(phase="chunking", processed=idx, total=len(documents))
    progress.check_cancelled()
    if body.chunking.contextual_mode != "none":
        chunks = contextualize_chunks(
            documents,
            chunks,
            body.chunking,
            store,
            audit=audit,
            budget=budget,
            generator=generator,
            check_cancelled=progress.check_cancelled,
            on_progress=lambda done, total: progress.update_progress(
                phase="contextual_chunking", processed=done, total=total
            ),
        )
    progress.check_cancelled()
    graph = default_graphs(body.chunking, RetrievalConfig())[0]
    index = make_snapshot(
        documents, chunks, body.chunking, actual_counter, store, graph, audit, actual_embedder
    )
    store.activate_index(index.id)
    cleaned_name = (body.index_name or "").strip()
    if cleaned_name:
        store.set_index_name(index.id, cleaned_name)
    import_job.update(
        status="indexed",
        index_id=index.id,
        chunking_config=body.chunking.model_dump(),
        indexing_audit=audit,
    )
    write_json(import_path(store, identifier), import_job)
    return index, {
        "index_id": index.id,
        "name": store.get_index_name(index.id),
        "documents": len(documents),
        "chunks": len(chunks),
    }


def run_quick_index(
    store,
    counter_fn,
    identifier: str,
    req: QuickIndexRequest | None = None,
    *,
    parser=None,
    generator=None,
    embedder=None,
    ctx=None,
) -> dict:
    """Parse, chunk, index, activate, and optionally embed an import job."""
    progress = ctx or _NoopProgressCtx()
    request = req or QuickIndexRequest()
    import_job = load_import_job(store, identifier)
    resolved_parse = resolve_parse_request(store, import_job, ParseRequest(config=request.parsing))
    try:
        perform_parse(store, identifier, import_job, resolved_parse, parser=parser, ctx=progress)
        index, summary = perform_index(
            store,
            counter_fn,
            identifier,
            import_job,
            IndexRequest(
                chunking=request.chunking,
                collection_mode=request.collection_mode,
                index_name=request.index_name,
            ),
            generator=generator,
            ctx=progress,
        )
    except JobError:
        raise
    except ValueError as error:
        raise JobError(str(error), 422) from None

    embeddings_prepared = False
    vector_index_id = None
    embedding_warning = None
    if request.prepare_embeddings:
        try:
            if embedder is not None:
                actual_embedder = embedder
            else:
                resolved_cfg = resolve_embedding_config(
                    store, late_chunking_mode=request.late_chunking_mode
                )
                actual_embedder = OpenRouterEmbedder(resolved_cfg, store=store)
            vec_result = prepare_vectors(
                index,
                store,
                actual_embedder,
                cancel_check=progress.check_cancelled,
                on_progress=lambda done, total: progress.update_progress(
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
