"""Tabelle Markdown e immagini fornite dall'utente; nessun download implicito di URL."""

from __future__ import annotations

import base64
import io
import re
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

from PIL import Image, ImageOps

from raglab.i18n import tr
from raglab.models import Document, TextUnit, digest
from raglab.parsing import MAX_FILE_BYTES, parse_bytes
from raglab.pdf_ai import OpenRouterParser
from raglab.pdf_models import table_blocks
from raglab.providers import resolve_vision_identity

VERSION = "markdown-elements-v2"
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".webp")
SEPARATOR = re.compile(r"\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*")
IMAGE = re.compile(r"!\[([^\]\n]*)\]\(\s*(<[^>\n]+>|[^\s)]+)(?:\s+[\"\'][^\n]*?[\"\'])?\s*\)")


def scan(text):
    lines, offsets, offset = text.splitlines(keepends=True), [], 0
    for line in lines:
        offsets.append(offset)
        offset += len(line)
    events, i, fence = [], 0, None
    while i < len(lines):
        line = lines[i]
        marker = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
        if marker:
            value = marker[1]
            if fence is None:
                fence = value
            elif value[0] == fence[0] and len(value) >= len(fence):
                fence = None
            i += 1
            continue
        if fence is not None:
            i += 1
            continue
        if i + 1 < len(lines) and "|" in line and SEPARATOR.fullmatch(lines[i + 1].strip()):
            start, rows = offsets[i], []

            def cells(value):
                return [
                    c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", value.strip().strip("|"))
                ]

            rows.append(cells(line))
            i += 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(cells(lines[i]))
                i += 1
            events.append(
                {
                    "kind": "table",
                    "start": start,
                    "end": offsets[i] if i < len(lines) else len(text),
                    "rows": rows,
                }
            )
            continue
        inline_code = [m.span() for m in re.finditer(r"(`+).*?\1", line)]
        if not line.startswith(("    ", "\t")):
            for match in IMAGE.finditer(line):
                if not any(a <= match.start() < b for a, b in inline_code):
                    events.append(
                        {
                            "kind": "image",
                            "start": offsets[i] + match.start(),
                            "end": offsets[i] + match.end(),
                            "alt": match[1],
                            "target": match[2].strip("<>"),
                        }
                    )
        i += 1
    return events


def normalize_image(raw, max_side=1600):
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError(tr("Immagine oltre 20 MiB", "Image exceeds 20 MiB"))
    with Image.open(io.BytesIO(raw)) as source:
        if source.format not in {"PNG", "JPEG", "WEBP"} or source.width * source.height > 16000000:
            raise ValueError(
                tr(
                    "Supportate immagini PNG/JPEG/WebP fino a 16 megapixel",
                    "Only PNG/JPEG/WebP images up to 16 megapixels are supported",
                )
            )
        image = ImageOps.exif_transpose(source).convert("RGB")
        image.thumbnail((max_side, max_side))
        out = io.BytesIO()
        image.save(out, format="PNG")
        return out.getvalue()


def resolve_image(event, attachments, store, config):
    target = event["target"]
    if target.startswith("data:"):
        if not re.match(r"^data:image/(png|jpeg|webp);base64,", target):
            return None
        raw = base64.b64decode(target.split(",", 1)[1], validate=True)
    elif not urlsplit(target).scheme and not target.startswith("//"):
        raw_path = unquote(urlsplit(target).path).replace("\\", "/").lstrip("/")
        while raw_path.startswith("./"):
            raw_path = raw_path[2:]
        folded_path = raw_path.casefold()
        base_name = PurePosixPath(raw_path).name.casefold()
        artifact = attachments.get(folded_path) or attachments.get(base_name)
        if not artifact:
            return None
        raw = store.read_bytes(artifact)
    else:
        return None
    return normalize_image(raw, config.max_image_side)


def markdown_plan(name, raw, config, store, attachments=None):
    original = parse_bytes(name, raw)
    events = scan(original.text)
    warnings, images, calls = [], 0, 0
    tables = sum(e["kind"] == "table" for e in events) if config.markdown_tables else 0
    for event in events:
        if event["kind"] != "image" or config.image_strategy == "skip":
            continue
        image = resolve_image(event, attachments or {}, store, config)
        if image is None:
            warnings.append(
                tr(
                    "Immagine non disponibile: "
                    + event["target"][:180]
                    + ". Caricare il file insieme al Markdown; gli URL esterni non vengono scaricati.",
                    "Image unavailable: "
                    + event["target"][:180]
                    + ". Upload the file alongside the Markdown; external URLs are not downloaded.",
                )
            )
        else:
            images += 1
            calls += int(config.image_strategy != "caption")
    return {
        "name": name,
        "format": "markdown",
        "pages": 0,
        "tables": tables,
        "images": images,
        "max_api_calls": calls,
        "warnings": warnings,
        "text_chars": len(original.text),
        "pdf_only_settings": [
            "mode",
            "table_detection",
            "ocr",
            "pdf_engine",
            "dpi",
            "max_pages",
            "min_text_chars",
            "image_source",
            "min_image_area",
        ],
    }


def parse_markdown(
    name, raw, config, store, ledger, parser=None, attachments=None, *, check_cancelled=None
):
    original = parse_bytes(name, raw)
    attachments = attachments or {}
    planned = markdown_plan(name, raw, config, store, attachments)
    policy = {
        k: getattr(config, k)
        for k in (
            "table_strategy",
            "header_policy",
            "header_rows",
            "explicit_headers",
            "rows_per_block",
            "fill_merged_cells",
            "image_strategy",
            "image_context_chars",
            "max_image_side",
            "model",
            "output_adapter",
            "max_output_tokens",
            "on_error",
            "cache_revision",
        )
    }
    policy["tables_enabled"] = config.markdown_tables
    vision_id = resolve_vision_identity(store, config)
    identity = {
        "source": original.id,
        "version": VERSION,
        "policy": policy,
        "attachments": attachments,
        "provider_id": vision_id["provider_id"],
        "model": vision_id["model"],
        "providers": vision_id["providers"],
    }
    key = digest(identity)
    cached = store.get_knowledge_cache(key)
    if cached:
        return Document.model_validate(cached["value"]["document"])
    parser = parser or OpenRouterParser(config)
    text, units, warnings, reports = "", [], list(planned["warnings"]), []

    def append(value, a, b, metadata=None, title=None):
        nonlocal text
        if not value:
            return
        start = len(text)
        text += value
        section = next((u.section for u in original.units if u.start <= a < u.end), None)
        meta = {"raw_start": str(a), "raw_end": str(b), **(metadata or {})}
        units.append(
            TextUnit(
                start=start, end=len(text), section=" / ".join(filter(None, [section, title])), metadata=meta
            )
        )

    def copy(a, b):
        for unit in original.units:
            left, right = max(a, unit.start), min(b, unit.end)
            if right > left:
                append(original.text[left:right], left, right)

    cursor = 0
    for number, event in enumerate(scan(original.text), 1):
        if check_cancelled is not None:
            check_cancelled()
        a, b = event["start"], event["end"]
        copy(cursor, a)
        cursor = b
        metadata = {
            "element_type": event["kind"],
            "element_id": digest({"key": key, "start": a}),
            "parser": VERSION,
        }
        if event["kind"] == "table" and policy["tables_enabled"]:
            metadata.update(
                evidence_type="reconstructed", table_artifact=store.put_json({"rows": event["rows"]})
            )
            for block in table_blocks(event["rows"], config, f"Tabella {number}"):
                append(block + "\n\n", a, b, metadata, "Tabella")
        elif event["kind"] == "image" and config.image_strategy != "skip":
            image = resolve_image(event, attachments, store, config)
            if image is None:
                copy(a, b)
                reports.append({"kind": "image", "status": "unavailable", "raw_start": a})
                continue
            metadata["image_artifact"] = store.put_bytes(image)
            context = (
                original.text[max(0, a - config.image_context_chars // 2) : a]
                + event["alt"]
                + original.text[b : b + config.image_context_chars // 2]
            )[: config.image_context_chars]
            if config.image_strategy == "caption":
                append(
                    f"Immagine: {event['alt']}\nContesto:\n{context}\n\n",
                    a,
                    b,
                    {**metadata, "evidence_type": "extracted"},
                    "Immagine",
                )
            else:
                task = {
                    "description": "Describe the image faithfully, "
                    "including chart axes and diagram relationships.",
                    "description_ocr": "Describe the image and separately transcribe "
                    "visible text and numbers.",
                    "ocr": "Transcribe visible text and numbers only.",
                    "regions": "Describe each meaningful panel as a separate image element.",
                }[config.image_strategy]
                try:
                    elements, output = parser.parse(image, "image/png", task, context, ledger)
                    for element in elements:
                        ocr = config.image_strategy == "ocr" or (
                            config.image_strategy == "description_ocr" and element.kind in {"text", "ocr"}
                        )
                        meta = {
                            **metadata,
                            "element_type": "ocr"
                            if ocr
                            else element.kind
                            if element.kind in {"image", "diagram", "table"}
                            else "image",
                            "evidence_type": "model_ocr" if ocr else "model_description",
                            "model": element.model or vision_id["model"],
                            "parser_output_artifact": output,
                        }
                        values = table_blocks(element.rows, config) if element.rows else [element.text]
                        for value in values:
                            append(value + "\n\n", a, b, meta, "Immagine")
                    if not elements:
                        warnings.append(
                            tr(
                                f"Immagine {number}: il modello non ha restituito contenuto leggibile",
                                f"Image {number}: model returned no readable content",
                            )
                        )
                except ValueError as error:
                    if config.on_error == "stop":
                        raise
                    copy(a, b)
                    warnings.append(f"{tr('Immagine', 'Image')} {number}: {error}")
        else:
            copy(a, b)
    copy(cursor, len(original.text))
    report = {
        "version": VERSION,
        "format": "markdown",
        "config": policy,
        "warnings": warnings,
        "elements": reports,
        "attachments": attachments,
        "complete": not warnings,
        "element_boundaries": True,
    }
    document = original.model_copy(
        update={
            "id": digest({**identity, "canonical": digest(text)}),
            "parser": VERSION,
            "text": text,
            "canonical_hash": digest(text.encode()),
            "units": tuple(units),
            "parse_report": report,
        }
    )
    store.put_bytes(raw)
    store.cache_knowledge(key, {"document": document.model_dump()})
    return document
