"""Adapt a frozen MultiHop-RAG dev sample to canonical sources; no inference."""

import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path

from raglab.api import create_app
from raglab.datasets import Item, validate_items
from raglab.models import ChunkConfig
from raglab.service import ingest, load_counter
from raglab.storage import Store, write_json

REVISION = "71ac0d0bd1f951d2d6b70311f7d2ae404e1ffa82"


def identity(text):
    return hashlib.sha256(text.encode()).hexdigest()


def prepare(destination, *, per_category=6, source=Path(".cache/multihop-original")):
    from fastapi.testclient import TestClient

    corpus = json.loads((source / "corpus.json").read_text())
    questions = json.loads((source / "MultiHopRAG.json").read_text())
    directory = destination / "corpus"
    directory.mkdir(parents=True, exist_ok=True)
    names = {}
    for document in corpus:
        name = identity(document["url"]) + ".md"
        names[document["url"]] = name
        metadata = "\n".join(f"{key}: {document[key]}" for key in ("author", "source", "published_at", "url"))
        (directory / name).write_text(
            "# " + document["title"] + "\n\n" + metadata + "\n\n" + document["body"] + "\n",
            encoding="utf-8",
        )
    store = Store(destination / "workspace")
    counter = load_counter(Path(".cache/e5-tokenizer"))
    index = ingest(directory, store, counter, ChunkConfig(max_tokens=256, overlap=32))
    selected, counts, rejected, heldout = [], Counter(), [], Counter()
    holdout_ids = []
    for question in sorted(questions, key=lambda q: identity(q["query"])):
        identifier = identity(question["query"])
        category = question["question_type"]
        # Partition by a fixed hash before any retrieval or model result is seen.
        if int(identifier[:2], 16) % 2:
            if heldout[category] < per_category:
                holdout_ids.append(identifier)
                heldout[category] += 1
            continue
        if counts[category] >= per_category:
            continue
        answerable = category != "null_query"
        row = {
            "id": "mh-" + identifier[:20],
            "question": question["query"],
            "expected_answer": question["answer"],
            "split": "dev",
            "language": "en",
            "category": category,
            "answerable": answerable,
            "sources": [
                {"document_name": names[e["url"]], "quote": e["fact"]} for e in question["evidence_list"]
            ]
            if answerable
            else [],
        }
        try:
            validate_items([Item.model_validate(row)], index)
        except ValueError as error:
            rejected.append({"id": identifier, "error": str(error)[:300]})
            continue
        selected.append(row)
        counts[category] += 1
    if any(counts[category] != per_category for category in {q["question_type"] for q in questions}):
        raise ValueError("Campione incompleto: annotazioni incompatibili con il testo canonico")
    payload = {"name": "MultiHop-RAG dev locale", "index_id": index.id, "questions": selected}
    client = TestClient(create_app(store.root, counter=counter))
    response = client.post("/api/datasets", json=payload)
    response.raise_for_status()
    dataset = response.json()
    manifest = {
        "dataset": "yixuantt/MultiHopRAG",
        "revision": REVISION,
        "license": "ODC-BY-1.0",
        "source": "https://huggingface.co/datasets/yixuantt/MultiHopRAG/tree/" + REVISION,
        "corpus_documents": len(index.documents),
        "chunks": len(index.chunks),
        "dev_categories": dict(counts),
        "dev_ids": [q["id"] for q in selected],
        "holdout_question_sha256": holdout_ids,
        "holdout_categories": dict(heldout),
        "holdout_executed": False,
        "annotation_rejections": rejected,
        "source_sha256": {
            name: hashlib.sha256((source / name).read_bytes()).hexdigest()
            for name in ("corpus.json", "MultiHopRAG.json")
        },
        "protocol": "Hash partition; balanced dev sample; full original corpus; no score-based selection.",
        "limit": "Local exploratory protocol; shared corpus; not the official benchmark leaderboard.",
        "index_id": index.id,
        "dataset_id": dataset["id"],
    }
    write_json(destination / "manifest.json", manifest)
    write_json(destination / "golden-dev.json", payload)
    return store, counter, index, dataset, manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path(".cache/multihop-sample-v1"))
    args = parser.parse_args()
    *_, manifest = prepare(args.output)
    print(
        json.dumps(
            {
                key: manifest[key]
                for key in ("corpus_documents", "chunks", "dev_categories", "annotation_rejections")
            }
        )
    )
