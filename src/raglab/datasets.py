"""Private evaluation datasets, anchored to canonical documents rather than chunk IDs."""

import csv
import io
import json
from typing import Literal

from fastapi import HTTPException
from pydantic import Field, model_validator

from raglab.evaluation import load_questions
from raglab.i18n import tr
from raglab.models import Contract, Question, SourceRange, digest
from raglab.storage import write_json


class Evidence(Contract):
    document_name: str = Field(min_length=1, max_length=300)
    quote: str = Field(min_length=1, max_length=16000)


class Item(Contract):
    id: str = Field(min_length=1, max_length=100)
    question: str = Field(min_length=1, max_length=4000)
    expected_answer: str = Field(default="", max_length=16000)
    answerable: bool = True
    split: Literal["dev", "test"] = "dev"
    language: str = Field(default="it", max_length=30)
    category: str = Field(default="custom", max_length=100)
    evidence_sets: tuple[tuple[SourceRange, ...], ...] = Field(default=(), max_length=20)
    sources: list[Evidence] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def negative(self):
        if not self.answerable and (self.evidence_sets or self.sources):
            raise ValueError(
                tr(
                    "Una domanda non rispondibile non può avere evidenze attese",
                    "An unanswerable question cannot have expected evidence",
                )
            )
        if not self.question.strip():
            raise ValueError(tr("Inserisci il testo della domanda", "Enter the question text"))
        return self

    def reference(self):
        if self.answerable and not self.evidence_sets:
            return None
        return Question.model_validate(self.model_dump(exclude={"sources"}))


class DatasetRequest(Contract):
    name: str = Field(min_length=1, max_length=100)
    index_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    questions: list[Item] = Field(min_length=1, max_length=200)


class ImportRequest(Contract):
    name: str = Field(min_length=1, max_length=100)
    index_id: str = Field(pattern=r"^[0-9a-f]{64}$")
    format: Literal["json", "csv"] = "json"
    content: str = Field(min_length=1, max_length=2_000_000)


class RenameDatasetRequest(Contract):
    name: str = Field(min_length=1, max_length=100)


def directory(store):
    path = store.root / "datasets"
    path.mkdir(exist_ok=True)
    return path


def validate_items(items, index):
    documents = {d.id: d for d in index.documents}
    names = {d.name: d for d in index.documents}
    by_basename: dict[str, list] = {}
    for doc in index.documents:
        base = doc.name.replace("\\", "/").split("/")[-1]
        by_basename.setdefault(base, []).append(doc)
    if len({item.id for item in items}) != len(items):
        raise ValueError(tr("Gli ID delle domande devono essere univoci", "Question IDs must be unique"))
    result = []
    for item in items:
        groups = item.evidence_sets
        if item.sources:
            ranges = []
            for source in item.sources:
                document = names.get(source.document_name)
                if document is None:
                    base = source.document_name.replace("\\", "/").split("/")[-1]
                    matches = by_basename.get(base, [])
                    if len(matches) == 1:
                        document = matches[0]
                    elif len(matches) > 1:
                        raise ValueError(
                            tr(
                                f"{item.id}: nome documento ambiguo; specifica il percorso completo",
                                f"{item.id}: ambiguous document name; specify the full path",
                            )
                        )
                if document is None:
                    raise ValueError(
                        tr(
                            f"{item.id}: documento non presente nell’indice",
                            f"{item.id}: document not found in the index",
                        )
                    )
                start = document.text.find(source.quote)
                if start < 0:
                    raise ValueError(
                        tr(
                            f"{item.id}: il passaggio citato non è presente nel documento",
                            f"{item.id}: quoted passage not found in the document",
                        )
                    )
                if document.text.find(source.quote, start + 1) >= 0:
                    raise ValueError(
                        tr(
                            f"{item.id}: passaggio ambiguo; incolla un estratto più lungo",
                            f"{item.id}: ambiguous passage; paste a longer excerpt",
                        )
                    )
                ranges.append(
                    SourceRange(document_id=document.id, start=start, end=start + len(source.quote))
                )
            groups = (*groups, tuple(ranges))
        for group in groups:
            if not group:
                raise ValueError(tr(f"{item.id}: gruppo di evidenze vuoto", f"{item.id}: empty evidence set"))
            for evidence in group:
                document = documents.get(evidence.document_id)
                if document is None or evidence.end > len(document.text):
                    raise ValueError(
                        tr(
                            f"{item.id}: evidenza non valida o corpus diverso",
                            f"{item.id}: invalid evidence or mismatched corpus",
                        )
                    )
        result.append(item.model_copy(update={"evidence_sets": groups, "sources": []}))
    return result


def save(store, request):
    index = store.load_index(request.index_id)
    items = validate_items(request.questions, index)
    value = {
        "name": request.name.strip(),
        "source_index_id": index.id,
        "documents": sorted(d.id for d in index.documents),
        "questions": [item.model_dump(mode="json") for item in items],
    }
    identifier = digest(value)
    value["id"] = identifier
    write_json(directory(store) / f"{identifier}.json", value)
    return value


def load(store, identifier, index=None):
    if len(identifier) != 64 or any(c not in "0123456789abcdef" for c in identifier):
        raise ValueError(tr("Dataset non valido", "Invalid dataset ID"))
    path = directory(store) / f"{identifier}.json"
    if not path.is_file():
        raise ValueError(
            tr("Dataset non presente in questo account", "Dataset not found in this workspace")
        )
    value = json.loads(path.read_text(encoding="utf-8"))
    if index is not None:
        validate_items([Item.model_validate(q) for q in value["questions"]], index)
    return value


def rename_dataset(store, identifier: str, name: str):
    clean = name.strip()
    if not clean:
        raise ValueError(tr("Inserisci un nome valido per il dataset", "Enter a valid dataset name"))
    value = load(store, identifier)
    value["name"] = clean
    write_json(directory(store) / f"{identifier}.json", value)
    return value


def delete_dataset(store, identifier: str):
    load(store, identifier)
    (directory(store) / f"{identifier}.json").unlink()


def summary(value):
    rows = value["questions"]
    return {k: v for k, v in value.items() if k != "questions"} | {
        "questions_count": len(rows),
        "dev_count": sum(q["split"] == "dev" for q in rows),
        "test_count": sum(q["split"] == "test" for q in rows),
        "annotated_count": sum(bool(q["evidence_sets"]) for q in rows),
        "reference_count": sum(bool(q["expected_answer"]) for q in rows),
    }


def inspect_dataset(store, identifier, index_id=None):
    value = load(store, identifier)
    try:
        original = store.load_index(value["source_index_id"])
    except ValueError:
        original = None
    documents = {d.id: d for d in original.documents} if original is not None else {}
    current = store.load_index(index_id) if index_id else original
    if current is None:
        try:
            current = store.load_index()
        except ValueError:
            current = None
    error = None
    if current is None:
        error = tr(
            "Indice di riferimento non disponibile: carica o seleziona un indice attivo.",
            "Reference index unavailable: upload or select an active index.",
        )
    else:
        try:
            validate_items([Item.model_validate(q) for q in value["questions"]], current)
        except ValueError as problem:
            error = str(problem)
    previews = {}
    for question in value["questions"]:
        groups = []
        for group in question["evidence_sets"][:3]:
            parts = []
            for source in group[:20]:
                document = documents.get(source["document_id"])
                if document:
                    text = document.text[source["start"] : source["end"]]
                    parts.append(
                        {**source, "name": document.name, "text": text[:1000], "truncated": len(text) > 1000}
                    )
            groups.append(parts)
        previews[question["id"]] = groups
    return {
        "dataset": value,
        "summary": summary(value),
        "evidence_previews": previews,
        "same_corpus": (
            current is not None
            and original is not None
            and set(value["documents"]) == {d.id for d in current.documents}
        ),
        "evidence_valid": error is None,
        "compatibility_error": error,
        "missing_answers": sum(
            q["answerable"] and not q["expected_answer"].strip() for q in value["questions"]
        ),
        "missing_evidence": sum(q["answerable"] and not q["evidence_sets"] for q in value["questions"]),
    }


def import_rows(body):
    if body.format == "json":
        value = json.loads(body.content)
        rows = value.get("questions") if isinstance(value, dict) else value
        if not isinstance(rows, list):
            raise ValueError(
                tr(
                    "Il JSON deve contenere un elenco questions",
                    "JSON must contain a questions list",
                )
            )
    else:
        rows = list(csv.DictReader(io.StringIO(body.content.lstrip("\ufeff"))))
        for row in rows:
            raw = row.pop("answerable", "true").strip().lower()
            if raw not in {"true", "false", "1", "0"}:
                raise ValueError(
                    tr(
                        "answerable nel CSV deve essere true o false",
                        "CSV answerable column must be true or false",
                    )
                )
            row["answerable"] = raw in {"true", "1"}
            document, quote = row.pop("document_name", ""), row.pop("quote", "")
            if document or quote:
                row["sources"] = [{"document_name": document, "quote": quote}]
    return [Item.model_validate({"id": f"q-{i + 1}", **row}) for i, row in enumerate(rows)]


def install(app, store, questions_path):
    @app.get("/api/datasets")
    def datasets():
        return [summary(load(store, p.stem)) for p in directory(store).glob("*.json")]

    @app.post("/api/datasets")
    def create(body: DatasetRequest):
        try:
            return save(store, body)
        except ValueError as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/api/datasets/import")
    def upload(body: ImportRequest):
        try:
            return save(
                store, DatasetRequest(name=body.name, index_id=body.index_id, questions=import_rows(body))
            )
        except (ValueError, TypeError, KeyError) as error:
            raise HTTPException(422, str(error)) from None

    @app.post("/api/datasets/pilot")
    def pilot(body: dict):
        try:
            index = store.load_index(body.get("index_id"))
            questions = load_questions(questions_path, index)
            return save(
                store,
                DatasetRequest(
                    name=tr("FastAPI · domande annotate", "FastAPI · annotated questions"),
                    index_id=index.id,
                    questions=[Item.model_validate(q.model_dump()) for q in questions],
                ),
            )
        except (ValueError, OSError) as error:
            raise HTTPException(
                422,
                tr(
                    "Il dataset FastAPI non è compatibile con questo corpus: ",
                    "FastAPI dataset is incompatible with this corpus: ",
                )
                + str(error),
            ) from None

    @app.get("/api/datasets/{identifier}")
    def detail(identifier: str):
        try:
            return load(store, identifier)
        except ValueError as error:
            raise HTTPException(404, str(error)) from None

    @app.get("/api/datasets/{identifier}/inspect")
    def inspect(identifier: str, index_id: str | None = None):
        try:
            return inspect_dataset(store, identifier, index_id)
        except ValueError as error:
            raise HTTPException(404, str(error)) from None

    @app.patch("/api/datasets/{identifier}")
    def rename(identifier: str, body: RenameDatasetRequest):
        clean = body.name.strip()
        if not clean:
            raise HTTPException(
                422, tr("Inserisci un nome valido per il dataset", "Enter a valid dataset name")
            )
        try:
            return rename_dataset(store, identifier, clean)
        except ValueError as error:
            raise HTTPException(404, str(error)) from None

    @app.delete("/api/datasets/{identifier}")
    def remove(identifier: str):
        try:
            delete_dataset(store, identifier)
            return {"deleted": True}
        except ValueError as error:
            raise HTTPException(404, str(error)) from None
