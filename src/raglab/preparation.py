from __future__ import annotations

import json
import posixpath
import re
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

from raglab.models import ChunkConfig, digest
from raglab.storage import write_json

FASTAPI_COMMIT = "79cab5bed28b24d92c185d236feb33f5783dfeb3"
E5_REVISION = ChunkConfig().tokenizer_revision
PAGES = (
    "first-steps",
    "path-params",
    "query-params",
    "body",
    "query-params-str-validations",
    "path-params-numeric-validations",
    "body-multiple-params",
    "body-fields",
    "body-nested-models",
    "schema-extra-example",
    "extra-data-types",
    "cookie-params",
    "header-params",
    "response-model",
    "response-status-code",
    "request-forms",
    "request-files",
    "request-forms-and-files",
    "handling-errors",
    "path-operation-configuration",
    "encoder",
    "body-updates",
    "dependencies/index",
    "dependencies/classes-as-dependencies",
    "dependencies/sub-dependencies",
    "dependencies/dependencies-in-path-operation-decorators",
    "dependencies/global-dependencies",
    "dependencies/dependencies-with-yield",
    "background-tasks",
    "metadata",
)
INCLUDE = re.compile(r"\{\*\s+([^\s*]+)(?:\s+[^*]*)?\*\}")


@lru_cache(maxsize=256)
def download(url: str) -> bytes:
    cache = Path(".cache/downloads") / digest(url)
    if cache.is_file():
        return cache.read_bytes()
    request = urllib.request.Request(url, headers={"User-Agent": "rag-agent-lab/0.1"})
    with urllib.request.urlopen(request, timeout=45) as response:
        raw = response.read()
    cache.parent.mkdir(parents=True, exist_ok=True)
    # Ogni URL contiene una revisione immutabile. La cache non usa URL main/master.
    cache.write_bytes(raw)
    return raw


def resolve_includes(text: str, page_path: str, fetch=download) -> tuple[str, list[dict]]:
    inclusions = []

    def substitute(match: re.Match) -> str:
        # FastAPI risolve docs_src dalla radice del repository, anche quando
        # la direttiva contiene ../../ per la struttura virtuale del sito.
        spec = match.group(1)
        root_include = re.fullmatch(r"(?:\.\./)+docs_src/(.+)", spec)
        include_path = posixpath.normpath("docs_src/" + root_include.group(1)) if root_include else ""
        if not include_path.startswith("docs_src/") or ".." in include_path.split("/"):
            raise ValueError(f"Inclusione fuori dal repository: {include_path}")
        url = f"https://raw.githubusercontent.com/fastapi/fastapi/{FASTAPI_COMMIT}/{include_path}"
        raw = fetch(url)
        code = raw.decode("utf-8").replace("\r\n", "\n")
        if INCLUDE.search(code):
            raise ValueError("Inclusioni annidate non supportate")
        inclusions.append({"path": include_path, "url": url, "sha256": digest(raw)})
        language = "python" if include_path.endswith(".py") else "text"
        return f"\n<!-- source: {include_path} @ {FASTAPI_COMMIT} -->\n```{language}\n{code.rstrip()}\n```\n"

    resolved = INCLUDE.sub(substitute, text)
    if "{*" in resolved or "{{" in resolved or "{!" in resolved:
        raise ValueError("Direttiva di inclusione non risolta")
    return resolved, inclusions


def prepare(root: Path, tokenizer_dir: Path) -> dict:
    root.mkdir(parents=True, exist_ok=True)
    tokenizer_dir.mkdir(parents=True, exist_ok=True)
    tokenizer_url = (
        f"https://huggingface.co/intfloat/multilingual-e5-small/resolve/{E5_REVISION}/tokenizer.json"
    )
    tokenizer_raw = download(tokenizer_url)
    # Il manifesto collega la revisione del modello al file realmente scaricato.
    (tokenizer_dir / "tokenizer.json").write_bytes(tokenizer_raw)
    write_json(
        tokenizer_dir / "manifest.json",
        {
            "model": "intfloat/multilingual-e5-small",
            "revision": E5_REVISION,
            "sha256": digest(tokenizer_raw),
            "url": tokenizer_url,
        },
    )

    def acquire(slug):
        source_path = f"docs/en/docs/tutorial/{slug}.md"
        url = f"https://raw.githubusercontent.com/fastapi/fastapi/{FASTAPI_COMMIT}/{source_path}"
        raw = download(url)
        try:
            resolved, inclusions = resolve_includes(raw.decode("utf-8"), source_path)
        except ValueError as error:
            return None, {"path": source_path, "reason": str(error)}
        relative = f"documents/{slug.replace('/', '__')}.md"
        output = root / relative
        output.parent.mkdir(parents=True, exist_ok=True)
        rendered = resolved.replace("\r\n", "\n").encode("utf-8")
        output.write_bytes(rendered)
        return (
            {
                "file": relative,
                "source_path": source_path,
                "url": url,
                "revision": FASTAPI_COMMIT,
                "language": "en",
                "license": "MIT",
                "original_sha256": digest(raw),
                "sha256": digest(rendered),
                "inclusions": inclusions,
            },
            None,
        )

    documents, excluded = [], []
    with ThreadPoolExecutor(max_workers=6) as executor:
        for document, exclusion in executor.map(acquire, PAGES):
            if document:
                documents.append(document)
            if exclusion:
                excluded.append(exclusion)
    license_url = f"https://raw.githubusercontent.com/fastapi/fastapi/{FASTAPI_COMMIT}/LICENSE"
    (root / "LICENSE.fastapi").write_bytes(download(license_url))
    manifest = {
        "schema_version": 1,
        "name": "fastapi-pilot",
        "repository": "https://github.com/fastapi/fastapi",
        "revision": FASTAPI_COMMIT,
        "documents": documents,
        "excluded": excluded,
    }
    write_json(root / "manifest.json", manifest)
    return {
        "documents": len(documents),
        "excluded": excluded,
        "revision": FASTAPI_COMMIT,
        "tokenizer_revision": E5_REVISION,
    }


def load_manifest(root: Path) -> dict[str, dict]:
    path = root / "manifest.json"
    if not path.is_file():
        return {}
    manifest = json.loads(path.read_text(encoding="utf-8"))
    return {d["file"]: d for d in manifest["documents"]}
