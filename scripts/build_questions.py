"""Materializza le annotazioni del pilota da citazioni controllate a intervalli stabili."""

import json
from pathlib import Path

from raglab.models import Question, SourceRange, digest
from raglab.storage import Store, write_json


def main():
    root = Path("data/fastapi-pilot")
    seed = json.loads((root / "questions.seed.json").read_text(encoding="utf-8"))
    index = Store(Path("workspace")).load_index()
    documents = {Path(d.name).name: d for d in index.documents}
    questions = []
    for entry in seed["questions"]:
        evidences = []
        for expected in entry["evidence"]:
            document = documents[expected["file"]]
            quote = expected["quote"]
            if document.text.count(quote) != 1:
                raise ValueError(f"Evidenza assente o ambigua: {entry['id']}: {quote[:70]}")
            start = document.text.index(quote)
            evidences.append(SourceRange(document_id=document.id, start=start, end=start + len(quote)))
        question = Question(
            id=entry["id"],
            question=entry["question"],
            language=entry["language"],
            category=entry["category"],
            split="dev",
            expected_answer=entry["expected_answer"],
            answerable=bool(evidences),
            evidence_sets=(tuple(evidences),) if evidences else (),
        )
        questions.append(question.model_dump(mode="json"))
    result = {
        "schema_version": 1,
        "collection_id": index.collection_id,
        "review_status": seed["review_status"],
        "seed_hash": digest(seed),
        "questions": questions,
    }
    write_json(root / "questions.dev.json", result)
    print(f"Controllate {len(questions)} domande di sviluppo; nessun test split ancora creato.")


if __name__ == "__main__":
    main()
