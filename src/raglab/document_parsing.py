"""Estrazione multimodale versionata con elementi canonici e copertura per pagina."""

from __future__ import annotations

import io
import json

import pdfplumber
import pypdfium2 as pdfium
from pypdf import PdfReader, PdfWriter

from raglab.generation import GenerationError
from raglab.i18n import tr
from raglab.models import Document, TextUnit, digest
from raglab.parsing import MAX_FILE_BYTES, canonicalize
from raglab.pdf_ai import OpenRouterParser
from raglab.pdf_models import Element, ParseConfig, table_blocks
from raglab.providers import resolve_vision_identity

VERSION = "pdf-elements-v1"


def table_candidates(page, config):
    if config.table_detection == "none":
        return []
    modes = ["lines", "text"] if config.table_detection == "auto" else [config.table_detection]
    for mode in modes:
        values = page.find_tables({"vertical_strategy": mode, "horizontal_strategy": mode})
        values = [t for t in values if len(t.rows) > 1 and len(t.columns) > 1]
        if values:
            return values
    return []


def image_candidates(page, tables, config):
    if config.image_strategy == "skip":
        return []
    if config.image_source == "page":
        return [((0, 0, page.width, page.height), "image")]
    result = []
    for img in page.images:
        box = (
            max(0, img["x0"]),
            max(0, img["top"]),
            min(page.width, img["x1"]),
            min(page.height, img["bottom"]),
        )
        area = max(0, box[2] - box[0]) * max(0, box[3] - box[1]) / (page.width * page.height)
        if area >= config.min_image_area:
            result.append((box, "image"))
    if (
        not result
        and config.image_source == "auto"
        and not tables
        and len(page.curves) + len(page.lines) >= 6
    ):
        result = [((0, 0, page.width, page.height), "diagram")]
    return list(dict.fromkeys(result))


def inspect_pdf(raw, config):
    reader = PdfReader(io.BytesIO(raw))
    if reader.is_encrypted:
        raise ValueError(tr("PDF cifrato non supportato", "Encrypted PDF is not supported"))
    if len(reader.pages) > config.max_pages:
        raise ValueError(
            tr(
                f"PDF con {len(reader.pages)} pagine oltre il limite {config.max_pages}; aumentare il limite",
                f"PDF has {len(reader.pages)} pages, exceeding limit {config.max_pages}; increase the limit",
            )
        )
    if len(reader.pages) == 0:
        raise ValueError(tr("PDF senza pagine", "PDF has no pages"))
    return reader


def parsing_plan(name, raw, config, store, attachments=None):
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError(tr("File oltre 20 MiB", "File exceeds 20 MiB"))
    if not name.lower().endswith(".pdf"):
        from raglab.office_web_parsing import is_office_web, office_web_plan

        if is_office_web(name):
            return office_web_plan(name, raw, config, store)
        from raglab.markdown_parsing import markdown_plan

        return markdown_plan(name, raw, config, store, attachments)
    inspect_pdf(raw, config)
    pages, warnings = [], []
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        for i, page in enumerate(pdf.pages, 1):
            text = page.extract_text() or ""
            remote = (
                config.mode in {"vision", "openrouter_pdf"}
                or config.ocr == "all"
                or (config.ocr == "auto" and len(text.strip()) < config.min_text_chars)
            )
            tables = table_candidates(page, config) if config.mode != "text" and not remote else []
            images = image_candidates(page, tables, config) if not remote else []
            calls = int(remote) + (len(images) if config.image_strategy not in {"skip", "caption"} else 0)
            if not text.strip() and not remote:
                warnings.append(
                    tr(
                        f"Pagina {i}: nessun testo; OCR disattivato",
                        f"Page {i}: no text extracted; OCR disabled",
                    )
                )
            pages.append(
                {
                    "page": i,
                    "text_chars": len(text),
                    "tables": len(tables),
                    "images": len(images),
                    "remote_page": remote,
                    "max_api_calls": calls,
                }
            )
    return {
        "name": name,
        "pages": len(pages),
        "tables": sum(p["tables"] for p in pages),
        "images": sum(p["images"] for p in pages),
        "max_api_calls": sum(p["max_api_calls"] for p in pages),
        "coverage": pages,
        "warnings": warnings,
    }


def raster(raw, page_number, box, config):
    with pdfium.PdfDocument(raw) as pdf:
        page = pdf[page_number - 1]
        scale = min(config.dpi / 72, config.max_image_side / max(page.get_width(), page.get_height()))
        bitmap = page.render(scale=scale)
        image = bitmap.to_pil().copy()
        bitmap.close()
        page.close()
    if box:
        image = image.crop(tuple(round(v * scale) for v in box))
    image.thumbnail((config.max_image_side, config.max_image_side))
    output = io.BytesIO()
    image.convert("RGB").save(output, format="PNG")
    return output.getvalue()


def inside(obj, box):
    x, y = (obj.get("x0", 0) + obj.get("x1", 0)) / 2, (obj.get("top", 0) + obj.get("bottom", 0)) / 2
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def parse_document(
    name,
    raw,
    config: ParseConfig,
    store,
    ledger,
    parser=None,
    *,
    attachments=None,
    check_cancelled=None,
    metadata=None,
):
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError(tr("File oltre 20 MiB", "File exceeds 20 MiB"))
    if not name.lower().endswith(".pdf"):
        from raglab.office_web_parsing import is_office_web, parse_office_web

        if is_office_web(name):
            return parse_office_web(
                name,
                raw,
                config,
                store,
                ledger,
                parser,
                check_cancelled=check_cancelled,
                metadata=metadata,
            )
        from raglab.markdown_parsing import parse_markdown

        return parse_markdown(
            name, raw, config, store, ledger, parser, attachments, check_cancelled=check_cancelled
        )
    reader = inspect_pdf(raw, config)
    vision_id = resolve_vision_identity(store, config)
    effective_mode = (
        "vision"
        if config.mode == "openrouter_pdf" and vision_id["provider_kind"] != "openrouter"
        else config.mode
    )
    identity = {
        "raw": digest(raw),
        "name": name,
        "config": config.model_dump(),
        "version": VERSION,
        "model": vision_id["model"],
        "provider_id": vision_id["provider_id"],
        "effective_mode": effective_mode,
        "providers": vision_id["providers"],
    }
    key = digest(identity)
    cached = store.get_knowledge_cache(key)
    if cached:
        return Document.model_validate(cached["value"]["document"])
    parser = parser or OpenRouterParser(config)
    text, units, page_reports, warnings = "", [], [], []

    def append(element, page_number, section=None, output_artifact=None):
        nonlocal text
        if element.kind == "table" and element.rows:
            values = table_blocks(element.rows, config, section or "Tabella")
        else:
            values = [element.text]
        table_artifact = store.put_json({"rows": element.rows}) if element.rows else None
        for value in values:
            value = canonicalize(value).strip()
            if not value:
                continue
            start = len(text)
            text += value + "\n\n"
            metadata = {
                "element_type": element.kind,
                "evidence_type": element.evidence_type,
                "parser": VERSION,
                "element_id": digest({"source": key, "page": page_number, "start": start}),
                "page": str(page_number),
            }
            for label, data in (
                ("bbox", json.dumps(element.bbox) if element.bbox else None),
                ("image_artifact", element.image_artifact),
                ("table_artifact", table_artifact),
                ("model", element.model),
                ("parser_output_artifact", output_artifact),
            ):
                if data:
                    metadata[label] = data
            units.append(
                TextUnit(
                    start=start,
                    end=len(text),
                    page=page_number,
                    section=section or element.kind,
                    metadata=metadata,
                )
            )

    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        for number, page in enumerate(pdf.pages, 1):
            if check_cancelled is not None:
                check_cancelled()
            plain = page.extract_text() or ""
            entry = {"page": number, "input_text_chars": len(plain), "status": "completed", "elements": 0}
            before = len(units)
            try:
                remote = (
                    config.mode in {"vision", "openrouter_pdf"}
                    or config.ocr == "all"
                    or (config.ocr == "auto" and len(plain.strip()) < config.min_text_chars)
                )
                if remote:
                    if effective_mode == "openrouter_pdf":
                        writer, out = PdfWriter(), io.BytesIO()
                        writer.add_page(reader.pages[number - 1])
                        writer.write(out)
                        media, mime, artifact = out.getvalue(), "application/pdf", None
                    else:
                        media, mime = raster(raw, number, None, config), "image/png"
                        artifact = store.put_bytes(media)
                    elements, output = parser.parse(
                        media,
                        mime,
                        "Extract all readable text and tables; "
                        "describe figures, charts and diagram relationships.",
                        "",
                        ledger,
                    )
                    if artifact is None:
                        artifact = store.put_bytes(raster(raw, number, None, config))
                    for element in elements:
                        visual = element.kind in {"image", "diagram"}
                        if visual and config.image_strategy == "skip":
                            continue
                        append(
                            element.model_copy(
                                update={
                                    "image_artifact": artifact,
                                    "bbox": (0, 0, page.width, page.height),
                                    "evidence_type": "model_description" if visual else "model_ocr",
                                }
                            ),
                            number,
                            output_artifact=output,
                        )
                    entry["method"] = (
                        effective_mode if effective_mode in {"vision", "openrouter_pdf"} else "ocr"
                    )
                else:
                    tables = table_candidates(page, config) if config.mode != "text" else []
                    boxes = [t.bbox for t in tables]
                    content = (
                        page.filter(
                            lambda obj, boxes=boxes: not any(inside(obj, box) for box in boxes)
                        ).extract_text(layout=config.mode == "layout")
                        or ""
                    )
                    append(Element(text=content), number, "Testo pagina")
                    for i, table in enumerate(tables, 1):
                        append(
                            Element(
                                kind="table",
                                rows=table.extract(),
                                bbox=table.bbox,
                                evidence_type="reconstructed",
                            ),
                            number,
                            f"Tabella {i}",
                        )
                    images = image_candidates(page, tables, config)
                    for i, (box, kind) in enumerate(images, 1):
                        if check_cancelled is not None:
                            check_cancelled()
                        media = raster(raw, number, box, config)
                        artifact = store.put_bytes(media)
                        context = plain[: config.image_context_chars]
                        if config.image_strategy == "caption":
                            append(
                                Element(
                                    kind=kind,
                                    text=f"Figura {i}, pagina {number}. Contesto testuale vicino:\n{context}",
                                    bbox=box,
                                    image_artifact=artifact,
                                ),
                                number,
                                f"Figura {i}",
                            )
                            continue
                        task = {
                            "description": "Describe the image faithfully, including charts and diagram "
                            "relationships. Use kind=image or kind=diagram.",
                            "description_ocr": "Describe the image AND transcribe visible labels "
                            "and numbers. "
                            "Use separate elements for description and OCR.",
                            "ocr": "Transcribe only visible text and numbers. Do not describe or infer.",
                            "regions": "Describe separate meaningful regions or panels, each as a separate "
                            "image or diagram element. Do not invent bounding boxes.",
                        }[config.image_strategy]
                        elements, output = parser.parse(media, "image/png", task, context, ledger)
                        for element in elements:
                            is_ocr = config.image_strategy == "ocr" or (
                                config.image_strategy == "description_ocr" and element.kind in {"text", "ocr"}
                            )
                            append(
                                element.model_copy(
                                    update={
                                        "kind": "table" if element.rows else ("ocr" if is_ocr else kind),
                                        "evidence_type": "model_ocr" if is_ocr else "model_description",
                                        "image_artifact": artifact,
                                        "bbox": box,
                                    }
                                ),
                                number,
                                f"Figura {i}",
                                output,
                            )
                    entry.update(method=config.mode, tables=len(tables), images=len(images))
                entry["elements"] = len(units) - before
                if not entry["elements"]:
                    entry["status"] = "empty"
                    warnings.append(
                        tr(
                            f"Pagina {number}: nessun elemento indicizzabile",
                            f"Page {number}: no indexable elements",
                        )
                    )
            except (GenerationError, ValueError) as error:
                entry.update(status="failed", error=str(error), elements=len(units) - before)
                if config.on_error == "stop":
                    raise
                warnings.append(f"{tr('Pagina', 'Page')} {number}: {error}")
            finally:
                page_reports.append(entry)
    if not text.strip():
        raise ValueError(
            tr(
                "Nessun contenuto indicizzabile: abilitare OCR o scegliere un parser compatibile",
                "No indexable content: enable OCR or choose a compatible parser",
            )
        )
    report = {
        "version": VERSION,
        "config": config.model_dump(),
        "pages": page_reports,
        "warnings": warnings,
        "complete": all(p["status"] == "completed" for p in page_reports),
        "cache_key": key,
    }
    document = Document(
        id=digest({**identity, "canonical": digest(text)}),
        name=name,
        raw_hash=digest(raw),
        canonical_hash=digest(text.encode()),
        parser=VERSION,
        format="pdf",
        text=text,
        units=tuple(units),
        parse_report=report,
    )
    store.put_bytes(raw)
    store.cache_knowledge(key, {"document": document.model_dump()})
    return document
