"""Parser deterministici in puro Python per Office (DOCX/XLSX/CSV/PPTX), HTML e URL anti-SSRF."""

from __future__ import annotations

import csv
import html as html_lib
import io
import ipaddress
import re
import socket
import urllib.parse
from datetime import UTC, datetime
from pathlib import Path

import docx
import httpx
import openpyxl
import pptx
from bs4 import BeautifulSoup, Comment, NavigableString, Tag
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph
from PIL import Image, ImageOps, UnidentifiedImageError

from raglab.generation import GenerationError
from raglab.http_client import pooled_client
from raglab.i18n import tr
from raglab.models import Document, TextUnit, digest
from raglab.parsing import MAX_FILE_BYTES, canonicalize
from raglab.pdf_ai import OpenRouterParser
from raglab.pdf_models import ParseConfig, table_blocks
from raglab.providers import resolve_vision_identity

VERSION = "office-web-v1"
OFFICE_WEB_SUFFIXES = (".docx", ".xlsx", ".csv", ".pptx", ".html", ".htm")
SUFFIX_TO_FORMAT = {
    ".docx": "docx",
    ".xlsx": "xlsx",
    ".csv": "csv",
    ".pptx": "pptx",
    ".html": "html",
    ".htm": "html",
}

URL_TIMEOUT_SECONDS = 15.0
MAX_URL_BYTES = MAX_FILE_BYTES
MAX_REDIRECTS = 3
ALLOWED_URL_CONTENT_TYPES = {"text/html", "application/xhtml+xml", "text/plain"}

_VISION_TASKS = {
    "description": "Describe the image faithfully, including chart axes and diagram relationships.",
    "description_ocr": "Describe the image and separately transcribe visible text and numbers.",
    "ocr": "Transcribe visible text and numbers only.",
    "regions": "Describe each meaningful panel as a separate image element.",
}
_INLINE_TAGS = frozenset(
    {
        "a", "abbr", "b", "br", "code", "em", "i", "kbd", "label", "mark",
        "q", "s", "small", "span", "strong", "sub", "sup", "time", "u",
    }
)


def is_office_web(name: str) -> bool:
    """Restituisce True se il nome file appartiene ai formati Office o HTML."""
    return Path(name).suffix.lower() in SUFFIX_TO_FORMAT


def detect_office_web_format(name: str) -> str:
    """Restituisce il formato canonico per file Office o HTML."""
    suffix = Path(name).suffix.lower()
    if suffix not in SUFFIX_TO_FORMAT:
        raise ValueError(
            tr(
                f"Formato Office/Web non supportato: {suffix}",
                f"Unsupported Office/Web format: {suffix}",
            )
        )
    return SUFFIX_TO_FORMAT[suffix]


def _decode_text_bytes(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


def _check_size(name: str, raw: bytes) -> None:
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError(
            tr(
                f"File oltre il limite di 20 MiB: {name}",
                f"File exceeds the 20 MiB limit: {name}",
            )
        )


def _vision_task(config: ParseConfig) -> str:
    base = _VISION_TASKS.get(config.image_strategy, _VISION_TASKS["description"])
    prompt = config.vision_prompt.strip()
    return f"{base}\n{prompt}" if prompt else base


def _normalize_office_image(blob: bytes, max_side: int) -> bytes:
    if len(blob) > MAX_FILE_BYTES:
        raise ValueError(tr("Immagine incorporata oltre 20 MiB", "Embedded image exceeds 20 MiB"))
    try:
        with Image.open(io.BytesIO(blob)) as source:
            if source.width * source.height > 16000000:
                raise ValueError(
                    tr(
                        "Immagine incorporata oltre 16 megapixel",
                        "Embedded image exceeds 16 megapixels",
                    )
                )
            image = ImageOps.exif_transpose(source).convert("RGB")
            image.thumbnail((max_side, max_side))
            out = io.BytesIO()
            image.save(out, format="PNG")
            return out.getvalue()
    except (UnidentifiedImageError, OSError) as error:
        raise ValueError(
            tr("Formato immagine incorporata non leggibile", "Unreadable embedded image format")
        ) from error


def _docx_heading_level(paragraph: Paragraph) -> int | None:
    style_name = ((paragraph.style.name or "") if paragraph.style else "").strip()
    match = re.match(r"^(?:Heading|Titolo)\s*([1-6])$", style_name, re.I)
    if match:
        return int(match.group(1))
    if style_name.casefold() in {"title", "titolo"}:
        return 1
    p_pr = paragraph._p.pPr
    if p_pr is not None:
        outline = p_pr.find("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}outlineLvl")
        if outline is not None:
            val = outline.get("{http://schemas.openxmlformats.org/wordprocessingml/2006/main}val")
            if val is not None and val.isdigit():
                level = int(val) + 1
                if 1 <= level <= 6:
                    return level
    return None


def _docx_embedded_images(document) -> list[bytes]:
    blobs, seen = [], set()
    for rel in document.part.rels.values():
        if not str(rel.reltype).endswith("/image"):
            continue
        blob = rel.target_part.blob
        token = digest(blob)
        if token in seen:
            continue
        seen.add(token)
        blobs.append(blob)
    return blobs


def _pptx_iter_shapes(shapes):
    for shape in shapes:
        if hasattr(shape, "shapes"):
            yield from _pptx_iter_shapes(shape.shapes)
        else:
            yield shape


def _pptx_slide_images(slide) -> list[bytes]:
    blobs, seen = [], set()
    for shape in _pptx_iter_shapes(slide.shapes):
        if hasattr(shape, "image"):
            blob = shape.image.blob
            token = digest(blob)
            if token not in seen:
                seen.add(token)
                blobs.append(blob)
    return blobs


def _normalize_grid(rows: list[list[str]]) -> list[list[str]]:
    if not rows:
        return []
    width = max(len(r) for r in rows)
    return [r + [""] * (width - len(r)) for r in rows]


def _resolve_headers(grid: list[list[str]], config: ParseConfig) -> tuple[list[str], int]:
    width = len(grid[0])
    count = min(config.header_rows, len(grid)) if config.header_policy == "first_rows" else 0
    if config.header_policy == "explicit":
        if len(config.explicit_headers) != width:
            raise ValueError("Le intestazioni esplicite devono corrispondere al numero di colonne")
        headers = list(config.explicit_headers)
    else:
        headers = [
            " / ".join(dict.fromkeys(r[j] for r in grid[:count] if r[j])) or f"Colonna {j + 1}"
            for j in range(width)
        ]
    headers = [h if headers.count(h) == 1 else f"{h} [{j + 1}]" for j, h in enumerate(headers)]
    return headers, count


def _escape_md_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", "<br>")


def _format_sheet_blocks(
    sheet_name: str, rows: list[list[str]], config: ParseConfig
) -> tuple[str, dict[str, str], str | None]:
    grid = _normalize_grid(rows)
    headers, header_count = _resolve_headers(grid, config)
    data_rows = grid[header_count:]
    total_data_rows = len(data_rows)
    truncated = total_data_rows > config.max_rows_per_sheet
    kept_data = data_rows[: config.max_rows_per_sheet]
    warning = (
        tr(
            f"Foglio '{sheet_name}': troncato a {config.max_rows_per_sheet} righe "
            f"(totali {total_data_rows}); alcune righe non sono state indicizzate.",
            f"Sheet '{sheet_name}': truncated to {config.max_rows_per_sheet} rows "
            f"(total {total_data_rows}); some rows were not indexed.",
        )
        if truncated
        else None
    )
    if config.table_strategy in {"key_value", "json", "html", "plain", "dual"}:
        blocks = table_blocks(grid[:header_count] + kept_data, config, f"sheet: {sheet_name}")
        content = "\n\n".join(blocks)
    else:
        header_line = "| " + " | ".join(_escape_md_cell(h) for h in headers) + " |"
        sep_line = "| " + " | ".join(["---"] * len(headers)) + " |"
        if not kept_data:
            content = f"sheet: {sheet_name}\n{header_line}\n{sep_line}"
        else:
            rendered_blocks = []
            for start in range(0, len(kept_data), config.rows_per_block):
                slice_rows = kept_data[start : start + config.rows_per_block]
                body_lines = [
                    "| " + " | ".join(_escape_md_cell(c) for c in row) + " |" for row in slice_rows
                ]
                rendered_blocks.append(
                    f"sheet: {sheet_name} (righe {start + 1}-{start + len(slice_rows)})\n"
                    f"{header_line}\n{sep_line}\n" + "\n".join(body_lines)
                )
            content = "\n\n".join(rendered_blocks)
    meta = {
        "sheet": sheet_name,
        "rows": str(len(kept_data)),
        "total_rows": str(total_data_rows),
        "truncated": "true" if truncated else "false",
    }
    return content, meta, warning


def _extract_xlsx_sheets(
    raw: bytes, config: ParseConfig, check_cancelled=None
) -> list[tuple[str, list[list[str]]]]:
    wb = openpyxl.load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    sheets = []
    try:
        for sheet_name in wb.sheetnames:
            if check_cancelled is not None:
                check_cancelled()
            ws = wb[sheet_name]
            rows: list[list[str]] = []
            for idx, row in enumerate(ws.iter_rows(values_only=True)):
                if check_cancelled is not None and idx % 500 == 0:
                    check_cancelled()
                cleaned = ["" if c is None else str(c).strip() for c in row]
                while cleaned and not cleaned[-1]:
                    cleaned.pop()
                if any(cleaned):
                    rows.append(cleaned)
            if rows:
                sheets.append((sheet_name, rows))
    finally:
        wb.close()
    return sheets


def _extract_csv_rows(raw: bytes, check_cancelled=None) -> list[list[str]]:
    decoded = _decode_text_bytes(raw)
    sample = decoded[:4096]
    delimiter = ","
    if sample.strip():
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
            if dialect.delimiter in {",", ";", "\t", "|"}:
                delimiter = dialect.delimiter
        except csv.Error:
            delimiter = ","
    rows: list[list[str]] = []
    for idx, row in enumerate(csv.reader(io.StringIO(decoded), delimiter=delimiter)):
        if check_cancelled is not None and idx % 500 == 0:
            check_cancelled()
        cleaned = [cell.strip() for cell in row]
        while cleaned and not cleaned[-1]:
            cleaned.pop()
        if any(cleaned):
            rows.append(cleaned)
    return rows


def _extract_html_elements(raw: bytes, config: ParseConfig, check_cancelled=None):
    decoded = html_lib.unescape(_decode_text_bytes(raw))
    soup = BeautifulSoup(decoded, "html.parser")
    for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()
    for tag_name in config.html_exclude_tags:
        cleaned = tag_name.strip().lower()
        if not cleaned:
            continue
        for tag in soup.find_all(cleaned):
            tag.decompose()
    warnings: list[str] = []
    selector = config.html_main_selector.strip()
    if selector:
        try:
            roots = soup.select(selector)
        except Exception as error:
            if config.on_error == "stop":
                raise ValueError(
                    tr(
                        f"Selettore CSS non valido '{selector}': {error}",
                        f"Invalid CSS selector '{selector}': {error}",
                    )
                ) from None
            warnings.append(
                tr(
                    f"Selettore CSS non valido '{selector}'; usato l'intero documento.",
                    f"Invalid CSS selector '{selector}'; falling back to full document.",
                )
            )
            roots = [soup.body or soup]
        else:
            if not roots:
                warnings.append(
                    tr(
                        f"Selettore '{selector}' non trovato nell'HTML; usato l'intero documento.",
                        f"Selector '{selector}' not found in HTML; falling back to full document.",
                    )
                )
                roots = [soup.body or soup]
    else:
        roots = [soup.body or soup]

    events: list[dict] = []
    hierarchy: list[tuple[int, str]] = []
    text_buf: list[str] = []
    table_count = 0

    def current_section() -> str | None:
        return " / ".join(title for _, title in hierarchy) if hierarchy else None

    def flush_text():
        joined = "\n\n".join(part for part in text_buf if part.strip()).strip()
        text_buf.clear()
        if joined:
            events.append({"kind": "text", "text": joined, "section": current_section()})

    def inline_text(node: Tag | NavigableString) -> str:
        if isinstance(node, Tag):
            return " ".join(node.get_text(" ", strip=True).split())
        return " ".join(str(node).split())

    def format_list(list_tag: Tag, ordered: bool, depth: int = 0) -> list[str]:
        lines = []
        indent = "  " * depth
        counter = 1
        for li in list_tag.find_all("li", recursive=False):
            nested_lists = [c for c in li.children if isinstance(c, Tag) and c.name in {"ul", "ol"}]
            own_parts = []
            for child in li.children:
                if isinstance(child, Tag) and child.name in {"ul", "ol"}:
                    continue
                part = inline_text(child)
                if part:
                    own_parts.append(part)
            own = " ".join(own_parts).strip()
            if own:
                prefix = f"{counter}." if ordered else "-"
                lines.append(f"{indent}{prefix} {own}")
                counter += 1
            for nl in nested_lists:
                lines.extend(format_list(nl, nl.name == "ol", depth + 1))
        return lines

    def walk(node: Tag):
        nonlocal table_count
        if check_cancelled is not None:
            check_cancelled()
        inline_run: list[str] = []

        def flush_inline():
            if inline_run:
                joined = " ".join(inline_run).strip()
                inline_run.clear()
                if joined:
                    text_buf.append(joined)

        for child in node.children:
            if isinstance(child, Comment):
                continue
            if isinstance(child, NavigableString):
                piece = " ".join(str(child).split())
                if piece:
                    inline_run.append(piece)
                continue
            if not isinstance(child, Tag):
                continue
            name = (child.name or "").lower()
            if name in _INLINE_TAGS:
                if name == "br":
                    flush_inline()
                else:
                    piece = inline_text(child)
                    if piece:
                        inline_run.append(piece)
                continue
            flush_inline()
            if name in {"h1", "h2", "h3", "h4", "h5", "h6"}:
                heading = inline_text(child)
                if heading:
                    flush_text()
                    level = int(name[1])
                    while hierarchy and hierarchy[-1][0] >= level:
                        hierarchy.pop()
                    hierarchy.append((level, heading))
                    text_buf.append(f"{'#' * level} {heading}")
            elif name == "table":
                rows = []
                for tr in child.find_all("tr"):
                    cells = [inline_text(c) for c in tr.find_all(["th", "td"], recursive=False)]
                    if not cells:
                        cells = [inline_text(c) for c in tr.find_all(["th", "td"])]
                    if any(cells):
                        rows.append(cells)
                if rows:
                    flush_text()
                    table_count += 1
                    events.append(
                        {
                            "kind": "table",
                            "rows": rows,
                            "section": current_section(),
                            "label": f"Tabella {table_count}",
                        }
                    )
            elif name in {"ul", "ol"}:
                items = format_list(child, ordered=(name == "ol"))
                if items:
                    text_buf.append("\n".join(items))
            elif name == "pre":
                raw_pre = child.get_text().strip("\n")
                if raw_pre.strip():
                    text_buf.append(raw_pre)
            elif name in {"p", "blockquote"}:
                p_text = inline_text(child)
                if p_text:
                    text_buf.append(p_text)
            else:
                walk(child)
        flush_inline()

    for root in roots:
        if isinstance(root, Tag):
            walk(root)
    flush_text()
    return events, warnings


def _process_image_list(
    blobs: list[bytes],
    *,
    config: ParseConfig,
    store,
    ledger,
    parser,
    context: str,
    page: int | None,
    section: str | None,
    label_prefix: str,
    append_unit,
    warnings: list[str],
    check_cancelled=None,
    vision_model: str = "",
) -> None:
    for idx, blob in enumerate(blobs, 1):
        if check_cancelled is not None:
            check_cancelled()
        try:
            png_bytes = _normalize_office_image(blob, config.max_image_side)
        except ValueError as error:
            if config.on_error == "stop":
                raise
            warnings.append(f"{label_prefix} {idx}: {error}")
            continue
        artifact = store.put_bytes(png_bytes)
        if config.image_strategy == "caption":
            append_unit(
                f"Immagine {idx}\nContesto:\n{context[:config.image_context_chars]}",
                page=page,
                section=section,
                metadata={
                    "element_type": "image",
                    "evidence_type": "extracted",
                    "image_artifact": artifact,
                },
            )
            continue
        task = _vision_task(config)
        try:
            elements, output = parser.parse(
                png_bytes, "image/png", task, context[: config.image_context_chars], ledger
            )
        except (GenerationError, ValueError) as error:
            if config.on_error == "stop":
                raise
            warnings.append(f"{label_prefix} {idx}: {error}")
            continue
        for element in elements:
            is_ocr = config.image_strategy == "ocr" or (
                config.image_strategy == "description_ocr" and element.kind in {"text", "ocr"}
            )
            elem_type = (
                "ocr"
                if is_ocr
                else element.kind
                if element.kind in {"image", "diagram", "table"}
                else "image"
            )
            values = table_blocks(element.rows, config) if element.rows else [element.text]
            for val in values:
                append_unit(
                    val,
                    page=page,
                    section=section,
                    metadata={
                        "element_type": elem_type,
                        "evidence_type": "model_ocr" if is_ocr else "model_description",
                        "image_artifact": artifact,
                        "model": element.model or vision_model or config.model or "",
                        "parser_output_artifact": output,
                    },
                )


def office_web_plan(name: str, raw: bytes, config: ParseConfig, store=None) -> dict:
    """Calcola il piano gratuito (senza inferenza LLM) per file Office e HTML."""
    _check_size(name, raw)
    fmt = detect_office_web_format(name)
    pages, tables, images, text_chars = 0, 0, 0, 0
    warnings: list[str] = []

    if fmt == "docx":
        document = docx.Document(io.BytesIO(raw))
        tables = len(document.tables)
        text_chars = sum(len(p.text) for p in document.paragraphs)
        if config.office_extract_images and config.image_strategy != "skip":
            images = len(_docx_embedded_images(document))
    elif fmt == "xlsx":
        sheets = _extract_xlsx_sheets(raw, config)
        pages = len(sheets)
        tables = len(sheets)
        for sheet_name, rows in sheets:
            content, _, warning = _format_sheet_blocks(sheet_name, rows, config)
            text_chars += len(content)
            if warning:
                warnings.append(warning)
    elif fmt == "csv":
        rows = _extract_csv_rows(raw)
        pages = 1 if rows else 0
        tables = 1 if rows else 0
        if rows:
            content, _, warning = _format_sheet_blocks("CSV", rows, config)
            text_chars = len(content)
            if warning:
                warnings.append(warning)
    elif fmt == "pptx":
        prs = pptx.Presentation(io.BytesIO(raw))
        pages = len(prs.slides)
        for slide in prs.slides:
            for shape in _pptx_iter_shapes(slide.shapes):
                if shape.has_table:
                    tables += 1
                elif shape.has_text_frame:
                    text_chars += len(shape.text_frame.text)
            if config.include_speaker_notes and slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                text_chars += len(slide.notes_slide.notes_text_frame.text)
            if config.office_extract_images and config.image_strategy != "skip":
                images += len(_pptx_slide_images(slide))
    elif fmt == "html":
        events, html_warnings = _extract_html_elements(raw, config)
        warnings.extend(html_warnings)
        tables = sum(1 for e in events if e["kind"] == "table")
        text_chars = sum(len(e.get("text", "")) for e in events)

    extract_images = config.office_extract_images and config.image_strategy not in {"skip", "caption"}
    calls = images if extract_images else 0
    return {
        "name": name,
        "format": fmt,
        "pages": pages,
        "tables": tables,
        "images": images,
        "max_api_calls": calls,
        "warnings": warnings,
        "text_chars": text_chars,
    }


def parse_office_web(
    name: str,
    raw: bytes,
    config: ParseConfig,
    store,
    ledger,
    parser=None,
    *,
    check_cancelled=None,
    metadata: dict[str, str] | None = None,
) -> Document:
    """Estrae testo canonico e TextUnit da DOCX, XLSX, CSV, PPTX e HTML."""
    _check_size(name, raw)
    fmt = detect_office_web_format(name)
    extra_metadata = {str(k): str(v) for k, v in (metadata or {}).items()}
    vision_id = resolve_vision_identity(store, config)
    identity = {
        "raw": digest(raw),
        "name": name,
        "format": fmt,
        "config": config.model_dump(),
        "version": VERSION,
        "metadata": extra_metadata,
        "provider_id": vision_id["provider_id"],
        "model": vision_id["model"],
        "providers": vision_id["providers"],
    }
    key = digest(identity)
    if store is not None:
        cached = store.get_knowledge_cache(key)
        if cached:
            return Document.model_validate(cached["value"]["document"])

    text = ""
    units: list[TextUnit] = []
    warnings: list[str] = []

    def append_unit(
        value: str,
        *,
        page: int | None = None,
        section: str | None = None,
        unit_meta: dict[str, str] | None = None,
        metadata: dict[str, str] | None = None,
    ) -> None:
        nonlocal text
        cleaned = canonicalize(value).strip()
        if not cleaned:
            return
        start = len(text)
        text += cleaned + "\n\n"
        merged_meta = {
            "parser": VERSION,
            "element_id": digest({"source": key, "start": start}),
            **(unit_meta or {}),
            **(metadata or {}),
        }
        units.append(TextUnit(start=start, end=len(text), page=page, section=section, metadata=merged_meta))

    if fmt == "docx":
        document = docx.Document(io.BytesIO(raw))
        hierarchy: list[tuple[int, str]] = []
        buf: list[str] = []
        table_idx = 0

        def current_sec() -> str | None:
            return " / ".join(h for _, h in hierarchy) if hierarchy else None

        def flush_docx_buf():
            if buf:
                append_unit(
                    "\n\n".join(buf),
                    section=current_sec(),
                    unit_meta={"element_type": "text", "evidence_type": "extracted"},
                )
                buf.clear()

        for child in document.element.body:
            if check_cancelled is not None:
                check_cancelled()
            if isinstance(child, CT_P):
                para = Paragraph(child, document)
                p_text = para.text.strip()
                if not p_text:
                    continue
                level = _docx_heading_level(para)
                if level is not None:
                    flush_docx_buf()
                    while hierarchy and hierarchy[-1][0] >= level:
                        hierarchy.pop()
                    hierarchy.append((level, p_text))
                    buf.append(f"{'#' * level} {p_text}")
                else:
                    buf.append(p_text)
            elif isinstance(child, CT_Tbl):
                tbl = Table(child, document)
                rows = [[cell.text.strip() for cell in row.cells] for row in tbl.rows]
                if not any(any(c for c in r) for r in rows):
                    continue
                flush_docx_buf()
                table_idx += 1
                sec = current_sec()
                table_artifact = store.put_json({"rows": rows}) if store is not None else None
                for block in table_blocks(rows, config, f"Tabella {table_idx}"):
                    t_meta = {"element_type": "table", "evidence_type": "reconstructed"}
                    if table_artifact:
                        t_meta["table_artifact"] = table_artifact
                    append_unit(
                        block,
                        section=" / ".join(filter(None, [sec, "Tabella"])),
                        unit_meta=t_meta,
                    )
        flush_docx_buf()

        if config.office_extract_images and config.image_strategy != "skip":
            blobs = _docx_embedded_images(document)
            if blobs:
                active_parser = parser or OpenRouterParser(config)
                _process_image_list(
                    blobs,
                    config=config,
                    store=store,
                    ledger=ledger,
                    parser=active_parser,
                    context=text,
                    page=None,
                    section=current_sec() or "Immagine",
                    label_prefix="Immagine DOCX",
                    append_unit=lambda v, page=None, section=None, metadata=None: append_unit(
                        v, page=page, section=section, metadata=metadata
                    ),
                    warnings=warnings,
                    check_cancelled=check_cancelled,
                    vision_model=vision_id["model"],
                )

    elif fmt == "xlsx":
        sheets = _extract_xlsx_sheets(raw, config, check_cancelled=check_cancelled)
        for sheet_name, rows in sheets:
            if check_cancelled is not None:
                check_cancelled()
            content, meta, warning = _format_sheet_blocks(sheet_name, rows, config)
            if warning:
                warnings.append(warning)
            capped_rows = rows[: config.max_rows_per_sheet + 5]
            table_artifact = store.put_json({"rows": capped_rows}) if store else None
            u_meta = {"element_type": "table", "evidence_type": "extracted", **meta}
            if table_artifact:
                u_meta["table_artifact"] = table_artifact
            append_unit(content, section=f"sheet: {sheet_name}", unit_meta=u_meta)

    elif fmt == "csv":
        rows = _extract_csv_rows(raw, check_cancelled=check_cancelled)
        if rows:
            content, meta, warning = _format_sheet_blocks("CSV", rows, config)
            if warning:
                warnings.append(warning)
            capped_rows = rows[: config.max_rows_per_sheet + 5]
            table_artifact = store.put_json({"rows": capped_rows}) if store else None
            u_meta = {"element_type": "table", "evidence_type": "extracted", **meta}
            if table_artifact:
                u_meta["table_artifact"] = table_artifact
            append_unit(content, section="sheet: CSV", unit_meta=u_meta)

    elif fmt == "pptx":
        prs = pptx.Presentation(io.BytesIO(raw))
        for slide_num, slide in enumerate(prs.slides, 1):
            if check_cancelled is not None:
                check_cancelled()
            parts: list[str] = []
            table_idx = 0
            for shape in _pptx_iter_shapes(slide.shapes):
                if shape.has_table:
                    rows = [[cell.text.strip() for cell in row.cells] for row in shape.table.rows]
                    if any(any(c for c in r) for r in rows):
                        table_idx += 1
                        parts.extend(table_blocks(rows, config, f"Slide {slide_num} · Tabella {table_idx}"))
                elif shape.has_text_frame:
                    paragraphs = [p.text.strip() for p in shape.text_frame.paragraphs if p.text.strip()]
                    if paragraphs:
                        parts.append("\n".join(paragraphs))
            if config.include_speaker_notes and slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                notes = slide.notes_slide.notes_text_frame.text.strip()
                if notes:
                    parts.append(f"Note relatore:\n{notes}")
            slide_text = "\n\n".join(parts).strip()
            if slide_text:
                append_unit(
                    slide_text,
                    page=slide_num,
                    section=f"slide: {slide_num}",
                    unit_meta={
                        "element_type": "text",
                        "evidence_type": "extracted",
                        "slide": str(slide_num),
                    },
                )
            if config.office_extract_images and config.image_strategy != "skip":
                blobs = _pptx_slide_images(slide)
                if blobs:
                    active_parser = parser or OpenRouterParser(config)
                    _process_image_list(
                        blobs,
                        config=config,
                        store=store,
                        ledger=ledger,
                        parser=active_parser,
                        context=slide_text,
                        page=slide_num,
                        section=f"slide: {slide_num}",
                        label_prefix=f"Slide {slide_num} · Immagine",
                        append_unit=lambda v, page=None, section=None, metadata=None: append_unit(
                            v, page=page, section=section, metadata=metadata
                        ),
                        warnings=warnings,
                        check_cancelled=check_cancelled,
                        vision_model=vision_id["model"],
                    )

    elif fmt == "html":
        events, html_warnings = _extract_html_elements(raw, config, check_cancelled=check_cancelled)
        warnings.extend(html_warnings)
        for event in events:
            if check_cancelled is not None:
                check_cancelled()
            if event["kind"] == "table":
                table_artifact = store.put_json({"rows": event["rows"]}) if store is not None else None
                for block in table_blocks(event["rows"], config, event["label"]):
                    t_meta = {"element_type": "table", "evidence_type": "reconstructed"}
                    if table_artifact:
                        t_meta["table_artifact"] = table_artifact
                    append_unit(
                        block,
                        section=" / ".join(filter(None, [event["section"], "Tabella"])),
                        unit_meta=t_meta,
                    )
            else:
                append_unit(
                    event["text"],
                    section=event["section"],
                    unit_meta={"element_type": "text", "evidence_type": "extracted"},
                )

    if not text.strip():
        raise ValueError(f"Nessun contenuto estraibile dal documento {fmt.upper()}: {name}")

    report = {
        "version": VERSION,
        "format": fmt,
        "config": config.model_dump(),
        "warnings": warnings,
        "complete": not warnings,
        "element_boundaries": True,
        "cache_key": key,
    }
    document = Document(
        id=digest({**identity, "canonical": digest(text)}),
        name=name,
        raw_hash=digest(raw),
        canonical_hash=digest(text.encode("utf-8")),
        parser=VERSION,
        format=fmt,
        text=text,
        units=tuple(units),
        metadata=extra_metadata,
        parse_report=report,
    )
    if store is not None:
        store.put_bytes(raw)
        store.cache_knowledge(key, {"document": document.model_dump()})
    return document


def _is_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    mapped = getattr(ip, "ipv4_mapped", None)
    if mapped is not None and _is_blocked_ip(mapped):
        return True
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_multicast
        or ip.is_unspecified
        or not ip.is_global
    )


def _validate_public_url(url: str) -> urllib.parse.SplitResult:
    cleaned = url.strip()
    if not cleaned:
        raise ValueError(tr("Inserisci un URL valido", "Enter a valid URL"))
    try:
        parsed = urllib.parse.urlsplit(cleaned)
    except ValueError:
        raise ValueError(tr("URL non valido", "Invalid URL")) from None
    if parsed.scheme.lower() not in {"http", "https"}:
        raise ValueError(
            tr(
                "Sono consentiti soltanto URL http:// o https://",
                "Only http:// and https:// URLs are allowed",
            )
        )
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise ValueError(
            tr(
                "URL con credenziali incorporate non consentiti",
                "URLs with embedded credentials are not allowed",
            )
        )
    hostname = parsed.hostname
    if not hostname:
        raise ValueError(tr("URL privo di host valido", "URL is missing a valid host"))
    try:
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    except ValueError:
        raise ValueError(tr("Porta URL non valida", "Invalid URL port")) from None
    lower_host = hostname.lower().rstrip(".")
    if lower_host == "localhost" or lower_host.endswith(".localhost"):
        raise ValueError(
            tr(
                "Indirizzi localhost/privati bloccati per sicurezza (anti-SSRF)",
                "Localhost/private addresses are blocked for security (anti-SSRF)",
            )
        )
    try:
        literal_ip = ipaddress.ip_address(hostname.strip("[]"))
    except ValueError:
        literal_ip = None
    if literal_ip is not None and _is_blocked_ip(literal_ip):
        raise ValueError(
            tr(
                f"Indirizzo IP privato o riservato bloccato (anti-SSRF): {hostname}",
                f"Private or reserved IP address blocked (anti-SSRF): {hostname}",
            )
        )
    try:
        addrinfo = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except OSError:
        raise ValueError(
            tr(
                f"Impossibile risolvere l'host dell'URL: {hostname}",
                f"Could not resolve URL host: {hostname}",
            )
        ) from None
    if not addrinfo:
        raise ValueError(
            tr(
                f"Nessun indirizzo risolto per l'host: {hostname}",
                f"No address resolved for host: {hostname}",
            )
        )
    for entry in addrinfo:
        ip_raw = entry[4][0].split("%", 1)[0]
        try:
            resolved_ip = ipaddress.ip_address(ip_raw)
        except ValueError:
            raise ValueError(
                tr(
                    f"Indirizzo risolto non valido per {hostname}",
                    f"Invalid resolved address for {hostname}",
                )
            ) from None
        if _is_blocked_ip(resolved_ip):
            raise ValueError(
                tr(
                    f"Indirizzo privato, loopback o link-local bloccato (anti-SSRF): {ip_raw}",
                    f"Private, loopback, or link-local address blocked (anti-SSRF): {ip_raw}",
                )
            )
    return parsed


def _snapshot_filename(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    host = re.sub(r"[^a-zA-Z0-9.-]+", "_", parsed.hostname or "page").strip("_") or "page"
    path = re.sub(r"[^a-zA-Z0-9._-]+", "_", parsed.path.strip("/")).strip("_")
    base = f"{host}_{path}" if path else host
    if not base.lower().endswith((".html", ".htm")):
        base += ".html"
    return base[:140]


def fetch_url_snapshot(url: str, *, transport: httpx.BaseTransport | None = None) -> dict:
    """Scarica una singola pagina pubblica HTML/testo con controllo anti-SSRF su host e redirect."""
    current_url = url.strip()
    redirects = 0
    headers = {
        "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9",
        "User-Agent": "AI-Studio-RAGLab/1.0",
    }
    with pooled_client(timeout=URL_TIMEOUT_SECONDS, transport=transport, follow_redirects=False) as client:
        while True:
            _validate_public_url(current_url)
            try:
                with client.stream("GET", current_url, headers=headers) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        location = response.headers.get("location")
                        if not location:
                            raise ValueError(
                                tr(
                                    "Redirect HTTP privo di intestazione Location",
                                    "HTTP redirect is missing a Location header",
                                )
                            )
                        if redirects >= MAX_REDIRECTS:
                            raise ValueError(
                                tr(
                                    f"Troppi redirect HTTP (massimo {MAX_REDIRECTS})",
                                    f"Too many HTTP redirects (max {MAX_REDIRECTS})",
                                )
                            )
                        current_url = urllib.parse.urljoin(current_url, location)
                        _validate_public_url(current_url)
                        redirects += 1
                        continue
                    if response.status_code >= 400:
                        raise ValueError(
                            tr(
                                f"Download URL fallito: HTTP {response.status_code}",
                                f"URL download failed: HTTP {response.status_code}",
                            )
                        )
                    ctype = (response.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
                    if ctype and ctype not in ALLOWED_URL_CONTENT_TYPES:
                        raise ValueError(
                            tr(
                                f"Content-Type non supportato per snapshot web: {ctype}",
                                f"Unsupported Content-Type for web snapshot: {ctype}",
                            )
                        )
                    content_length = response.headers.get("content-length")
                    if content_length and content_length.isdigit() and int(content_length) > MAX_URL_BYTES:
                        raise ValueError(
                            tr(
                                "La pagina supera il limite massimo di 20 MiB",
                                "Page exceeds maximum size limit of 20 MiB",
                            )
                        )
                    buf = bytearray()
                    for chunk in response.iter_bytes():
                        buf.extend(chunk)
                        if len(buf) > MAX_URL_BYTES:
                            raise ValueError(
                                tr(
                                    "La pagina supera il limite massimo di 20 MiB",
                                    "Page exceeds maximum size limit of 20 MiB",
                                )
                            )
                    raw = bytes(buf)
                    break
            except httpx.TimeoutException:
                raise ValueError(
                    tr(
                        "Timeout durante il download dell'URL (15s)",
                        "Timeout while downloading URL (15s)",
                    )
                ) from None
            except httpx.RequestError as error:
                raise ValueError(
                    tr(
                        f"Errore di rete durante il download dell'URL: {error}",
                        f"Network error while downloading URL: {error}",
                    )
                ) from None

    if not raw.strip():
        raise ValueError(tr("La pagina scaricata è vuota", "Downloaded page is empty"))
    fetched_at = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    return {
        "raw": raw,
        "source_url": current_url,
        "fetched_at": fetched_at,
        "content_type": ctype or "text/html",
        "filename": _snapshot_filename(current_url),
    }
