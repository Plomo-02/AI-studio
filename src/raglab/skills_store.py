"""Skill library (`SKILL.md`): stdlib YAML frontmatter parser/serializer and workspace CRUD."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from types import MappingProxyType
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic import ValidationError as PydanticValidationError

from raglab.i18n import tr
from raglab.models import digest
from raglab.storage import ResourceNotFoundError, write_json

MAX_SKILL_BYTES = 512 * 1024
_SKILL_RUNTIME_FIELDS = ("name", "description", "instructions")
_KEY_LINE_RE = re.compile(r"^([A-Za-z0-9_.-]+)\s*:\s*(.*)$")


def _strip_quotes_and_comment(raw: str) -> str:
    text = raw.strip()
    if not text:
        return ""
    if text.startswith('"'):
        # Parse double-quoted YAML/JSON scalar with escape support.
        i = 1
        out: list[str] = []
        while i < len(text):
            ch = text[i]
            if ch == "\\" and i + 1 < len(text):
                nxt = text[i + 1]
                escapes = {"n": "\n", "t": "\t", "r": "\r", '"': '"', "\\": "\\"}
                out.append(escapes.get(nxt, nxt))
                i += 2
                continue
            if ch == '"':
                return "".join(out)
            out.append(ch)
            i += 1
        return text
    if text.startswith("'"):
        i = 1
        out = []
        while i < len(text):
            ch = text[i]
            if ch == "'" and i + 1 < len(text) and text[i + 1] == "'":
                out.append("'")
                i += 2
                continue
            if ch == "'":
                return "".join(out)
            out.append(ch)
            i += 1
        return text
    # Strip trailing inline comment only when preceded by whitespace.
    for idx, ch in enumerate(text):
        if ch == "#" and idx > 0 and text[idx - 1].isspace():
            return text[:idx].rstrip()
    return text


def _parse_scalar(raw: str) -> Any:
    stripped = raw.strip()
    if not stripped:
        return ""
    if (stripped.startswith('"') and stripped.endswith('"')) or (
        stripped.startswith("'") and stripped.endswith("'")
    ):
        return _strip_quotes_and_comment(stripped)
    if stripped.startswith("[") and stripped.endswith("]"):
        inner = stripped[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(part) for part in _split_inline_list(inner)]
    uncommented = _strip_quotes_and_comment(stripped)
    lowered = uncommented.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    if lowered in {"null", "~"}:
        return None
    if re.fullmatch(r"-?[0-9]+", uncommented):
        try:
            return int(uncommented)
        except ValueError:
            return uncommented
    if re.fullmatch(r"-?[0-9]+\.[0-9]+", uncommented):
        try:
            return float(uncommented)
        except ValueError:
            return uncommented
    return uncommented


def _split_inline_list(inner: str) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    quote: str | None = None
    i = 0
    while i < len(inner):
        ch = inner[i]
        if quote:
            current.append(ch)
            if ch == "\\" and quote == '"' and i + 1 < len(inner):
                current.append(inner[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in {'"', "'"}:
            quote = ch
            current.append(ch)
        elif ch == ",":
            parts.append("".join(current).strip())
            current = []
        else:
            current.append(ch)
        i += 1
    tail = "".join(current).strip()
    if tail:
        parts.append(tail)
    return parts


def _parse_yaml_frontmatter(lines: list[str]) -> dict[str, Any]:
    """Parse a clean subset of YAML frontmatter without external dependencies."""
    result: dict[str, Any] = {}
    idx = 0
    total = len(lines)

    def indent_of(line: str) -> int:
        return len(line) - len(line.lstrip(" "))

    def parse_block(base_indent: int) -> Any:
        nonlocal idx
        mapping: dict[str, Any] = {}
        items: list[Any] | None = None

        while idx < total:
            raw_line = lines[idx]
            stripped = raw_line.strip()
            if not stripped or stripped.startswith("#"):
                idx += 1
                continue
            cur_indent = indent_of(raw_line)
            if cur_indent < base_indent:
                break
            if stripped.startswith("- "):
                if mapping:
                    break
                if items is None:
                    items = []
                item_val = stripped[2:].strip()
                idx += 1
                if not item_val:
                    items.append(parse_block(cur_indent + 2))
                else:
                    items.append(_parse_scalar(item_val))
                continue
            if items is not None:
                break
            match = _KEY_LINE_RE.match(stripped)
            if not match:
                raise ValueError(
                    tr(
                        f"Riga frontmatter YAML non valida: {stripped[:120]}",
                        f"Invalid YAML frontmatter line: {stripped[:120]}",
                    )
                )
            key, rest = match.group(1), match.group(2).strip()
            idx += 1
            if rest in {"|", "|-", ">", ">-"}:
                block_lines: list[str] = []
                block_indent: int | None = None
                while idx < total:
                    nxt = lines[idx]
                    if not nxt.strip():
                        block_lines.append("")
                        idx += 1
                        continue
                    nxt_indent = indent_of(nxt)
                    if nxt_indent <= cur_indent:
                        break
                    if block_indent is None:
                        block_indent = nxt_indent
                    block_lines.append(nxt[block_indent:])
                    idx += 1
                joined = "\n".join(block_lines).strip() if rest.startswith("|") else " ".join(
                    line.strip() for line in block_lines if line.strip()
                )
                mapping[key] = joined
            elif rest == "":
                # Peek next non-empty line to see if nested block follows.
                peek = idx
                while peek < total and (not lines[peek].strip() or lines[peek].strip().startswith("#")):
                    peek += 1
                if peek < total and indent_of(lines[peek]) > cur_indent:
                    mapping[key] = parse_block(indent_of(lines[peek]))
                else:
                    mapping[key] = ""
            else:
                mapping[key] = _parse_scalar(rest)
        return items if items is not None else mapping

    parsed = parse_block(0)
    if not isinstance(parsed, dict):
        raise ValueError(
            tr(
                "Il frontmatter YAML di SKILL.md deve essere una mappa chiave/valore",
                "SKILL.md YAML frontmatter must be a key/value mapping",
            )
        )
    result.update(parsed)
    return result


class SkillPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120)
    description: str = Field(min_length=1, max_length=2000)
    instructions: str = Field(min_length=1, max_length=100_000)
    metadata: dict[str, Any] = Field(default_factory=dict)
    filename: str = Field(default="SKILL.md", max_length=255)

    @field_validator("name", "description", "instructions")
    @classmethod
    def non_blank_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError(
                tr("Campo obbligatorio della skill vuoto", "Required skill field is empty")
            )
        return cleaned

    @field_validator("name")
    @classmethod
    def valid_skill_name(cls, value: str) -> str:
        if any(sep in value for sep in ("/", "\\", "\x00")) or ".." in value:
            raise ValueError(tr("Nome skill non valido", "Invalid skill name"))
        return value


class SkillImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str = Field(min_length=1, max_length=MAX_SKILL_BYTES)
    filename: str = Field(default="SKILL.md", max_length=255)


def parse_skill_markdown(content: str) -> dict[str, Any]:
    """Parse a `SKILL.md` document with YAML frontmatter (`name`, `description`) + Markdown body."""
    if not isinstance(content, str):
        raise ValueError(
            tr("Il contenuto SKILL.md deve essere testuale", "SKILL.md content must be text")
        )
    normalized = content.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    if not lines or lines[0].strip() != "---":
        raise ValueError(
            tr(
                "Formato SKILL.md non valido: frontmatter YAML delimitato da '---' mancante",
                "Invalid SKILL.md format: missing opening '---' YAML frontmatter delimiter",
            )
        )

    closing_idx: int | None = None
    for index in range(1, len(lines)):
        if lines[index].strip() in {"---", "..."}:
            closing_idx = index
            break
    if closing_idx is None:
        raise ValueError(
            tr(
                "Formato SKILL.md non valido: chiusura '---' del frontmatter mancante",
                "Invalid SKILL.md format: missing closing '---' frontmatter delimiter",
            )
        )

    frontmatter = _parse_yaml_frontmatter(lines[1:closing_idx])
    raw_name = frontmatter.get("name")
    raw_description = frontmatter.get("description")
    if not isinstance(raw_name, str) or not raw_name.strip():
        raise ValueError(
            tr(
                "Frontmatter SKILL.md non valido: campo obbligatorio 'name' mancante",
                "Invalid SKILL.md frontmatter: missing required 'name' field",
            )
        )
    if not isinstance(raw_description, str) or not raw_description.strip():
        raise ValueError(
            tr(
                "Frontmatter SKILL.md non valido: campo obbligatorio 'description' mancante",
                "Invalid SKILL.md frontmatter: missing required 'description' field",
            )
        )

    instructions = "\n".join(lines[closing_idx + 1 :]).strip()
    if not instructions:
        raise ValueError(
            tr(
                "Corpo Markdown SKILL.md vuoto: inserisci le istruzioni della skill",
                "SKILL.md Markdown body is empty: add the skill instructions",
            )
        )

    metadata: dict[str, Any] = {}
    nested_meta = frontmatter.get("metadata")
    if isinstance(nested_meta, dict):
        metadata.update(nested_meta)
    for key, val in frontmatter.items():
        if key not in {"name", "description", "metadata"}:
            metadata[key] = val

    validated = SkillPayload(
        name=raw_name,
        description=raw_description,
        instructions=instructions,
        metadata=metadata,
    )
    return {
        "name": validated.name,
        "description": validated.description,
        "instructions": validated.instructions,
        "metadata": validated.metadata,
    }


def _yaml_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if value is None:
        return "null"
    text = str(value)
    if (
        not text
        or any(ch in text for ch in (":", "#", "\n", '"', "'", "[", "]", "{", "}"))
        or text != text.strip()
        or text.lower() in {"true", "false", "null", "~"}
    ):
        return json.dumps(text, ensure_ascii=False)
    return text


def render_skill_markdown(
    skill: Mapping[str, Any] | SkillPayload | str,
    description: str | None = None,
    instructions: str | None = None,
    *,
    metadata: dict[str, Any] | None = None,
) -> str:
    """Serialize a skill definition back into standard `SKILL.md` format."""
    if isinstance(skill, str):
        name = skill
        desc = description or ""
        body = instructions or ""
        meta = dict(metadata or {})
    elif isinstance(skill, BaseModel):
        dumped = skill.model_dump()
        name = str(dumped.get("name") or "")
        desc = str(dumped.get("description") or "")
        body = str(dumped.get("instructions") or "")
        meta = dict(dumped.get("metadata") or {})
    else:
        name = str(skill.get("name") or "")
        desc = str(skill.get("description") or "")
        body = str(skill.get("instructions") or "")
        meta = dict(skill.get("metadata") or {})

    validated = SkillPayload(name=name, description=desc, instructions=body, metadata=meta)
    lines = [
        "---",
        f"name: {_yaml_scalar(validated.name)}",
        f"description: {_yaml_scalar(validated.description)}",
    ]
    if validated.metadata:
        lines.append("metadata:")
        for key, val in validated.metadata.items():
            if isinstance(val, list):
                lines.append(f"  {key}:")
                for entry in val:
                    lines.append(f"    - {_yaml_scalar(entry)}")
            elif isinstance(val, dict):
                lines.append(f"  {key}: {json.dumps(val, ensure_ascii=False)}")
            else:
                lines.append(f"  {key}: {_yaml_scalar(val)}")
    lines.append("---")
    lines.append("")
    lines.append(validated.instructions)
    return "\n".join(lines) + "\n"


def directory(store) -> Path:
    path = store.root / ".skills"
    path.mkdir(exist_ok=True)
    return path


def get_skill(store, identifier: str) -> dict[str, Any]:
    if not identifier or len(identifier) != 32 or any(c not in "0123456789abcdef" for c in identifier):
        raise ResourceNotFoundError(
            tr("Riferimento alla skill non valido", "Invalid skill reference")
        )
    path = directory(store) / f"{identifier}.json"
    if not path.is_file():
        raise ResourceNotFoundError(
            tr("Skill non presente in questo account", "Skill not found in this workspace")
        )
    value = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(value, dict)
        or not isinstance(value.get("name"), str)
        or not isinstance(value.get("description"), str)
        or not isinstance(value.get("instructions"), str)
        or value.get("id") not in {None, identifier}
    ):
        raise ValueError(tr("Definizione skill non valida", "Invalid skill definition"))
    value.setdefault("id", identifier)
    value.setdefault("metadata", {})
    value.setdefault("filename", f"{value['name']}.SKILL.md")
    value["raw_markdown"] = render_skill_markdown(value)
    return value


def resolve_skills(store, skill_ids: Iterable[str]) -> Mapping[str, Mapping[str, str] | None]:
    """Capture each attached skill once, including skills absent at run start."""
    resolved: dict[str, Mapping[str, str] | None] = {}
    for identifier in dict.fromkeys(skill_ids):
        try:
            skill = get_skill(store, identifier)
        except (ResourceNotFoundError, FileNotFoundError):
            resolved[identifier] = None
        else:
            resolved[identifier] = MappingProxyType({key: skill[key] for key in _SKILL_RUNTIME_FIELDS})
    return MappingProxyType(resolved)


def skill_config_hash(skill: Mapping[str, str] | None) -> str:
    """Hash the captured content used by prompts and by load_skill."""
    return digest({key: skill[key] for key in _SKILL_RUNTIME_FIELDS} if skill is not None else None)


def list_skills(store) -> list[dict[str, Any]]:
    """List valid skills in the workspace, skipping stray or malformed files."""
    items: list[dict[str, Any]] = []
    for path in sorted(directory(store).glob("*.json")):
        if not path.is_file():
            continue
        try:
            items.append(get_skill(store, path.stem))
        except (ValueError, ResourceNotFoundError, PydanticValidationError, json.JSONDecodeError, OSError):
            continue
    return sorted(items, key=lambda item: (str(item.get("name", "")).casefold(), str(item.get("id", ""))))


def save_skill(
    store,
    payload: SkillPayload | Mapping[str, Any],
    identifier: str | None = None,
) -> dict[str, Any]:
    config = payload if isinstance(payload, SkillPayload) else SkillPayload.model_validate(payload)
    previous = get_skill(store, identifier) if identifier is not None else None
    if any(
        item["name"].casefold() == config.name.casefold() and item["id"] != identifier
        for item in list_skills(store)
    ):
        raise ValueError(
            tr(
                f"Esiste già una skill con nome '{config.name}'",
                f"A skill named '{config.name}' already exists",
            )
        )
    identifier = identifier or uuid4().hex
    now = datetime.now(UTC).isoformat()
    value = {
        "id": identifier,
        "name": config.name,
        "description": config.description,
        "instructions": config.instructions,
        "metadata": config.metadata,
        "filename": config.filename or f"{config.name}.SKILL.md",
        "created_at": previous.get("created_at", now) if previous else now,
        "updated_at": now,
    }
    write_json(directory(store) / f"{identifier}.json", value)
    return get_skill(store, identifier)


def delete_skill(store, identifier: str) -> None:
    get_skill(store, identifier)
    (directory(store) / f"{identifier}.json").unlink()


def install(app, store) -> None:
    @app.get("/api/skills")
    def catalog():
        return list_skills(store)

    @app.get("/api/skills/{identifier}")
    def detail(identifier: str):
        try:
            return get_skill(store, identifier)
        except ResourceNotFoundError as error:
            raise HTTPException(404, str(error)) from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/api/skills")
    def create(config: SkillPayload):
        try:
            return save_skill(store, config)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/api/skills/import")
    async def import_skill(request: Request):
        content_type = request.headers.get("content-type", "").lower()
        filename = "SKILL.md"
        if "multipart/form-data" in content_type:
            form = await request.form()
            uploaded = form.get("file")
            if not isinstance(uploaded, UploadFile) and not hasattr(uploaded, "read"):
                raise HTTPException(
                    422,
                    tr(
                        "Carica un file SKILL.md valido nel campo 'file'",
                        "Upload a valid SKILL.md file in the 'file' field",
                    ),
                )
            raw_bytes = await uploaded.read()
            if len(raw_bytes) > MAX_SKILL_BYTES:
                raise HTTPException(
                    422,
                    tr("File SKILL.md oltre il limite di 512 KiB", "SKILL.md file exceeds 512 KiB limit"),
                )
            try:
                content = raw_bytes.decode("utf-8")
            except UnicodeDecodeError:
                raise HTTPException(
                    422,
                    tr(
                        "Il file SKILL.md deve essere codificato in UTF-8",
                        "SKILL.md file must be UTF-8 encoded",
                    ),
                ) from None
            filename = str(getattr(uploaded, "filename", None) or form.get("filename") or "SKILL.md")
        else:
            try:
                raw_body = await request.json()
                req = SkillImportRequest.model_validate(raw_body)
            except (ValueError, PydanticValidationError) as error:
                raise HTTPException(
                    422,
                    tr(
                        f"Richiesta import SKILL.md non valida: {error}",
                        f"Invalid SKILL.md import request: {error}",
                    ),
                ) from None
            content = req.content
            filename = req.filename or "SKILL.md"

        try:
            parsed = parse_skill_markdown(content)
            return save_skill(store, SkillPayload(**parsed, filename=filename))
        except (ValueError, PydanticValidationError) as error:
            raise HTTPException(422, str(error)) from None

    @app.put("/api/skills/{identifier}")
    def update(identifier: str, config: SkillPayload):
        try:
            return save_skill(store, config, identifier)
        except ResourceNotFoundError as error:
            raise HTTPException(404, str(error)) from None
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.delete("/api/skills/{identifier}")
    def remove(identifier: str):
        try:
            delete_skill(store, identifier)
            return {"deleted": True}
        except ResourceNotFoundError as error:
            raise HTTPException(404, str(error)) from None
