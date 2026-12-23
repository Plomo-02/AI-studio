from __future__ import annotations

import io
import re
from pathlib import Path

from pypdf import PdfReader

from raglab.i18n import tr
from raglab.models import Document, TextUnit, digest

PARSER_VERSION = "canonical-v2"
MAX_FILE_BYTES = 20 * 1024 * 1024
OFFICE_WEB_SUFFIXES = (".docx", ".xlsx", ".csv", ".pptx", ".html", ".htm")
DOCUMENT_SUFFIXES = (".md", ".pdf", *OFFICE_WEB_SUFFIXES)


def canonicalize(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")


def parse_bytes(name: str, raw: bytes, metadata: dict[str, str] | None = None) -> Document:
    if len(raw) > MAX_FILE_BYTES:
        raise ValueError(
            tr(
                f"File oltre il limite di 20 MiB: {name}",
                f"File exceeds the 20 MiB limit: {name}",
            )
        )
    suffix = Path(name).suffix.lower()
    units = []
    if suffix == ".md":
        fmt = "markdown"
        text = canonicalize(raw.decode("utf-8-sig"))
        headings = {}
        hierarchy = []
        offset, fence = 0, None
        for line in text.splitlines(keepends=True):
            fenced = re.match(r"^ {0,3}(`{3,}|~{3,})", line)
            if fenced:
                marker = fenced.group(1)
                if fence is None:
                    fence = marker
                elif marker[0] == fence[0] and len(marker) >= len(fence):
                    fence = None
            elif fence is None and (match := re.match(r"^(#{1,6}) (.+)", line)):
                level, title = len(match.group(1)), match.group(2).strip()
                while hierarchy and hierarchy[-1][0] >= level:
                    hierarchy.pop()
                hierarchy.append((level, re.sub(r"\s*\{\s*#[^}]+\}\s*$", "", title)))
                headings[offset] = " / ".join(title for _, title in hierarchy)
            offset += len(line)
        boundaries = sorted({0, *headings, len(text)})
        for start, end in zip(boundaries, boundaries[1:], strict=False):
            units.append(TextUnit(start=start, end=end, section=headings.get(start)))
    elif suffix == ".pdf":
        fmt = "pdf"
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted:
            raise ValueError(
                tr(f"PDF cifrato non supportato: {name}", f"Encrypted PDF is not supported: {name}")
            )
        text = ""
        for number, page in enumerate(reader.pages, 1):
            extracted = canonicalize(page.extract_text() or "")
            start = len(text)
            text += extracted + "\n\n"
            units.append(TextUnit(start=start, end=len(text), page=number))
    elif suffix in OFFICE_WEB_SUFFIXES:
        from raglab.office_web_parsing import parse_office_web
        from raglab.pdf_models import ParseConfig

        return parse_office_web(
            name,
            raw,
            ParseConfig(ocr="off", image_strategy="skip", office_extract_images=False),
            store=None,
            ledger=None,
            metadata=metadata,
        )
    else:
        raise ValueError(
            tr(
                f"Formato non supportato: {suffix}; usare .md, .pdf, .docx, .xlsx, .csv, .pptx o .html",
                f"Unsupported format: {suffix}; use .md, .pdf, .docx, .xlsx, .csv, .pptx, or .html",
            )
        )
    if not text.strip():
        raise ValueError(
            tr(
                f"Nessun testo estraibile: {name}; OCR non implementato",
                f"No extractable text: {name}; OCR not enabled",
            )
        )
    raw_hash = digest(raw)
    canonical_hash = digest(text.encode("utf-8"))
    metadata = metadata or {}
    document_id = digest({"name": name, "raw": raw_hash, "parser": PARSER_VERSION, "metadata": metadata})
    return Document(
        id=document_id,
        name=name,
        raw_hash=raw_hash,
        canonical_hash=canonical_hash,
        parser=PARSER_VERSION,
        format=fmt,
        text=text,
        units=tuple(units),
        metadata=metadata,
    )


def parse_file(path: Path, name: str | None = None, metadata: dict[str, str] | None = None) -> Document:
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(
            tr(
                f"File oltre il limite di 20 MiB: {path.name}",
                f"File exceeds the 20 MiB limit: {path.name}",
            )
        )
    return parse_bytes(name or path.name, path.read_bytes(), metadata)
