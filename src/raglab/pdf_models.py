from __future__ import annotations

import html
import json
import re
from typing import Literal

from pydantic import Field

from raglab.i18n import tr
from raglab.models import Contract
from raglab.pipeline_models import ModelName, ProviderId


class ParseConfig(Contract):
    mode: Literal["text", "layout", "vision", "openrouter_pdf"] = "layout"
    table_detection: Literal["auto", "lines", "text", "none"] = "auto"
    markdown_tables: bool = True
    table_strategy: Literal["markdown", "header_rows", "key_value", "json", "html", "dual", "plain"] = (
        "header_rows"
    )
    header_policy: Literal["first_rows", "none", "explicit"] = "first_rows"
    header_rows: int = Field(default=1, ge=1, le=5)
    explicit_headers: tuple[str, ...] = ()
    rows_per_block: int = Field(default=1, ge=1, le=100)
    fill_merged_cells: bool = False
    image_strategy: Literal["description", "description_ocr", "ocr", "caption", "regions", "skip"] = (
        "description"
    )
    image_source: Literal["auto", "embedded", "page"] = "auto"
    image_context_chars: int = Field(default=1000, ge=0, le=5000)
    min_image_area: float = Field(default=0.01, ge=0, le=1)
    ocr: Literal["off", "auto", "all"] = "auto"
    min_text_chars: int = Field(default=32, ge=0, le=500)
    model: ModelName | None = None
    provider_id: ProviderId | None = None
    output_adapter: Literal["json", "markdown", "text", "auto"] = "json"
    pdf_engine: Literal["native", "cloudflare-ai", "mistral-ocr"] = "native"
    max_output_tokens: int = Field(default=4096, ge=256, le=16384)
    max_pages: int = Field(default=50, ge=1, le=300)
    dpi: int = Field(default=144, ge=72, le=216)
    max_image_side: int = Field(default=1600, ge=512, le=3000)
    on_error: Literal["stop", "skip"] = "stop"
    cache_revision: str = Field(default="pdf-elements-v1", min_length=1, max_length=100)
    max_rows_per_sheet: int = Field(default=5000, ge=10, le=100000)
    include_speaker_notes: bool = True
    html_exclude_tags: list[str] = Field(
        default_factory=lambda: ["script", "style", "nav", "footer", "aside", "noscript"]
    )
    html_main_selector: str = ""
    vision_prompt: str = ""
    office_extract_images: bool = False


class ParsingDefaults(Contract):
    config: ParseConfig = Field(default_factory=ParseConfig)
    max_calls: int = Field(default=30, ge=0, le=500)
    max_tokens: int = Field(default=300000, ge=1000, le=5000000)


def current_parsing_defaults(store=None):
    from raglab.runtime import settings

    current = settings.get()
    if isinstance(current, dict) and current.get("parsing_defaults"):
        return ParsingDefaults.model_validate(current["parsing_defaults"])
    if store is not None:
        return store.load_parsing_defaults()
    return ParsingDefaults()


class Element(Contract):
    kind: Literal["text", "table", "image", "diagram", "ocr"] = "text"
    text: str = Field(default="", max_length=100000)
    rows: tuple[tuple[str | None, ...], ...] = ()
    bbox: tuple[float, float, float, float] | None = None
    evidence_type: Literal["extracted", "reconstructed", "model_description", "model_ocr"] = "extracted"
    image_artifact: str | None = None
    model: str | None = None


def markdown_elements(text):
    lines, result, buffer = text.splitlines(), [], []

    def flush():
        value = "\n".join(buffer).strip()
        if value:
            result.append(Element(text=value, evidence_type="model_ocr"))
        buffer.clear()

    def cells(line):
        return [v.strip().replace("\\|", "|") for v in re.split(r"(?<!\\)\|", line.strip().strip("|"))]

    i = 0
    while i < len(lines):
        if (
            i + 1 < len(lines)
            and "|" in lines[i]
            and re.fullmatch(r"\s*\|?\s*:?-{3,}:?\s*(?:\|\s*:?-{3,}:?\s*)+\|?\s*", lines[i + 1])
        ):
            flush()
            rows = [cells(lines[i])]
            i += 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                rows.append(cells(lines[i]))
                i += 1
            result.append(Element(kind="table", rows=rows, evidence_type="model_ocr"))
        else:
            buffer.append(lines[i])
            i += 1
    flush()
    return result


def adapt_output(content: str, adapter: str, _depth=0) -> list[Element]:
    """Adattatori espliciti; nessun recupero euristico di JSON corrotto."""
    if _depth > 8:
        raise ValueError(
            tr(
                "Parser: troppi livelli di contenitori JSON",
                "Parser: too many nested JSON container levels",
            )
        )
    value = content.strip()
    if value.startswith("```") and value.endswith("```"):
        value = re.sub(r"^```(?:json|markdown|md|text)?\s*\n", "", value, count=1)[:-3].strip()
    if adapter in {"text", "markdown"}:
        if not value:
            raise ValueError(tr("Parser: risposta vuota", "Parser: empty response"))
        return (
            markdown_elements(value)
            if adapter == "markdown"
            else [Element(text=value, evidence_type="model_ocr")]
        )
    try:
        raw = json.loads(value)
    except (ValueError, TypeError):
        if adapter == "auto" and value and not value.startswith(("{", "[")):
            return markdown_elements(value)
        raise ValueError(
            tr(
                "Parser: JSON non valido; scegliere un adattatore compatibile",
                "Parser: invalid JSON; select a compatible adapter",
            )
        ) from None
    if isinstance(raw, dict):
        if "elements" in raw:
            raw = raw["elements"]
        elif "pages" in raw and isinstance(raw["pages"], list):
            if len(raw["pages"]) != 1:
                raise ValueError(
                    tr(
                        "Il parser deve restituire una sola pagina per richiesta",
                        "Parser must return a single page per request",
                    )
                )
            return adapt_output(json.dumps(raw["pages"][0]), "json", _depth + 1)
        elif isinstance(raw.get("markdown"), str):
            return adapt_output(raw["markdown"], "markdown", _depth + 1)
        elif isinstance(raw.get("text"), str):
            raw = [{"kind": "text", "text": raw.get("markdown", raw.get("text"))}]
        else:
            raise ValueError(
                tr("Parser: schema JSON non riconosciuto", "Parser: unrecognized JSON schema")
            )
    if not isinstance(raw, list) or len(raw) > 500:
        raise ValueError(
            tr("Parser: elenco di elementi non valido", "Parser: invalid list of elements")
        )
    result = []
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError(tr("Parser: elemento non strutturato", "Parser: unstructured element"))
        if not any(
            key in item
            for key in ("kind", "type", "text", "description", "rows", "elements", "pages", "markdown")
        ):
            raise ValueError(
                tr(
                    "Parser: campi dell'elemento non riconosciuti",
                    "Parser: unrecognized element fields",
                )
            )
        if any(key in item for key in ("elements", "pages", "markdown")) and not any(
            key in item for key in ("kind", "type", "text", "description", "rows")
        ):
            result.extend(adapt_output(json.dumps(item), "json", _depth + 1))
            continue
        kind = item.get("kind", item.get("type", "text"))
        kind = {"paragraph": "text", "figure": "image", "chart": "diagram"}.get(kind, kind)
        rows = item.get("rows", ())
        if rows and (
            not isinstance(rows, (list, tuple)) or any(not isinstance(r, (list, tuple)) for r in rows)
        ):
            raise ValueError(tr("Parser: righe tabella non valide", "Parser: invalid table rows"))
        if rows and sum(len(r) for r in rows) > 50000:
            raise ValueError(
                tr("Parser: tabella oltre il limite", "Parser: table exceeds limit")
            )
        element = Element(
            kind=kind,
            text=item.get("text", item.get("description", "")),
            rows=tuple(tuple(None if c is None else str(c) for c in r) for r in rows),
            evidence_type="model_description" if kind in {"image", "diagram"} else "model_ocr",
        )
        if element.text.strip() or element.rows:
            result.append(element)
    return result


def table_blocks(rows, config: ParseConfig, label="Tabella"):
    if not rows:
        return []
    width = max(map(len, rows))
    grid = [[str(c or "").strip() for c in row] + [""] * (width - len(row)) for row in rows]
    if config.fill_merged_cells:
        for i in range(1, len(grid)):
            for j in range(width):
                if not grid[i][j]:
                    grid[i][j] = grid[i - 1][j]
    count = min(config.header_rows, len(grid)) if config.header_policy == "first_rows" else 0
    headers = [
        " / ".join(dict.fromkeys(r[j] for r in grid[:count] if r[j])) or f"Colonna {j + 1}"
        for j in range(width)
    ]
    if config.header_policy == "explicit":
        if len(config.explicit_headers) != width:
            raise ValueError("Le intestazioni esplicite devono corrispondere al numero di colonne")
        headers = list(config.explicit_headers)
    # Conserva tutte le colonne anche con intestazioni duplicate.
    headers = [h if headers.count(h) == 1 else f"{h} [{j + 1}]" for j, h in enumerate(headers)]
    data = grid[count:]

    def escape(s):
        return s.replace("|", "\\|").replace("\n", "<br>")

    markdown = "| " + " | ".join(map(escape, headers)) + " |\n| " + " | ".join(["---"] * width) + " |\n"
    markdown += "\n".join("| " + " | ".join(map(escape, r)) + " |" for r in data)
    mode = config.table_strategy
    if mode == "plain":
        return [label + "\n" + "\n".join("\t".join(r) for r in grid)]
    if mode == "markdown":
        return [label + "\n" + markdown]
    if mode == "json":
        return [label + "\n" + json.dumps({"headers": headers, "rows": data}, ensure_ascii=False)]
    if mode == "html":
        return [
            label
            + "\n<table><thead><tr>"
            + "".join(f"<th>{html.escape(h)}</th>" for h in headers)
            + "</tr></thead><tbody>"
            + "".join("<tr>" + "".join(f"<td>{html.escape(c)}</td>" for c in r) + "</tr>" for r in data)
            + "</tbody></table>"
        ]
    blocks = [label + "\n" + markdown] if mode == "dual" else []
    for start in range(0, len(data), config.rows_per_block):
        group = []
        for i, row in enumerate(data[start : start + config.rows_per_block], start + 1):
            if mode == "key_value":
                group.append("; ".join(f"{h}: {c}" for h, c in zip(headers, row, strict=True)))
            else:
                group.append(
                    f"Riga {i}\n" + "\n".join(f"{h}: {c}" for h, c in zip(headers, row, strict=True))
                )
        blocks.append(label + "\n" + "\n\n".join(group))
    return blocks or [label + "\n" + markdown]
